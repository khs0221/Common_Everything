"""발언자 구분(스피커 트랙) 및 화자 임베딩 추출: sherpa-onnx 오프라인 화자 분리.

- 구간 나누기: pyannote segmentation-3.0 (int8 ONNX)
- 목소리 특징: 3D-Speaker CAM++ (화자 임베딩 추출)
- 과분할 방지 기본값(임계값 0.68, 최소 발화 1.2초, 최대 자동 화자 15명)과 후처리 병합 제공
"""
from __future__ import annotations

import gc
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from . import models, sysinfo
from .audio_io import TARGET_SR, read_all, read_segment, wav_info
from .paths import native_path

DEFAULT_THRESHOLD = 0.68
MAX_AUTO_SPEAKERS = 15
MIN_DURATION_ON = 1.2
MIN_DURATION_OFF = 0.5
SHORT_TURN_S = 1.5
MINOR_SPEAKER_RATIO = 0.03
MINOR_SPEAKER_MAX_TURNS = 2

WINDOW_SHIFT = 0.25
PACK_GAP_S = 1.2          # 떨어진 말소리 구간 사이에 넣는 무음(화자 경계 구분용)
PACK_SKIP_RATIO = 0.50    # 말소리가 전체 길이의 50% 이상이면 패킹 없이 통째로 처리
MIN_EMBED_AUDIO_S = 0.8   # 임베딩 추출 최소 길이(초)
MIN_CENTROID_SEG_S = 1.5  # 화자 대표 벡터 계산에 쓸 최소 발화 길이(초)
SHORT_TURN_MAX_GAP_S = 3.0

_DEFAULT_SEGMENTATION = "pyannote-segmentation-3-0-int8.onnx"
_DEFAULT_EMBEDDING = "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"


@dataclass
class Turn:
    start: float
    end: float
    speaker: int


def _segmentation_model_name() -> str:
    return getattr(models, "SEGMENTATION", _DEFAULT_SEGMENTATION)


def _embedding_model_name() -> str:
    return getattr(models, "EMBEDDING", _DEFAULT_EMBEDDING)


def make_diarizer(
    num_speakers: int | None = None,
    threshold: float = DEFAULT_THRESHOLD,
    threads: int | None = None,
):
    """sherpa-onnx 오프라인 화자 분리기를 생성합니다."""
    import sherpa_onnx

    threads = threads or sysinfo.compute_threads()
    cfg = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=native_path(models.path(_segmentation_model_name())),
                window_shift_ratio=WINDOW_SHIFT,
            ),
            num_threads=threads,
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=native_path(models.path(_embedding_model_name())),
            num_threads=threads,
        ),
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=int(num_speakers) if num_speakers else -1,
            threshold=float(threshold),
        ),
        min_duration_on=MIN_DURATION_ON,
        min_duration_off=MIN_DURATION_OFF,
    )
    if not cfg.validate():
        raise RuntimeError("화자 분리 모델 설정이 올바르지 않습니다(모델 파일 확인 필요)")
    return sherpa_onnx.OfflineSpeakerDiarization(cfg)


def make_embedder(threads: int | None = None):
    """sherpa-onnx 화자 임베딩 추출기를 생성합니다."""
    import sherpa_onnx

    threads = threads or sysinfo.compute_threads()
    cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
        model=native_path(models.path(_embedding_model_name())),
        num_threads=threads,
    )
    if not cfg.validate():
        raise RuntimeError("화자 임베딩 모델 설정이 올바르지 않습니다(모델 파일 확인 필요)")
    return sherpa_onnx.SpeakerEmbeddingExtractor(cfg)


def _l2_normalize(vec: np.ndarray) -> np.ndarray | None:
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    if arr.size == 0 or not np.all(np.isfinite(arr)):
        return None
    norm = float(np.linalg.norm(arr))
    if norm <= 1e-12 or not np.isfinite(norm):
        return None
    return (arr / norm).astype(np.float32)


def _cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    va = np.asarray(a, dtype=np.float32).reshape(-1)
    vb = np.asarray(b, dtype=np.float32).reshape(-1)
    if va.size == 0 or va.shape != vb.shape:
        return 0.0
    na = float(np.linalg.norm(va))
    nb = float(np.linalg.norm(vb))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    return float(np.dot(va, vb) / (na * nb))


def extract_embedding(embedder, samples_16k: np.ndarray) -> np.ndarray | None:
    """16kHz 모노 오디오에서 L2 정규화된 1D float32 화자 임베딩을 추출합니다.

    오디오 길이가 0.8초 미만이면 None 을 반환합니다.
    """
    samples = np.asarray(samples_16k, dtype=np.float32).reshape(-1)
    if samples.size < int(round(MIN_EMBED_AUDIO_S * TARGET_SR)):
        return None
    stream = embedder.create_stream()
    stream.accept_waveform(TARGET_SR, samples)
    stream.input_finished()
    if hasattr(embedder, "is_ready") and not embedder.is_ready(stream):
        return None
    raw = embedder.compute(stream)
    return _l2_normalize(raw)


def _turn_gap(a: Turn, b: Turn) -> float:
    if a.end >= b.start and b.end >= a.start:
        return 0.0
    return max(a.start - b.end, b.start - a.end)


def _speaker_stats(turns: list[Turn]) -> tuple[dict[int, float], dict[int, int], float]:
    durations: dict[int, float] = defaultdict(float)
    counts: dict[int, int] = defaultdict(int)
    total = 0.0
    for t in turns:
        dur = max(0.0, t.end - t.start)
        durations[t.speaker] += dur
        counts[t.speaker] += 1
        total += dur
    return durations, counts, total


def _nearest_temporal_speaker(
    src_turns: list[Turn],
    candidate_turns: list[Turn],
    candidates: set[int],
) -> int | None:
    best_spk: int | None = None
    best_gap = float("inf")
    for st in src_turns:
        for ct in candidate_turns:
            if ct.speaker not in candidates:
                continue
            gap = _turn_gap(st, ct)
            if gap < best_gap:
                best_gap = gap
                best_spk = ct.speaker
    return best_spk


def _merge_centroids(
    centroids: dict[int, np.ndarray],
    src: int,
    dst: int,
    dur_src: float,
    dur_dst: float,
) -> None:
    c_src = centroids.pop(src, None)
    c_dst = centroids.get(dst)
    if c_src is None:
        return
    if c_dst is None:
        normed = _l2_normalize(c_src)
        if normed is not None:
            centroids[dst] = normed
        return
    w_src = max(dur_src, 1e-3)
    w_dst = max(dur_dst, 1e-3)
    merged = _l2_normalize(c_dst * w_dst + c_src * w_src)
    if merged is not None:
        centroids[dst] = merged


def _remap_speaker(speaker_map: dict[int, int], src: int, dst: int) -> None:
    for orig, cur in list(speaker_map.items()):
        if cur == src:
            speaker_map[orig] = dst


def _resolve_absorbed_target(spk: int, targets: dict[int, int], remaining: set[int]) -> int:
    cur = spk
    visited = {cur}
    while cur not in remaining and cur in targets:
        nxt = targets[cur]
        if nxt in visited:
            break
        visited.add(nxt)
        cur = nxt
    return cur


def postprocess_turns(
    turns: list[Turn],
    centroids: dict[int, np.ndarray] | None = None,
    max_speakers: int | None = None,
) -> tuple[list[Turn], dict[int, int]]:
    """화자 분리 결과에서 과분할·유령 화자를 정리하고 ID를 0부터 압축합니다.

    1. 짧은 턴(< SHORT_TURN_S) 중 소수 화자이거나 고립된 턴을 3초 내 가장 가까운 턴의 화자로 흡수
    2. 소수 유령 화자(전체 발화 비율 < MINOR_SPEAKER_RATIO 이고 턴 수 <= MINOR_SPEAKER_MAX_TURNS)를
       코사인 유사도가 가장 높은 주요 화자(또는 시간상 가장 가까운 주요 화자)로 병합
    3. max_speakers 초과 시 코사인 유사도가 가장 높은 쌍(임베딩 없으면 최소 화자→최근접 화자)을 반복 병합
    4. 첫 등장 순서대로 화자 ID를 0, 1, 2, ... 로 재부여
    """
    if not turns:
        return [], {}

    work = [Turn(float(t.start), float(t.end), int(t.speaker)) for t in turns]
    work.sort(key=lambda x: (x.start, x.end))

    initial_speakers = {t.speaker for t in work}
    speaker_map: dict[int, int] = {s: s for s in initial_speakers}
    work_centroids: dict[int, np.ndarray] = {}
    if centroids:
        for spk, vec in centroids.items():
            normed = _l2_normalize(vec)
            if normed is not None:
                work_centroids[int(spk)] = normed

    # Step 1: 짧은 턴 흡수 (소수 화자 또는 고립된 짧은 턴 -> 3.0초 이내 가장 가까운 화자)
    durations, counts, total_dur = _speaker_stats(work)
    minor_set = {
        s for s in durations
        if total_dur > 0
        and durations[s] < MINOR_SPEAKER_RATIO * total_dur
        and counts[s] <= MINOR_SPEAKER_MAX_TURNS
    }
    absorbed_targets: dict[int, int] = {}
    n = len(work)
    for i, t in enumerate(work):
        if (t.end - t.start) >= SHORT_TURN_S:
            continue
        spk = t.speaker
        prev_same = i > 0 and work[i - 1].speaker == spk
        next_same = i + 1 < n and work[i + 1].speaker == spk
        is_isolated = (not prev_same) and (not next_same)
        if spk not in minor_set and not is_isolated:
            continue

        best_target: int | None = None
        best_key: tuple[int, float] | None = None  # (is_minor_target, gap)
        for j, other in enumerate(work):
            if j == i or other.speaker == spk:
                continue
            gap = _turn_gap(t, other)
            if gap > SHORT_TURN_MAX_GAP_S:
                continue
            key = (1 if other.speaker in minor_set else 0, gap)
            if best_key is None or key < best_key:
                best_key = key
                best_target = other.speaker
        if best_target is not None:
            work[i] = Turn(t.start, t.end, best_target)
            absorbed_targets[spk] = best_target

    remaining_after_step1 = {t.speaker for t in work}
    for spk, target in absorbed_targets.items():
        if spk not in remaining_after_step1:
            final_target = _resolve_absorbed_target(target, absorbed_targets, remaining_after_step1)
            if final_target != spk:
                _remap_speaker(speaker_map, spk, final_target)
                _merge_centroids(
                    work_centroids,
                    spk,
                    final_target,
                    durations.get(spk, 0.0),
                    durations.get(final_target, 0.0),
                )

    # Step 2: 소수 유령 화자 정리
    durations, counts, total_dur = _speaker_stats(work)
    active = list(durations.keys())
    minor_speakers = [
        s for s in active
        if total_dur > 0
        and durations[s] < MINOR_SPEAKER_RATIO * total_dur
        and counts[s] <= MINOR_SPEAKER_MAX_TURNS
    ]
    major_speakers = [s for s in active if s not in minor_speakers]
    if minor_speakers and major_speakers:
        major_set = set(major_speakers)
        for ms in minor_speakers:
            target: int | None = None
            if ms in work_centroids:
                scored_majors = [
                    (_cosine_sim(work_centroids[ms], work_centroids[maj]), maj)
                    for maj in major_speakers
                    if maj in work_centroids
                ]
                if scored_majors:
                    scored_majors.sort(key=lambda x: (-x[0], -durations[x[1]]))
                    target = scored_majors[0][1]
            if target is None:
                ms_turns = [t for t in work if t.speaker == ms]
                target = _nearest_temporal_speaker(ms_turns, work, major_set)
            if target is None:
                target = max(major_speakers, key=lambda s: durations[s])
            for idx, t in enumerate(work):
                if t.speaker == ms:
                    work[idx] = Turn(t.start, t.end, target)
            _remap_speaker(speaker_map, ms, target)
            _merge_centroids(work_centroids, ms, target, durations[ms], durations[target])
            durations[target] += durations[ms]

    # Step 3: max_speakers 상한 적용
    if max_speakers is not None and max_speakers >= 1:
        while True:
            durations, _, _ = _speaker_stats(work)
            active = list(durations.keys())
            if len(active) <= max_speakers:
                break

            first_pos: dict[int, int] = {}
            for idx, t in enumerate(work):
                if t.speaker not in first_pos:
                    first_pos[t.speaker] = idx

            embed_active = [s for s in active if s in work_centroids]
            src: int | None = None
            dst: int | None = None
            if len(embed_active) >= 2:
                best_sim = -2.0
                best_pair: tuple[int, int] | None = None
                for i in range(len(embed_active)):
                    for j in range(i + 1, len(embed_active)):
                        s1, s2 = embed_active[i], embed_active[j]
                        sim = _cosine_sim(work_centroids[s1], work_centroids[s2])
                        if sim > best_sim:
                            best_sim = sim
                            best_pair = (s1, s2)
                if best_pair is not None:
                    s1, s2 = best_pair
                    if (durations[s1], -first_pos[s1]) >= (durations[s2], -first_pos[s2]):
                        dst, src = s1, s2
                    else:
                        dst, src = s2, s1

            if src is None or dst is None:
                src = min(active, key=lambda s: (durations[s], -first_pos[s]))
                others = {s for s in active if s != src}
                src_turns = [t for t in work if t.speaker == src]
                dst = _nearest_temporal_speaker(src_turns, work, others)
                if dst is None:
                    dst = max(others, key=lambda s: durations[s])

            for idx, t in enumerate(work):
                if t.speaker == src:
                    work[idx] = Turn(t.start, t.end, dst)
            _remap_speaker(speaker_map, src, dst)
            _merge_centroids(work_centroids, src, dst, durations[src], durations[dst])

    # Step 4: 첫 등장 순으로 0, 1, 2, ... 압축
    work.sort(key=lambda x: (x.start, x.end))
    compact: dict[int, int] = {}
    cleaned: list[Turn] = []
    for t in work:
        if t.speaker not in compact:
            compact[t.speaker] = len(compact)
        cleaned.append(Turn(t.start, t.end, compact[t.speaker]))

    old_to_new: dict[int, int] = {
        orig: compact[cur] for orig, cur in speaker_map.items() if cur in compact
    }
    return cleaned, old_to_new


def _merge_speech_spans(speech: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """겹치거나 맞닿은 말소리 구간을 병합합니다."""
    merged: list[tuple[float, float]] = []
    for a, b in sorted((float(s), float(e)) for s, e in speech if e > s):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def _pack_speech(wav16k: Path, speech: list[tuple[float, float]]):
    """말소리 구간만 이어 붙인 오디오와 [(packed_start, packed_end, orig_start)] 매핑을 반환합니다."""
    parts: list[np.ndarray] = []
    mapping: list[tuple[float, float, float]] = []
    gap = np.zeros(int(round(PACK_GAP_S * TARGET_SR)), dtype=np.float32)
    pos = 0.0
    prev_end: float | None = None
    for a, b in _merge_speech_spans(speech):
        seg = read_segment(wav16k, a, b)
        if seg.size == 0:
            continue
        if prev_end is not None and a - prev_end > 0.5:
            parts.append(gap)
            pos += len(gap) / TARGET_SR
        dur = len(seg) / TARGET_SR
        parts.append(seg)
        mapping.append((pos, pos + dur, a))
        pos += dur
        prev_end = b
    audio = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    return audio, mapping


def _restore_turns(
    packed_turns: list[Turn],
    mapping: list[tuple[float, float, float]],
) -> list[Turn]:
    """패킹된 오디오의 화자 구간을 원래 녹음 시각으로 되돌립니다."""
    out: list[Turn] = []
    for t in packed_turns:
        for ps, pe, orig_s in mapping:
            if pe <= t.start:
                continue
            if ps >= t.end:
                break
            ov_s = max(t.start, ps)
            ov_e = min(t.end, pe)
            if ov_e > ov_s + 1e-3:
                out.append(Turn(orig_s + (ov_s - ps), orig_s + (ov_e - ps), t.speaker))
    out.sort(key=lambda x: (x.start, x.end))
    return out


def _weighted_centroid(items: list[tuple[np.ndarray, float]]) -> np.ndarray | None:
    if not items:
        return None
    acc = np.zeros_like(items[0][0], dtype=np.float32)
    for vec, dur in items:
        acc += vec * max(float(dur), 1e-3)
    return _l2_normalize(acc)


def diarize_file(
    wav16k: Path,
    num_speakers: int | None = None,
    max_speakers: int | None = MAX_AUTO_SPEAKERS,
    threshold: float = DEFAULT_THRESHOLD,
    speech: list[tuple[float, float]] | None = None,
    progress_cb: Callable[[float], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> tuple[list[Turn], dict[int, np.ndarray]]:
    """16kHz 모노 WAV 에서 화자 구간과 화자별 L2 정규화 대표 임베딩을 추출합니다."""
    wav16k = Path(wav16k)
    sd = make_diarizer(num_speakers=num_speakers, threshold=threshold)
    assert sd.sample_rate == TARGET_SR

    mapping = None
    if speech:
        speech = _merge_speech_spans(speech)
        _, _, total_frames = wav_info(wav16k)
        total_dur = total_frames / TARGET_SR if total_frames else 0.0
        speech_dur = sum(max(0.0, b - a) for a, b in speech)
        if total_dur > 0 and speech_dur < total_dur * PACK_SKIP_RATIO:
            audio, mapping = _pack_speech(wav16k, speech)
        else:
            audio = read_all(wav16k)
    else:
        audio = read_all(wav16k)

    if len(audio) < TARGET_SR:
        return [], {}

    def cb(done, total):
        if progress_cb and total:
            progress_cb(done / total)
        return 1 if (cancel and cancel()) else 0

    result = sd.process(audio, callback=cb).sort_by_start_time()
    del audio, sd
    gc.collect()
    if cancel and cancel():
        raise InterruptedError

    raw_turns = [Turn(float(r.start), float(r.end), int(r.speaker)) for r in result]
    if mapping is not None:
        raw_turns = _restore_turns(raw_turns, mapping)
    if not raw_turns:
        return [], {}

    # 1.5초 이상 구간에서 화자별 임베딩 추출 (없으면 0.8초 이상 구간으로 폴백)
    embedder = make_embedder()
    raw_vecs: dict[int, list[tuple[np.ndarray, float]]] = defaultdict(list)
    short_vecs: dict[int, list[tuple[np.ndarray, float]]] = defaultdict(list)
    for t in raw_turns:
        if cancel and cancel():
            raise InterruptedError
        dur = t.end - t.start
        if dur < MIN_EMBED_AUDIO_S:
            continue
        seg = read_segment(wav16k, t.start, t.end)
        emb = extract_embedding(embedder, seg)
        if emb is None:
            continue
        if dur >= MIN_CENTROID_SEG_S:
            raw_vecs[t.speaker].append((emb, dur))
        else:
            short_vecs[t.speaker].append((emb, dur))

    for spk, vecs in short_vecs.items():
        if spk not in raw_vecs:
            raw_vecs[spk] = vecs

    raw_centroids: dict[int, np.ndarray] = {}
    for spk, vecs in raw_vecs.items():
        c = _weighted_centroid(vecs)
        if c is not None:
            raw_centroids[spk] = c

    effective_max = int(num_speakers) if num_speakers else max_speakers
    cleaned_turns, id_map = postprocess_turns(
        raw_turns,
        centroids=raw_centroids if raw_centroids else None,
        max_speakers=effective_max,
    )

    merged_vecs: dict[int, list[tuple[np.ndarray, float]]] = defaultdict(list)
    for old_spk, vecs in raw_vecs.items():
        if old_spk in id_map:
            merged_vecs[id_map[old_spk]].extend(vecs)

    speaker_centroids: dict[int, np.ndarray] = {}
    for new_spk, vecs in merged_vecs.items():
        c = _weighted_centroid(vecs)
        if c is not None:
            speaker_centroids[new_spk] = c

    return cleaned_turns, speaker_centroids
