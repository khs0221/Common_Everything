"""녹음 파일 → 기록.md / Copilot용.txt 처리 순서.

마이크(나)와 스피커(상대방) 두 트랙을 각각 말소리 구간 단위로 글로 옮긴 뒤,
오디오 화자 분리(A) → 기존 음성 지문(Voiceprint) 최우선 → 시차 보정 웹 Teams 로그(C) 보완 → 참석자 힌트(B)
순으로 상대방 화자를 구분해 시각순으로 합칩니다.
"""
from __future__ import annotations

import gc
import json
import logging
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import merge, models, output
from .audio_io import TARGET_SR, prepare_16k_mono, slice_to_16k_mono, wav_info
from .recorder import INFO_FILE, LOOP_FILE, MIC_FILE

log = logging.getLogger("mrec")

# 단계별 진행률 비중(합 1.0)
STEPS = [("준비", 0.02), ("말소리 찾기", 0.05), ("언어 판별", 0.05), ("모델 읽기", 0.02),
         ("나(마이크) 글로 옮기기", 0.34), ("상대방(스피커) 글로 옮기기", 0.42),
         ("화자 구분", 0.08), ("결과 쓰기", 0.02)]
LID_MODEL = "small"  # 발언 단위 언어 판별 전용(R6 수정 1회차: base 는 짧은 영어를 한국어로 판별하는 경우가 있어 small 유지)
# 확신 낮은 단어 (?) 표시: 측정에서 표시 정확도(정밀도) 0.5 이하·틀린 단어 중 표시 비율 0.12~0.32 로 쓸모가
# 작아 기본으로 끕니다(화면에도 두지 않음). 기능은 남겨 두어 처리결과.json 의 marked 로 다시 쓸 수 있습니다.
MARK_LOW_CONF_DEFAULT = False

ProgressCb = Callable[[str, float], None]  # (단계 이름, 전체 0~1)


@dataclass
class Job:
    folder: Path                    # 결과를 쓸 회의 폴더
    mic: Path | None                # 마이크 트랙(없으면 None: 파일 하나 처리)
    loop: Path | None               # 스피커 트랙(또는 처리할 파일 하나)
    language: str | None = None     # None=자동, 'en', 'ko'
    beam_size: int = 1
    meta: dict = field(default_factory=dict)
    model: str = "turbo"            # 글로 옮기는 모델: large-v3-turbo(int8 저장)
    lid_model: str | None = LID_MODEL  # 언어 판별 모델(None 이면 model 과 같음)
    hints: bool = True              # 용어 힌트(glossary/hint_terms.txt) 사용
    mark_low_conf: bool = MARK_LOW_CONF_DEFAULT  # 대화록.txt·Copilot용.txt 에 확신 낮은 단어 (?) 표시
    guard: bool = True              # 소리가 거의 없는 30초 창의 글 거르기(설정 "tail_text_guard")
    recheck_unsure: bool = False    # 불확실 짧은 조각 다시 보기(설정 "recheck_unsure", 기본 끔: changes.md 되돌림)
    extra_terms: list[str] = field(default_factory=list)  # GUI '이번 회의 용어'(인식 힌트·회의별 교정 최상단)
    mic_min_db: float | None = -40.0  # 마이크 최소 음량 컷(dBFS, None=끄기)
    pre_transcribed: object | None = None  # 녹음 중 백그라운드 미리 전사 결과(PreTranscribed)
    attendees: list[str] = field(default_factory=list)  # B: 선택적 참석자 명단(GUI 입력)
    num_speakers: int | None = None  # A: 상대방 화자 수 직접 지정(None 이면 자동)
    enable_diarize: bool = True      # A: 오디오 화자 분리(모델 없으면 자동으로 2트랙 폴백)
    enable_teams_log: bool = True    # C: 웹 Teams 발화자 로그(JSONL) 자동 매칭
    enable_voiceprint: bool = True   # Voiceprint: 자동 매칭 및 C 단독 발화 자동 학습
    data_dir: Path | None = None     # 성문/Teams 로그 저장 폴더(None 이면 기본 위치)


@dataclass
class JobResult:
    outputs: dict
    utterances: int
    speakers: list[str]
    timings: dict
    audio_seconds: float
    dropped_text: int = 0  # 소리가 거의 없는 창이라 뺀 글 수(화면 요약용)
    speaker_mode: str = ""


def done_summary(res: JobResult) -> str:
    """처리 결과 요약(화면). 소리가 거의 없는 창에서 뺀 글이 있으면 건수를 함께 보입니다(감사 R6 G2)."""
    mode_label = output.SPEAKER_MODE_NAMES.get(res.speaker_mode, res.speaker_mode) if res.speaker_mode else ""
    if mode_label and mode_label != res.speaker_mode:
        text = f"끝났습니다. 발언 {res.utterances}개를 기록했습니다 ({mode_label}, {res.speaker_mode})."
    elif res.speaker_mode:
        text = f"끝났습니다. 발언 {res.utterances}개를 기록했습니다 ({res.speaker_mode})."
    else:
        text = f"끝났습니다. 발언 {res.utterances}개를 기록했습니다."
    if res.dropped_text:
        text += f" 말소리 없는 구간의 글 {res.dropped_text}건 제외."
    return text


class _Progress:
    def __init__(self, cb: ProgressCb | None):
        self.cb = cb
        self.base = 0.0
        self.idx = -1

    def step(self, i: int):
        self.base = sum(w for _, w in STEPS[:i])
        self.idx = i
        self.part(0.0)

    def part(self, frac: float):
        if self.cb:
            name, w = STEPS[self.idx]
            self.cb(name, min(1.0, self.base + w * max(0.0, min(1.0, frac))))


def job_for_folder(folder: Path, language: str | None = None) -> Job:
    """녹음 폴더(마이크_나.wav, 스피커_상대방.wav)를 다시 처리하는 작업."""
    mic, loop = folder / MIC_FILE, folder / LOOP_FILE
    meta = {}
    info = folder / INFO_FILE
    if info.is_file():
        try:
            d = json.loads(info.read_text(encoding="utf-8"))
            meta = {"started_at": d.get("started_at"), "seconds": d.get("seconds")}
            if d.get("started_epoch_s") is not None:
                meta["started_epoch_s"] = d.get("started_epoch_s")
            if d.get("paused_seconds") is not None:
                meta["paused_seconds"] = d.get("paused_seconds")
        except ValueError:
            pass
    return Job(folder, mic if mic.is_file() else None, loop if loop.is_file() else None,
               language, meta=meta)


def _shift_seg(seg, offset: float):
    from .transcribe import Segment, Word

    if offset == 0.0:
        return seg
    ws = [Word(w.start + offset, w.end + offset, w.text, w.prob) for w in seg.words]
    return Segment(seg.start + offset, seg.end + offset, seg.text, seg.lang, ws)


def _resolve_started_epoch_s(job: Job, audio_seconds: float) -> float | None:
    """녹음 시작 epoch 시각(초)을 meta, started_at, 또는 파일 수정 시각에서 복원합니다."""
    raw = job.meta.get("started_epoch_s")
    if isinstance(raw, (int, float)) and raw > 0:
        return float(raw)

    started_at = job.meta.get("started_at")
    if isinstance(started_at, str) and started_at.strip():
        try:
            return datetime.fromisoformat(started_at.strip()).timestamp()
        except ValueError:
            pass

    info = job.folder / INFO_FILE
    if info.is_file():
        try:
            d = json.loads(info.read_text(encoding="utf-8"))
            if isinstance(d.get("started_epoch_s"), (int, float)) and d["started_epoch_s"] > 0:
                return float(d["started_epoch_s"])
            if isinstance(d.get("started_at"), str) and d["started_at"].strip():
                return datetime.fromisoformat(d["started_at"].strip()).timestamp()
        except (OSError, ValueError):
            pass

    ref = job.loop if (job.loop and job.loop.is_file()) else (job.mic if (job.mic and job.mic.is_file()) else None)
    if ref is not None:
        try:
            return max(0.0, ref.stat().st_mtime - max(0.0, audio_seconds))
        except OSError:
            pass
    return None


def _resolve_paused_seconds(job: Job) -> float:
    raw = job.meta.get("paused_seconds")
    if isinstance(raw, (int, float)) and raw > 0:
        return float(raw)
    info = job.folder / INFO_FILE
    if info.is_file():
        try:
            d = json.loads(info.read_text(encoding="utf-8"))
            val = d.get("paused_seconds")
            if isinstance(val, (int, float)) and val > 0:
                return float(val)
        except (OSError, ValueError):
            pass
    return 0.0


def _is_non_enrollable_speaker(speaker_key: str, name: str) -> bool:
    if speaker_key in (merge.OTHER, merge.UNKNOWN):
        return True
    return name.strip().casefold() in {"other", "unknown"}


def _clean_attendees(attendees: list[str] | None) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in attendees or []:
        if not isinstance(raw, str):
            continue
        name = output.clean_name(raw)
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def enroll_speakers_from_result(
    folder: Path,
    name_map: dict[str, str],
    data_dir: Path | None = None,
) -> dict[str, dict]:
    """처리된 회의 폴더의 여러 화자 키에 실명을 일괄 지정하고 성문 저장소에 한 번에 반영합니다."""
    from . import diarize, voiceprint

    folder = Path(folder)
    cleaned_map: dict[str, str] = {}
    for speaker_key, real_name in name_map.items():
        cleaned = output.clean_name(real_name or "")
        if not cleaned:
            raise ValueError(f"화자 이름이 비어 있습니다: {speaker_key}")
        cleaned_map[speaker_key] = cleaned

    if not cleaned_map:
        return {}

    output.apply_names(folder, cleaned_map)
    utts, _, _ = output.load_result_json(folder)

    results: dict[str, dict] = {}
    pending: list[tuple[str, str, list[tuple[float, float]]]] = []
    for speaker_key, cleaned in cleaned_map.items():
        if _is_non_enrollable_speaker(speaker_key, cleaned):
            results[speaker_key] = {
                "speaker_key": speaker_key,
                "name": cleaned,
                "spans": 0,
                "accepted": 0,
                "rejected": 0,
                "total_samples": 0,
                "skipped": True,
            }
            continue
        other_loop = [u for u in utts if u.speaker != speaker_key and u.speaker != merge.ME]
        spans: list[tuple[float, float]] = []
        for u in utts:
            if u.speaker != speaker_key:
                continue
            if (u.end - u.start) < voiceprint.MIN_ENROLL_SEC:
                continue
            overlaps_other = any(min(u.end, o.end) > max(u.start, o.start) for o in other_loop)
            if not overlaps_other:
                spans.append((float(u.start), float(u.end)))
        if not spans:
            results[speaker_key] = {
                "speaker_key": speaker_key,
                "name": cleaned,
                "spans": 0,
                "accepted": 0,
                "rejected": 0,
                "total_samples": 0,
            }
        else:
            pending.append((speaker_key, cleaned, spans))

    loop_wav = folder / LOOP_FILE
    if not pending or not loop_wav.is_file() or not models.path(models.EMBEDDING).is_file():
        for speaker_key, cleaned, spans in pending:
            results[speaker_key] = {
                "speaker_key": speaker_key,
                "name": cleaned,
                "spans": len(spans),
                "accepted": 0,
                "rejected": 0,
                "total_samples": 0,
            }
        return results

    tmp_dir = Path(tempfile.mkdtemp(prefix="mrec_enroll_"))
    try:
        wav16 = prepare_16k_mono(loop_wav, tmp_dir / "loop16k.wav")
        store = voiceprint.VoiceprintStore(data_dir=data_dir)
        embedder = diarize.make_embedder()
        any_enrolled = False
        for speaker_key, cleaned, spans in pending:
            res = voiceprint.extract_and_enroll_from_wav(store, wav16, cleaned, spans, embedder=embedder)
            if res.get("accepted", 0) > 0:
                any_enrolled = True
            results[speaker_key] = {
                "speaker_key": speaker_key,
                "name": cleaned,
                "spans": len(spans),
                **res,
            }
        if any_enrolled:
            store.save()
        return results
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def enroll_speaker_from_result(
    folder: Path,
    speaker_key: str,
    real_name: str,
    data_dir: Path | None = None,
) -> dict:
    """처리된 회의 폴더의 화자 키(예: spk1)에 실명을 지정하고 성문 저장소에 반영합니다.

    1. 처리결과.json / 기록.md / 대화록.txt / Copilot용.txt 의 이름을 갱신합니다.
    2. 스피커_상대방.wav 에서 해당 화자의 단독 발화(>= MIN_ENROLL_SEC, 타 상대방과 겹치지 않음)를
       추출해 VoiceprintStore 에 등록·저장합니다.
    """
    res = enroll_speakers_from_result(folder, {speaker_key: real_name}, data_dir=data_dir)
    return res[speaker_key]


def run(job: Job, progress: ProgressCb | None = None, cancel: Callable[[], bool] | None = None) -> JobResult:
    from . import vad
    from .transcribe import Transcriber

    if job.mic is None and job.loop is None:
        raise FileNotFoundError("처리할 녹음 파일이 없습니다")
    pr = _Progress(progress)
    t_all = time.monotonic()
    timings: dict[str, float] = {}
    work = job.folder / "_작업중"
    work.mkdir(exist_ok=True)
    try:
        # 1) 16kHz 모노로 준비
        pr.step(0)
        t = time.monotonic()
        mic16 = prepare_16k_mono(job.mic, work / "mic16k.wav") if job.mic else None
        pr.part(0.5)
        loop16 = prepare_16k_mono(job.loop, work / "loop16k.wav") if job.loop else None
        timings["prepare"] = time.monotonic() - t
        track_durs = {
            "mic": wav_info(mic16)[2] / TARGET_SR if mic16 else 0.0,
            "loop": wav_info(loop16)[2] / TARGET_SR if loop16 else 0.0,
        }
        lengths = [d for d in track_durs.values() if d > 0]
        audio_seconds = max(lengths) if lengths else 0.0
        started_epoch_s = _resolve_started_epoch_s(job, audio_seconds)

        # 녹음 중 미리 전사된 결과가 현재 설정과 일치하면 재사용하고 남은 꼬리 구간만 처리합니다.
        pre = job.pre_transcribed
        if (pre is not None and getattr(pre, "language", None) == job.language
                and getattr(pre, "model", None) == job.model
                and getattr(pre, "mic_min_db", None) == job.mic_min_db):
            pre_tracks = getattr(pre, "tracks", {}) or {}
        else:
            pre_tracks = {}

        # 2) 말소리 구간 (미리 처리된 트랙은 남은 꼬리 구간만 VAD)
        pr.step(1)
        t = time.monotonic()
        gains = {}
        asr_wav: dict[str, Path | None] = {"mic": mic16, "loop": loop16}
        asr_segs: dict[str, list[tuple[float, float]]] = {"mic": [], "loop": []}
        asr_offset: dict[str, float] = {"mic": 0.0, "loop": 0.0}

        for idx_k, (key, wav16, min_db) in enumerate((("mic", mic16, job.mic_min_db), ("loop", loop16, None))):
            if not wav16:
                continue
            tp = pre_tracks.get(key)
            done_to = float(tp.done_up_to) if (tp is not None and getattr(tp, "done_up_to", 0.0) > 0.0) else 0.0
            if done_to > 0.0:
                asr_offset[key] = done_to
                if track_durs[key] - done_to >= 0.2:
                    tail_wav = slice_to_16k_mono(wav16, work / f"{key}_tail16k.wav", done_to, track_durs[key])
                    asr_wav[key] = tail_wav
                    t_segs = vad.speech_segments(tail_wav, lambda f, i=idx_k: pr.part(i * 0.5 + f * 0.5),
                                                 cancel=cancel, min_db=min_db)
                    gains[key] = round(getattr(vad.speech_segments, "last_gain", 1.0), 2)
                else:
                    asr_wav[key] = None
                    t_segs = []
                asr_segs[key] = t_segs
            else:
                segs = vad.speech_segments(wav16, lambda f, i=idx_k: pr.part(i * 0.5 + f * 0.5),
                                           cancel=cancel, min_db=min_db)
                gains[key] = round(getattr(vad.speech_segments, "last_gain", 1.0), 2)
                asr_segs[key] = segs

        if any(g > 1.0 for g in gains.values()):
            log.info("말소리 찾기 음량 보정 배율: %s", gains)
        timings["vad"] = time.monotonic() - t

        # 3) 언어 판별(자동일 때) → 글로 옮기기. 두 모델을 동시에 메모리에 올리지 않습니다.
        mic_out = list(pre_tracks["mic"].segments) if ("mic" in pre_tracks and pre_tracks["mic"].done_up_to > 0) else []
        loop_out = list(pre_tracks["loop"].segments) if ("loop" in pre_tracks and pre_tracks["loop"].done_up_to > 0) else []
        dropped: dict = {
            "mic": list(pre_tracks["mic"].dropped) if ("mic" in pre_tracks and pre_tracks["mic"].done_up_to > 0) else [],
            "loop": list(pre_tracks["loop"].dropped) if ("loop" in pre_tracks and pre_tracks["loop"].done_up_to > 0) else [],
        }
        lang_stats: dict = {}
        hint = {}
        if asr_segs["mic"] or asr_segs["loop"]:  # 남은 말소리가 없으면 모델을 읽지 않습니다
            from . import glossary

            lid_name = job.lid_model or job.model
            runs = {"mic": None, "loop": None}
            unsure = {"mic": None, "loop": None}
            pr.step(2)
            t = time.monotonic()
            tr = None
            if job.language is None:
                lid = Transcriber(beam_size=job.beam_size, model=lid_name)
                for key, w0 in (("mic", 0.0), ("loop", 0.5)):
                    wav, segs = asr_wav[key], asr_segs[key]
                    if wav and segs:
                        runs[key] = lid.detect_language_runs(wav, segs, cancel=cancel,
                                                             progress=lambda f, w0=w0: pr.part(w0 + f * 0.5))
                        lang_stats[key] = lid.last_lang_stats
                        unsure[key] = lid.last_unsure
                if lid_name == job.model:
                    tr = lid  # 같은 모델이면 다시 읽지 않음
                else:
                    del lid
                    gc.collect()
            timings["lid"] = time.monotonic() - t
            pr.step(3)
            t = time.monotonic()
            hint = glossary.load_hints(extra_terms=job.extra_terms) if (job.hints or job.extra_terms) else {}
            if tr is None:
                tr = Transcriber(beam_size=job.beam_size, model=job.model, hotwords=hint.get("hotwords"),
                                 hint_vocab_text=hint.get("terms_text"))
            else:
                tr.hotwords = hint.get("hotwords")
                tr.hint_vocab_text = hint.get("terms_text")
            tr.guard = bool(job.guard)
            tr.recheck = bool(job.recheck_unsure)
            timings["load_asr"] = time.monotonic() - t
            pr.step(4)
            t = time.monotonic()
            if asr_wav["mic"] and asr_segs["mic"]:
                off = asr_offset["mic"]
                tail_mic = tr.transcribe_file(asr_wav["mic"], asr_segs["mic"], job.language, words=True,
                                              progress=pr.part, cancel=cancel, runs=runs["mic"],
                                              recheck=unsure["mic"])
                mic_out.extend(_shift_seg(s, off) for s in tail_mic)
                dropped["mic"].extend(round(t0 + off, 1) for t0, _ in tr.dropped)
                tr.dropped = []
            timings["asr_mic"] = time.monotonic() - t
            pr.step(5)
            t = time.monotonic()
            if asr_wav["loop"] and asr_segs["loop"]:
                off = asr_offset["loop"]
                tail_loop = tr.transcribe_file(asr_wav["loop"], asr_segs["loop"], job.language, words=True,
                                               progress=pr.part, cancel=cancel, runs=runs["loop"],
                                               recheck=unsure["loop"])
                loop_out.extend(_shift_seg(s, off) for s in tail_loop)
                dropped["loop"].extend(round(t0 + off, 1) for t0, _ in tr.dropped)
                tr.dropped = []
            timings["asr_loop"] = time.monotonic() - t
            del tr
            gc.collect()

        # 4) 상대방(스피커) 화자 구분 하이브리드(오디오 화자 분리 → 기존 성문 최우선 → 시차 보정 Teams 로그 보완)
        pr.step(6)
        t_spk = time.monotonic()
        attendees = _clean_attendees(job.attendees)
        teams_assigned: dict[int, str] = {}
        teams_coverage = 0.0
        teams_lag_s: float | None = None
        clean_solo_spans: dict[str, list[tuple[float, float]]] = {}
        turns = None
        speaker_centroids: dict = {}
        vp_matched: dict[str, tuple[str, float]] = {}
        vp_enrolled: dict[str, dict] = {}
        teams_cluster_names: dict[str, str] = {}
        mixed_clusters: set[str] = set()
        names: dict[str, str] = {}

        if (job.folder / output.RESULT_JSON).is_file():
            try:
                _, _, old = output.load_result_json(job.folder)
                for k in (merge.ME, merge.OTHER):
                    if old.get(k):
                        names[k] = old[k]
            except (ValueError, KeyError, OSError):
                pass

        paused_seconds = _resolve_paused_seconds(job)
        if loop_out and loop16 is not None:
            loop_dur = track_durs["loop"] or audio_seconds
            # Stage 1 (C): 웹 Teams 발화자 로그 로드 + 자동 시차 보정 (일시정지 시 wall-clock 어긋남으로 생략)
            if paused_seconds > 0 and job.enable_teams_log:
                log.info("일시정지(%.1f초)가 있어 웹 Teams 로그 매칭 및 자동 성문 학습을 건너뜁니다.", paused_seconds)
            if job.enable_teams_log and paused_seconds <= 0 and started_epoch_s is not None and audio_seconds > 0:
                try:
                    from . import teams_log

                    log_p = teams_log.teams_log_path(job.data_dir) if job.data_dir is not None else None
                    raw_intervals = teams_log.load_teams_intervals(
                        started_epoch_s,
                        loop_dur,
                        log_path=log_p,
                    )
                    if raw_intervals:
                        seg_spans = [(s.start, s.end) for s in loop_out]
                        teams_lag_s = teams_log.estimate_teams_lag(seg_spans, raw_intervals)
                        intervals = (
                            teams_log.shift_intervals(raw_intervals, teams_lag_s, loop_dur)
                            if teams_lag_s != 0.0
                            else raw_intervals
                        )
                        tm = teams_log.match_segments_to_teams(seg_spans, intervals)
                        teams_assigned = tm["assigned"]
                        teams_coverage = float(tm["coverage"])
                        clean_solo_spans = tm["clean_solo_spans"]
                        for spk_name in teams_assigned.values():
                            if spk_name:
                                names[f"{merge.TEAMS_PREFIX}{spk_name}"] = spk_name
                        log.info("웹 Teams 화자 로그 매칭: %.0f%% (%d/%d, 시차보정 %+.2f초)",
                                 teams_coverage * 100, len(teams_assigned), len(loop_out), teams_lag_s)
                except Exception as e:
                    log.warning("웹 Teams 화자 로그 읽기 실패(건너뜀): %s", e)

            # Stage 2 (A): 오디오 화자 분리 (모델이 있으면 Teams 커버리지와 무관하게 항상 실행해 정확한 경계 확보)
            has_diarize = (
                models.path(models.SEGMENTATION).is_file()
                and models.path(models.EMBEDDING).is_file()
            )
            if job.enable_diarize and has_diarize:
                try:
                    from . import diarize

                    max_spk = (
                        int(job.num_speakers)
                        if job.num_speakers is not None
                        else (max(len(attendees), 2) if attendees else diarize.MAX_AUTO_SPEAKERS)
                    )
                    turns, speaker_centroids = diarize.diarize_file(
                        loop16,
                        num_speakers=job.num_speakers,
                        max_speakers=max_spk,
                        speech=[(s.start, s.end) for s in loop_out],
                        progress_cb=lambda f: pr.part(f * 0.8),
                        cancel=cancel,
                    )
                except InterruptedError:
                    raise
                except Exception as e:
                    log.warning("오디오 화자 분리 실패(대체 모드로 진행): %s", e)
                    turns = None
                    speaker_centroids = {}

            # Stage 3: 기존 음성 지문 최우선 매칭 → Teams 클러스터 실명 보완 → 중복 방지 성문 자동 학습
            store = None
            if job.enable_voiceprint and (speaker_centroids or clean_solo_spans):
                try:
                    from . import voiceprint

                    store = voiceprint.VoiceprintStore(data_dir=job.data_dir)
                    # 3a) 사용자가 이미 등록해 둔 기존 성문을 최우선으로 클러스터에 매칭
                    if speaker_centroids:
                        cluster_map = {f"spk{int(k) + 1}": v for k, v in speaker_centroids.items()}
                        vp_matched = store.match_clusters(
                            cluster_map, attendee_names=attendees or None
                        )
                        for spk_key, (matched_name, _sim) in vp_matched.items():
                            names[spk_key] = matched_name
                        if vp_matched:
                            log.info("기존 음성 지문 우선 매칭: %s",
                                     {k: f"{v[0]}({v[1]:.2f})" for k, v in vp_matched.items()})
                except Exception as e:
                    log.warning("음성 지문 매칭 실패(건너뜀): %s", e)

            # 3b) 기존 성문으로 매칭되지 않은 클러스터만 시차 보정된 Teams 로그로 실명 부여
            if teams_assigned and turns:
                try:
                    from . import teams_log

                    cl_info = teams_log.analyze_clusters_with_teams(loop_out, turns, teams_assigned)
                    raw_cl_names = cl_info["cluster_names"]
                    # 이미 기존 성문으로 확정된 클러스터는 Teams 이름으로 덮어쓰거나 쪼개지 않음
                    mixed_clusters = set(cl_info["mixed_clusters"]) - set(vp_matched.keys())
                    for spk_key, t_name in raw_cl_names.items():
                        if spk_key not in vp_matched:
                            teams_cluster_names[spk_key] = t_name
                            names[spk_key] = t_name
                    if teams_cluster_names:
                        log.info("웹 Teams 화자 → 미매칭 클러스터 매핑: %s", teams_cluster_names)
                    if mixed_clusters:
                        log.info("혼합 클러스터(Teams 로그로 세분화): %s", sorted(mixed_clusters))
                except Exception as e:
                    log.warning("웹 Teams 클러스터 분석 실패(건너뜀): %s", e)

            # 3c) Teams 단독 발화 자동 성문 학습 (이미 기존 성문과 일치하는 목소리는 중복 등록 방지)
            if (
                job.enable_voiceprint
                and store is not None
                and clean_solo_spans
                and paused_seconds <= 0
                and models.path(models.EMBEDDING).is_file()
            ):
                try:
                    import numpy as np

                    from . import diarize, voiceprint

                    embedder = diarize.make_embedder()
                    any_enrolled = False
                    for spk_name, spans in clean_solo_spans.items():
                        if _is_non_enrollable_speaker("", spk_name):
                            continue
                        eligible = [
                            (float(s), float(e))
                            for s, e in spans
                            if (float(e) - float(s)) >= voiceprint.MIN_ENROLL_SEC
                        ]
                        if not eligible:
                            continue
                        vecs: list[tuple[np.ndarray, float]] = []
                        for s, e in eligible:
                            seg = voiceprint.read_segment(loop16, s, e)
                            emb = diarize.extract_embedding(embedder, seg)
                            if emb is not None:
                                vecs.append((emb, e - s))
                        if not vecs:
                            continue
                        if not store.has_profile(spk_name):
                            acc = np.zeros_like(vecs[0][0], dtype=np.float32)
                            for v, d in vecs:
                                acc += v * max(d, 1e-3)
                            dup = store.find_matching_profile(acc)
                            if dup is not None:
                                log.info(
                                    "Teams 화자 '%s' 의 목소리가 기존 성문 '%s'(유사도 %.2f)과 일치해 중복 등록을 생략합니다.",
                                    spk_name, dup[0], dup[1],
                                )
                                vp_enrolled[spk_name] = {
                                    "accepted": 0,
                                    "rejected": 0,
                                    "total_samples": 0,
                                    "matched_existing": dup[0],
                                }
                                continue
                        res_e = store.enroll_vectors(spk_name, vecs)
                        vp_enrolled[spk_name] = res_e
                        if res_e.get("accepted", 0) > 0:
                            any_enrolled = True
                    if any_enrolled:
                        store.save()
                except Exception as e:
                    log.warning("음성 지문 자동 학습 실패(건너뜀): %s", e)

        pr.part(1.0)
        timings["speakers"] = time.monotonic() - t_spk

        # 5) 합치기·쓰기
        pr.step(7)
        vp_name_map = {k: v for k, v in names.items() if k.startswith("spk")} or None
        loop_utts = merge.assign_speakers_hybrid(
            loop_out,
            turns=turns,
            teams_assigned=teams_assigned or None,
            voiceprint_names=vp_name_map,
            prefer_diarize=bool(turns),
            mixed_clusters=mixed_clusters,
        )
        utts = merge.merge_tracks(merge.mic_utterances(mic_out), loop_utts)

        if teams_assigned and turns:
            speaker_mode = "hybrid"
        elif turns and vp_matched:
            speaker_mode = "diarize+voiceprint"
        elif teams_assigned:
            speaker_mode = "teams_web"
        elif turns:
            speaker_mode = "diarize"
        else:
            speaker_mode = "2track"

        meta = dict(job.meta)
        meta.setdefault("started_at", None)
        if started_epoch_s is not None:
            meta["started_epoch_s"] = round(started_epoch_s, 3)
        if meta.get("seconds") is None:
            meta["seconds"] = round(audio_seconds, 1)
        meta["language"] = job.language or "auto"
        meta["processed_at"] = output.now_iso()
        meta["mode"] = "two_tracks" if (job.mic and job.loop) else "single_file"
        meta["speaker_mode"] = speaker_mode
        if teams_lag_s is not None:
            meta["teams_lag_s"] = round(teams_lag_s, 2)
        if attendees:
            meta["attendees"] = attendees
        if vp_matched:
            meta["voiceprint_matched"] = {
                k: {"name": v[0], "sim": round(float(v[1]), 3)} for k, v in vp_matched.items()
            }
        if vp_enrolled:
            meta["voiceprint_enrolled"] = vp_enrolled
        if lang_stats:
            meta["language_detection"] = lang_stats  # 트랙별 언어 판별 기술 정보(구간 수·언어별 초)
        meta["model"] = job.model
        meta["low_conf_marks"] = bool(job.mark_low_conf)
        meta["vad_gain"] = gains
        meta["mic_min_db"] = job.mic_min_db
        meta["recheck_unsure"] = bool(job.recheck_unsure)
        if pre_tracks:
            meta["bg_pre_seconds"] = {k: round(v.done_up_to, 1) for k, v in pre_tracks.items() if v.done_up_to > 0}
        if job.extra_terms:
            meta["meeting_terms"] = list(job.extra_terms)
        n_dropped = sum(len(v) for v in dropped.values())
        meta["tail_text_guard"] = {"on": bool(job.guard), "dropped": n_dropped,
                                   "times": {k: v for k, v in dropped.items() if v}}
        if n_dropped:  # 시각만 기록(글은 회의 내용이라 남기지 않음)
            log.info("말소리 없는 구간의 글 %d건 제외: %s", n_dropped,
                     ", ".join(f"{k} {t:.1f}초" for k, v in dropped.items() for t in v))
        if hint:
            meta["hints"] = {k: hint[k] for k in ("used", "dropped", "file", "read") if k in hint}
        outs = output.write_outputs(job.folder, utts, meta, names)
        pr.part(1.0)
        timings["total"] = time.monotonic() - t_all
        # 기술 정보만 기록(회의 내용 없음)
        log.info("처리 완료: 길이 %.0f초, 발언 %d개, 화자모드 %s, 소요 %.0f초",
                 audio_seconds, len(utts), speaker_mode, timings["total"])
        return JobResult(
            outs,
            len(utts),
            merge.speakers_in(utts),
            timings,
            audio_seconds,
            n_dropped,
            speaker_mode=speaker_mode,
        )
    finally:
        for p in work.glob("*"):
            try:
                p.unlink()
            except OSError:
                pass
        try:
            work.rmdir()
        except OSError:
            pass
