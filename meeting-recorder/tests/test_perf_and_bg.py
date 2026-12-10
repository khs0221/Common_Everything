"""온도 폴백 축소 및 녹음 중 백그라운드 미리 전사(2단계 A) 시험."""
import time

import numpy as np
import soundfile as sf

from mrec import bg_transcribe, pipeline, transcribe, vad
from mrec.recorder import LOOP_FILE, MIC_FILE

SR = 16000


def test_temperature_fallback_is_two_stages():
    assert transcribe.Transcriber.TEMPERATURES == (0.0, 0.2)


def test_choose_cut_avoids_mid_speech_split():
    # 끝까지 말이 이어지면 직전 무음 경계에서 끊음
    segs, cut = bg_transcribe._choose_cut([(1.0, 5.0), (8.0, 10.0)], 10.0)
    assert segs == [(1.0, 5.0)] and cut == 5.0
    # 끝에 무음 여유가 있으면 끝까지 다 포함
    segs2, cut2 = bg_transcribe._choose_cut([(1.0, 5.0), (6.0, 8.0)], 10.0)
    assert segs2 == [(1.0, 5.0), (6.0, 8.0)] and cut2 == 10.0


def test_background_transcriber_and_pipeline_tail_merge(tmp_path, monkeypatch):
    """녹음 중 미리 전사된 구간은 재사용하고, pipeline.run 은 남은 꼬리 구간만 전사해 합칩니다."""
    folder = tmp_path / "meet"
    folder.mkdir()
    audio = (0.05 * np.sin(2 * np.pi * 440 * np.arange(SR * 6) / SR)).astype(np.float32)
    sf.write(folder / MIC_FILE, audio, SR)
    sf.write(folder / LOOP_FILE, audio, SR)
    monkeypatch.setenv("MREC_GLOSSARY_DIR", str(tmp_path / "g"))
    (tmp_path / "g").mkdir()

    def fake_vad(wav_path, *a, **k):
        _, _, frames = bg_transcribe.wav_info(wav_path)
        dur = frames / SR
        return [(0.2, min(dur - 0.5, 1.5))] if dur >= 1.0 else []

    monkeypatch.setattr(vad, "speech_segments", fake_vad)

    transcribe_calls = []

    class FakeTr:
        def __init__(self, *a, **k):
            self.dropped = []

        def transcribe_file(self, wav16k, speech, lang, **k):
            _, _, frames = bg_transcribe.wav_info(wav16k)
            transcribe_calls.append(round(frames / SR, 1))
            return [transcribe.Segment(a, b, "hello", "en", [transcribe.Word(a, b, " hello", 0.9)]) for a, b in speech]

    monkeypatch.setattr(transcribe, "Transcriber", FakeTr)

    bg = bg_transcribe.BackgroundTranscriber(
        folder, language="en", model="turbo", mic_min_db=-40.0,
        chunk_seconds=2.5, poll_seconds=0.05, safe_lag_seconds=0.2)
    bg.start()

    t0 = time.monotonic()
    while time.monotonic() - t0 < 5.0 and bg.chunks_done < 4:
        time.sleep(0.05)
    pre = bg.stop()
    assert pre is not None and pre.has_any()
    assert pre.tracks["mic"].done_up_to >= 5.0
    assert pre.tracks["loop"].done_up_to >= 5.0

    # 이제 파일을 9초로 늘려(남은 꼬리 3.2초) pipeline.run 호출: 꼬리 구간만 전사되어야 함
    audio9 = (0.05 * np.sin(2 * np.pi * 440 * np.arange(SR * 9) / SR)).astype(np.float32)
    sf.write(folder / MIC_FILE, audio9, SR)
    sf.write(folder / LOOP_FILE, audio9, SR)
    transcribe_calls.clear()

    job = pipeline.Job(folder, folder / MIC_FILE, folder / LOOP_FILE, language="en",
                       model="turbo", mic_min_db=-40.0, pre_transcribed=pre,
                       enable_diarize=False, data_dir=tmp_path / "data")
    res = pipeline.run(job)
    # 꼬리(~4.0초)만 전사됨 (9초 전체가 아님)
    assert len(transcribe_calls) == 2 and all(d <= 4.5 for d in transcribe_calls), transcribe_calls
    assert res.speakers == ["other"]
    assert res.utterances >= 2


def test_transcriber_run_cancels_mid_stream():
    """전사 도중 취소 신호가 오면 다음 세그먼트 경계에서 즉시 InterruptedError 를 냅니다."""
    from types import SimpleNamespace as NS

    import pytest

    yielded = {"n": 0}

    class FakeWhisper:
        def transcribe(self, *a, **k):
            def gen():
                for i in range(10):
                    yielded["n"] += 1
                    yield NS(start=float(i), end=float(i + 1), text=f"seg{i}",
                             no_speech_prob=0.0, avg_logprob=-0.1, words=[])
            return gen(), NS(language="en", all_language_probs=[])

    tr = object.__new__(transcribe.Transcriber)
    tr.model = FakeWhisper()
    tr.beam_size = 1
    tr.prev_text = False
    tr.hotwords = None
    tr.hint_langs = ("en",)

    with pytest.raises(InterruptedError):
        tr._run(np.zeros(SR, dtype=np.float32), "en", False, cancel=lambda: yielded["n"] >= 2)
    assert yielded["n"] == 2


def test_bg_transcriber_never_overlaps_lid_and_turbo_and_releases_after_chunk(tmp_path, monkeypatch):
    """백그라운드 미리 전사는 언어 판별(small)과 전사(turbo) 모델을 동시에 메모리에 올리지 않고,
    청크가 끝나면 즉시 모델을 해제합니다(mkl_malloc 메모리 부족 방지)."""
    folder = tmp_path / "meet"
    folder.mkdir()
    audio = (0.05 * np.sin(2 * np.pi * 440 * np.arange(SR * 4) / SR)).astype(np.float32)
    sf.write(folder / LOOP_FILE, audio, SR)
    monkeypatch.setenv("MREC_GLOSSARY_DIR", str(tmp_path / "g"))
    (tmp_path / "g").mkdir()
    monkeypatch.setattr(vad, "speech_segments", lambda *a, **k: [(0.2, 1.5)])

    live = {"count": 0, "max": 0}

    class TrackedTr:
        def __init__(self, *a, model="turbo", **k):
            self.model_name = model
            self.dropped = []
            live["count"] += 1
            live["max"] = max(live["max"], live["count"])

        def __del__(self):
            live["count"] -= 1

        def detect_language_runs(self, wav, segs, cancel=None):
            return [("en", list(segs))]

        def transcribe_file(self, wav, segs, lang, **k):
            return [transcribe.Segment(a, b, "hi", "en", [transcribe.Word(a, b, " hi", 0.9)]) for a, b in segs]

    monkeypatch.setattr(transcribe, "Transcriber", TrackedTr)

    bg = bg_transcribe.BackgroundTranscriber(
        folder, language=None, model="turbo", lid_model="small",
        chunk_seconds=2.5, poll_seconds=0.05, safe_lag_seconds=0.2)
    bg.start()
    t0 = time.monotonic()
    while time.monotonic() - t0 < 5.0 and bg.chunks_done < 1:
        time.sleep(0.05)
    pre = bg.wait_and_collect(timeout=5.0)
    assert pre is not None and pre.has_any()
    assert not bg.is_alive()
    assert live["max"] == 1, f"동시에 2개 모델이 올라감: max={live['max']}"
    assert live["count"] == 0, f"청크 종료 후 모델이 해제되지 않음: count={live['count']}"

