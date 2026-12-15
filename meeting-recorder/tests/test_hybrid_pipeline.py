"""A+B+C+Voiceprint 하이브리드 파이프라인 통합 시험(모델/soundfile 없이 모의 객체로 검증)."""
from __future__ import annotations

import json
import shutil
import wave
from pathlib import Path

import numpy as np

from mrec import diarize, models, output, pipeline, teams_log, voiceprint
from mrec.diarize import Turn
from mrec.recorder import LOOP_FILE, MIC_FILE
from mrec.transcribe import Segment


def _write_dummy_wav(path: Path, seconds: float = 20.0, sr: int = 16000) -> Path:
    n = int(round(seconds * sr))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"\x00\x00" * n)
    return path


def _patch_audio_and_asr(monkeypatch, mic_segs: list[Segment], loop_segs: list[Segment], duration_s: float = 20.0):
    from mrec import vad
    from mrec import transcribe as tr_mod

    monkeypatch.setattr(pipeline, "prepare_16k_mono", lambda src, dst: shutil.copyfile(src, dst) or dst)
    monkeypatch.setattr(pipeline, "wav_info", lambda p: (16000, 1, int(round(duration_s * 16000))))
    monkeypatch.setattr(
        voiceprint,
        "read_segment",
        lambda wav, s, e: np.ones(max(1, int(round((e - s) * 16000))), dtype=np.float32) * 0.1,
    )
    monkeypatch.setattr(vad, "speech_segments", lambda wav, *a, **k: [(0.0, duration_s)])

    class FakeTranscriber:
        def __init__(self, *a, **k):
            self.dropped = []
            self.last_lang_stats = {}
            self.last_unsure = None
            self.guard = True
            self.recheck = False
            self.hotwords = None
            self.hint_vocab_text = None

        def detect_language_runs(self, wav, segs, **k):
            return None

        def transcribe_file(self, wav, segs, lang, **k):
            if "mic" in Path(wav).name:
                return list(mic_segs)
            return list(loop_segs)

    monkeypatch.setattr(tr_mod, "Transcriber", FakeTranscriber)


def _touch_diarize_models(monkeypatch, tmp_path: Path):
    mdir = tmp_path / "models"
    for rel in (models.SEGMENTATION, models.EMBEDDING):
        p = mdir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"fake-onnx")
    monkeypatch.setenv("MREC_MODELS_DIR", str(mdir))


def test_c_only_web_teams_when_diarize_disabled_enrolls_voiceprints(tmp_path, monkeypatch):
    _touch_diarize_models(monkeypatch, tmp_path)
    folder = tmp_path / "meeting_c"
    folder.mkdir()
    mic = _write_dummy_wav(folder / MIC_FILE, 15.0)
    loop = _write_dummy_wav(folder / LOOP_FILE, 15.0)
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    base_epoch = 1700000000.0
    log_file = data_dir / "teams_speakers.jsonl"
    events = [
        {"ts_ms": int((base_epoch + 0.0) * 1000), "speakers": ["김OO"]},
        {"ts_ms": int((base_epoch + 5.0) * 1000), "speakers": []},
        {"ts_ms": int((base_epoch + 6.0) * 1000), "speakers": ["이OO"]},
        {"ts_ms": int((base_epoch + 11.0) * 1000), "speakers": []},
    ]
    log_file.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")

    mic_segs = [Segment(0.0, 1.0, "회의 시작합니다.", "ko")]
    loop_segs = [
        Segment(0.5, 4.5, "안녕하세요 김입니다.", "ko"),   # 4.0s solo -> auto-enrolled
        Segment(6.5, 10.5, "반갑습니다 이입니다.", "ko"),  # 4.0s solo -> auto-enrolled
    ]
    _patch_audio_and_asr(monkeypatch, mic_segs, loop_segs, duration_s=15.0)

    diarize_called = {"n": 0}
    monkeypatch.setattr(
        diarize,
        "diarize_file",
        lambda *a, **k: (diarize_called.__setitem__("n", diarize_called["n"] + 1) or ([], {})),
    )

    emb_seq = [
        np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32),
        np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32),
    ]
    monkeypatch.setattr(diarize, "make_embedder", lambda *a, **k: object())
    monkeypatch.setattr(diarize, "extract_embedding", lambda emb, seg: emb_seq.pop(0))

    job = pipeline.Job(
        folder=folder,
        mic=mic,
        loop=loop,
        language="ko",
        meta={"started_epoch_s": base_epoch},
        enable_diarize=False,
        data_dir=data_dir,
    )
    res = pipeline.run(job)

    assert diarize_called["n"] == 0
    utts, meta, names = output.load_result_json(folder)
    assert meta["speaker_mode"] == "teams_web"
    assert names["t:김OO"] == "김OO"
    assert names["t:이OO"] == "이OO"
    md = res.outputs["record"].read_text(encoding="utf-8-sig")
    assert "김OO:" in md and "이OO:" in md
    assert "웹 팀즈 실시간 매칭" in md

    store = voiceprint.VoiceprintStore(data_dir=data_dir)
    prof_names = {p["name"] for p in store.list_profiles()}
    assert prof_names == {"김OO", "이OO"}


def test_a_diarize_voiceprint_and_b_copilot_hint(tmp_path, monkeypatch):
    _touch_diarize_models(monkeypatch, tmp_path)
    folder = tmp_path / "meeting_ab"
    folder.mkdir()
    mic = _write_dummy_wav(folder / MIC_FILE, 15.0)
    loop = _write_dummy_wav(folder / LOOP_FILE, 15.0)
    data_dir = tmp_path / "data"

    # 김OO 성문을 미리 등록
    store = voiceprint.VoiceprintStore(data_dir=data_dir)
    vec_kim = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    vec_lee = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)
    store.enroll_vectors("김OO", [(vec_kim, 4.0)])
    store.save()

    mic_segs = [Segment(0.0, 1.5, "다들 오셨죠?", "ko")]
    loop_segs = [
        Segment(2.0, 6.0, "네 김OO입니다.", "ko"),
        Segment(7.0, 11.0, "저는 새로 참여했습니다.", "ko"),
    ]
    _patch_audio_and_asr(monkeypatch, mic_segs, loop_segs, duration_s=15.0)

    monkeypatch.setattr(
        diarize,
        "diarize_file",
        lambda *a, **k: (
            [Turn(2.0, 6.0, 0), Turn(7.0, 11.0, 1)],
            {0: vec_kim, 1: vec_lee},
        ),
    )

    job = pipeline.Job(
        folder=folder,
        mic=mic,
        loop=loop,
        language="ko",
        attendees=["김OO", "이OO", "박OO"],
        data_dir=data_dir,
    )
    res = pipeline.run(job)

    _, meta, names = output.load_result_json(folder)
    assert meta["speaker_mode"] == "diarize+voiceprint"
    assert names == {"spk1": "김OO"}
    assert "spk1" in meta["voiceprint_matched"]

    copilot_txt = res.outputs["copilot"].read_text(encoding="utf-8-sig")
    assert "김OO: 네 김OO입니다." in copilot_txt
    assert "참석자 2: 저는 새로 참여했습니다." in copilot_txt
    assert "추가 요청(화자 이름 추정)" in copilot_txt
    assert "김OO, 이OO, 박OO" in copilot_txt
    assert "참석자 2" in copilot_txt


def test_manual_b_enroll_speaker_from_result(tmp_path, monkeypatch):
    _touch_diarize_models(monkeypatch, tmp_path)
    folder = tmp_path / "meeting_enroll"
    folder.mkdir()
    _write_dummy_wav(folder / LOOP_FILE, 15.0)
    data_dir = tmp_path / "data"

    utts = [
        output.Utterance(0.0, 2.0, "me", "안녕하세요."),
        output.Utterance(2.5, 6.5, "spk1", "단독 발화 4초입니다."),
        output.Utterance(7.0, 8.5, "spk1", "짧은 발화 1.5초."),
        output.Utterance(9.0, 13.0, "spk2", "다른 참석자 발화."),
    ]
    output.write_outputs(folder, utts, {"seconds": 15.0, "language": "ko", "speaker_mode": "diarize"})

    monkeypatch.setattr(pipeline, "prepare_16k_mono", lambda src, dst: shutil.copyfile(src, dst) or dst)
    monkeypatch.setattr(
        voiceprint,
        "read_segment",
        lambda wav, s, e: np.ones(max(1, int(round((e - s) * 16000))), dtype=np.float32) * 0.1,
    )
    monkeypatch.setattr(diarize, "make_embedder", lambda *a, **k: object())
    monkeypatch.setattr(
        diarize,
        "extract_embedding",
        lambda emb, seg: np.array([0.0, 0.0, 1.0, 0.0], dtype=np.float32),
    )

    res = pipeline.enroll_speaker_from_result(folder, "spk1", "박OO", data_dir=data_dir)
    assert res["name"] == "박OO"
    assert res["spans"] == 1
    assert res["accepted"] == 1

    _, _, names = output.load_result_json(folder)
    assert names["spk1"] == "박OO"
    md = (folder / output.RECORD_MD).read_text(encoding="utf-8-sig")
    assert "박OO:** 단독 발화 4초입니다." in md

    store = voiceprint.VoiceprintStore(data_dir=data_dir)
    profs = store.list_profiles()
    assert len(profs) == 1 and profs[0]["name"] == "박OO" and profs[0]["sample_count"] == 1


def test_hybrid_partial_teams_propagates_name_to_uncovered_diarize_cluster(tmp_path, monkeypatch):
    """Teams 로그가 일부 구간만 덮고 성문 유사도가 임계값 미만이어도, 같은 회의의 spkN 클러스터에 실명이 전파됩니다."""
    _touch_diarize_models(monkeypatch, tmp_path)
    folder = tmp_path / "meeting_hybrid_prop"
    folder.mkdir()
    mic = _write_dummy_wav(folder / MIC_FILE, 30.0)
    loop = _write_dummy_wav(folder / LOOP_FILE, 30.0)
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    base_epoch = 1700001000.0
    log_file = data_dir / "teams_speakers.jsonl"
    # 첫 발화(1~5초)만 Teams 로그에 잡히고, 두 번째 발화(16~20초)는 로그 누락
    events = [
        {"ts_ms": int((base_epoch + 1.0) * 1000), "speakers": ["Radim"]},
        {"ts_ms": int((base_epoch + 5.5) * 1000), "speakers": []},
    ]
    log_file.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")

    mic_segs = [Segment(0.0, 0.8, "시작합니다.", "ko")]
    loop_segs = [
        Segment(1.0, 5.0, "First part from Radim.", "en"),
        Segment(16.0, 20.0, "Second part from Radim when log dropped.", "en"),
    ]
    _patch_audio_and_asr(monkeypatch, mic_segs, loop_segs, duration_s=30.0)

    # 두 발화가 같은 화자 클러스터(spk1)로 묶였지만, 성문 벡터는 의도적으로 유사도 낮게(0.0) 반환
    monkeypatch.setattr(
        diarize,
        "diarize_file",
        lambda *a, **k: (
            [Turn(1.0, 5.0, 0), Turn(16.0, 20.0, 0)],
            {0: np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)},
        ),
    )
    monkeypatch.setattr(diarize, "make_embedder", lambda *a, **k: object())
    monkeypatch.setattr(
        diarize,
        "extract_embedding",
        lambda emb, seg: np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32),
    )

    job = pipeline.Job(
        folder=folder,
        mic=mic,
        loop=loop,
        language="en",
        meta={"started_epoch_s": base_epoch},
        data_dir=data_dir,
    )
    res = pipeline.run(job)
    transcript = res.outputs["transcript"].read_text(encoding="utf-8-sig")
    assert "Radim: First part from Radim." in transcript
    assert "Radim: Second part from Radim when log dropped." in transcript
    assert "참석자 1" not in transcript


def test_existing_voiceprint_wins_over_teams_name_and_blocks_duplicate_enroll(tmp_path, monkeypatch):
    """Teams 로그가 100% 덮어도 오디오 화자 분리를 실행하고, 기존 성문 이름이 최우선되며 중복 프로필을 만들지 않습니다."""
    _touch_diarize_models(monkeypatch, tmp_path)
    folder = tmp_path / "meeting_vp_priority"
    folder.mkdir()
    mic = _write_dummy_wav(folder / MIC_FILE, 20.0)
    loop = _write_dummy_wav(folder / LOOP_FILE, 20.0)
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    vec_kim = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    vec_lee = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)

    # 사용자가 미리 '김OO' 으로 성문을 등록해 둔 상태
    store = voiceprint.VoiceprintStore(data_dir=data_dir)
    store.enroll_vectors("김OO", [(vec_kim, 4.5)])
    store.save()

    base_epoch = 1700002000.0
    log_file = data_dir / "teams_speakers.jsonl"
    # Teams 로그는 긴 표기('김OO kim01 개발팀')와 신규 화자('이OO lee02 품질팀')로 100% 기록
    events = [
        {"ts_ms": int((base_epoch + 1.0) * 1000), "speakers": ["김OO kim01 개발팀"]},
        {"ts_ms": int((base_epoch + 5.5) * 1000), "speakers": []},
        {"ts_ms": int((base_epoch + 7.0) * 1000), "speakers": ["이OO lee02 품질팀"]},
        {"ts_ms": int((base_epoch + 11.5) * 1000), "speakers": []},
    ]
    log_file.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")

    mic_segs = [Segment(0.0, 0.8, "회의 시작합니다.", "ko")]
    loop_segs = [
        Segment(1.0, 5.0, "안녕하세요 김입니다.", "ko"),
        Segment(7.0, 11.0, "안녕하세요 이입니다.", "ko"),
    ]
    _patch_audio_and_asr(monkeypatch, mic_segs, loop_segs, duration_s=20.0)

    diarize_called = {"n": 0}
    def fake_diarize(*a, **k):
        diarize_called["n"] += 1
        return [Turn(1.0, 5.0, 0), Turn(7.0, 11.0, 1)], {0: vec_kim, 1: vec_lee}

    monkeypatch.setattr(diarize, "diarize_file", fake_diarize)
    # 자동 성문 학습 시 첫 구간은 vec_kim, 둘째 구간은 vec_lee 반환
    emb_seq = [vec_kim, vec_lee]
    monkeypatch.setattr(diarize, "make_embedder", lambda *a, **k: object())
    monkeypatch.setattr(diarize, "extract_embedding", lambda emb, seg: emb_seq.pop(0))

    job = pipeline.Job(
        folder=folder,
        mic=mic,
        loop=loop,
        language="ko",
        meta={"started_epoch_s": base_epoch},
        data_dir=data_dir,
    )
    res = pipeline.run(job)

    # 100% Teams 커버리지여도 오디오 화자 분리가 실행됨
    assert diarize_called["n"] == 1
    _, meta, names = output.load_result_json(folder)
    assert meta["speaker_mode"] == "hybrid"
    assert names["spk1"] == "김OO"
    assert names["spk2"] == "이OO lee02 품질팀"

    transcript = res.outputs["transcript"].read_text(encoding="utf-8-sig")
    assert "김OO: 안녕하세요 김입니다." in transcript
    assert "김OO kim01 개발팀" not in transcript
    assert "이OO lee02 품질팀: 안녕하세요 이입니다." in transcript

    # 기존 성문과 일치하는 '김OO kim01 개발팀'은 중복 프로필로 등록되지 않음
    reloaded = voiceprint.VoiceprintStore(data_dir=data_dir)
    assert {p["name"] for p in reloaded.list_profiles()} == {"김OO", "이OO lee02 품질팀"}
    assert meta["voiceprint_enrolled"]["김OO kim01 개발팀"]["matched_existing"] == "김OO"


def test_teams_lag_compensation_and_minimize_dropout_keep_accurate_speakers(tmp_path, monkeypatch):
    """Teams 테두리가 +1.5초 늦게 뜨고 회의 중반 창 최소화로 로그가 끊겨도 전 구간 화자가 정확히 유지됩니다."""
    _touch_diarize_models(monkeypatch, tmp_path)
    folder = tmp_path / "meeting_lag_min"
    folder.mkdir()
    mic = _write_dummy_wav(folder / MIC_FILE, 30.0)
    loop = _write_dummy_wav(folder / LOOP_FILE, 30.0)
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    base_epoch = 1700003000.0
    log_file = data_dir / "teams_speakers.jsonl"
    # 실제 발화: Radim [1, 5] & [15, 19], 박OO [5.2, 9.2] & [20, 24]
    # Teams 로그는 +1.5초 지연되고, 12초 이후 창 최소화로 완전히 중단됨
    events = [
        {"ts_ms": int((base_epoch + 2.5) * 1000), "speakers": ["Radim"]},
        {"ts_ms": int((base_epoch + 6.7) * 1000), "speakers": ["박OO"]},
        {"ts_ms": int((base_epoch + 10.7) * 1000), "speakers": []},
    ]
    log_file.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")

    mic_segs = [Segment(0.0, 0.5, "네 시작할게요.", "ko")]
    loop_segs = [
        Segment(1.0, 5.0, "Radim first turn.", "en"),
        Segment(5.2, 9.2, "박OO 첫 발언입니다.", "ko"),
        Segment(15.0, 19.0, "Radim after minimize.", "en"),
        Segment(20.0, 24.0, "박OO 최소화 이후 발언.", "ko"),
    ]
    _patch_audio_and_asr(monkeypatch, mic_segs, loop_segs, duration_s=30.0)

    vec_r = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    vec_p = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)
    monkeypatch.setattr(
        diarize,
        "diarize_file",
        lambda *a, **k: (
            [Turn(1.0, 5.0, 0), Turn(5.2, 9.2, 1), Turn(15.0, 19.0, 0), Turn(20.0, 24.0, 1)],
            {0: vec_r, 1: vec_p},
        ),
    )
    monkeypatch.setattr(diarize, "make_embedder", lambda *a, **k: object())
    monkeypatch.setattr(diarize, "extract_embedding", lambda emb, seg: vec_r)

    job = pipeline.Job(
        folder=folder,
        mic=mic,
        loop=loop,
        meta={"started_epoch_s": base_epoch},
        data_dir=data_dir,
    )
    res = pipeline.run(job)
    _, meta, _ = output.load_result_json(folder)
    assert meta["teams_lag_s"] >= 1.0
    transcript = res.outputs["transcript"].read_text(encoding="utf-8-sig")
    assert "Radim: Radim first turn." in transcript
    assert "박OO: 박OO 첫 발언입니다." in transcript
    assert "Radim: Radim after minimize." in transcript
    assert "박OO: 박OO 최소화 이후 발언." in transcript


def test_mixed_cluster_splits_using_teams_log(tmp_path, monkeypatch):
    """오디오 화자 분리가 비슷한 두 목소리를 한 클러스터(spk1)로 묶었을 때 Teams 로그로 분리합니다."""
    _touch_diarize_models(monkeypatch, tmp_path)
    folder = tmp_path / "meeting_mixed"
    folder.mkdir()
    mic = _write_dummy_wav(folder / MIC_FILE, 20.0)
    loop = _write_dummy_wav(folder / LOOP_FILE, 20.0)
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    base_epoch = 1700004000.0
    log_file = data_dir / "teams_speakers.jsonl"
    events = [
        {"ts_ms": int((base_epoch + 1.0) * 1000), "speakers": ["김OO"]},
        {"ts_ms": int((base_epoch + 7.0) * 1000), "speakers": []},
        {"ts_ms": int((base_epoch + 8.0) * 1000), "speakers": ["이OO"]},
        {"ts_ms": int((base_epoch + 14.0) * 1000), "speakers": []},
    ]
    log_file.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")

    mic_segs = [Segment(0.0, 0.5, "네.", "ko")]
    loop_segs = [
        Segment(1.0, 7.0, "김OO의 긴 발언입니다.", "ko"),
        Segment(8.0, 14.0, "이OO의 긴 발언입니다.", "ko"),
    ]
    _patch_audio_and_asr(monkeypatch, mic_segs, loop_segs, duration_s=20.0)

    # 오디오 화자 분리가 두 사람을 모두 speaker=0 (spk1) 하나로 합쳐 버린 상황
    monkeypatch.setattr(
        diarize,
        "diarize_file",
        lambda *a, **k: (
            [Turn(1.0, 7.0, 0), Turn(8.0, 14.0, 0)],
            {0: np.array([0.7, 0.7, 0.0, 0.0], dtype=np.float32)},
        ),
    )
    emb_seq = [
        np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32),
        np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32),
    ]
    monkeypatch.setattr(diarize, "make_embedder", lambda *a, **k: object())
    monkeypatch.setattr(diarize, "extract_embedding", lambda emb, seg: emb_seq.pop(0))

    job = pipeline.Job(
        folder=folder,
        mic=mic,
        loop=loop,
        language="ko",
        meta={"started_epoch_s": base_epoch},
        data_dir=data_dir,
    )
    res = pipeline.run(job)
    transcript = res.outputs["transcript"].read_text(encoding="utf-8-sig")
    assert "김OO: 김OO의 긴 발언입니다." in transcript
    assert "이OO: 이OO의 긴 발언입니다." in transcript


