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


def test_c_only_web_teams_skips_diarizer_and_enrolls_voiceprints(tmp_path, monkeypatch):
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

