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
    while time.monotonic() - t0 < 5.0 and bg.chunks_done < 2:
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
                       model="turbo", mic_min_db=-40.0, pre_transcribed=pre)
    res = pipeline.run(job)
    # 꼬리(~3.2초)만 전사됨 (9초 전체가 아님)
    assert len(transcribe_calls) == 2 and all(d < 4.0 for d in transcribe_calls), transcribe_calls
    assert res.speakers == ["other"]
    assert res.utterances >= 2
