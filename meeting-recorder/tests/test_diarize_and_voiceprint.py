"""mrec.diarize 및 mrec.voiceprint 단위 테스트 (외부 ONNX 모델·soundfile 불필요)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from mrec import diarize, voiceprint
from mrec.diarize import Turn


class FakeStream:
    def __init__(self):
        self.samples = None
        self.sr = None
        self.finished = False

    def accept_waveform(self, sr: int, samples: np.ndarray) -> None:
        self.sr = sr
        self.samples = np.asarray(samples, dtype=np.float32)

    def input_finished(self) -> None:
        self.finished = True


class FakeEmbedder:
    def __init__(self, fn=None, ready: bool = True):
        self._fn = fn or (lambda samples: np.array([3.0, 4.0, 0.0, 0.0], dtype=np.float32))
        self._ready = ready

    def create_stream(self) -> FakeStream:
        return FakeStream()

    def is_ready(self, stream: FakeStream) -> bool:
        return self._ready and stream.finished

    def compute(self, stream: FakeStream) -> np.ndarray:
        return self._fn(stream.samples)


def _unit(*vals: float) -> np.ndarray:
    v = np.array(vals, dtype=np.float32)
    return v / np.linalg.norm(v)


# ---------------------------------------------------------------------------
# diarize tests
# ---------------------------------------------------------------------------


def test_diarize_anti_oversegmentation_constants():
    assert diarize.DEFAULT_THRESHOLD == 0.68
    assert diarize.MAX_AUTO_SPEAKERS == 15
    assert diarize.MIN_DURATION_ON == 1.2
    assert diarize.MIN_DURATION_OFF == 0.5
    assert diarize.SHORT_TURN_S == 1.5
    assert diarize.MINOR_SPEAKER_RATIO == 0.03
    assert diarize.MINOR_SPEAKER_MAX_TURNS == 2
    assert diarize.PACK_SKIP_RATIO == 0.50
    assert diarize.PACK_GAP_S == 1.2


def test_extract_embedding_length_and_normalization():
    emb = FakeEmbedder()
    # 0.5초(< 0.8초)는 None
    short = np.zeros(int(0.5 * 16000), dtype=np.float32)
    assert diarize.extract_embedding(emb, short) is None

    # 1.0초(>= 0.8초)는 L2 정규화된 float32 1D 벡터
    valid = np.ones(16000, dtype=np.float32)
    vec = diarize.extract_embedding(emb, valid)
    assert vec is not None
    assert vec.dtype == np.float32
    assert vec.ndim == 1
    assert np.isclose(np.linalg.norm(vec), 1.0, atol=1e-5)
    assert np.allclose(vec, np.array([0.6, 0.8, 0.0, 0.0], dtype=np.float32), atol=1e-5)

    # 0 벡터 또는 준비 미완료는 None
    zero_emb = FakeEmbedder(fn=lambda _: np.zeros(4, dtype=np.float32))
    assert diarize.extract_embedding(zero_emb, valid) is None
    not_ready = FakeEmbedder(ready=False)
    assert diarize.extract_embedding(not_ready, valid) is None


def test_postprocess_empty():
    turns, id_map = diarize.postprocess_turns([])
    assert turns == []
    assert id_map == {}


def test_postprocess_step1_absorbs_short_isolated_turn():
    turns = [
        Turn(0.0, 10.0, 5),
        Turn(10.5, 11.4, 9),   # 0.9s 고립 짧은 턴, spk 5와 0.5초 거리
        Turn(12.0, 22.0, 5),
    ]
    cleaned, id_map = diarize.postprocess_turns(turns)
    assert len(cleaned) == 3
    assert {t.speaker for t in cleaned} == {0}
    assert id_map[5] == 0
    assert id_map[9] == 0


def test_postprocess_step2_prunes_minor_ghost_by_centroid():
    # 총 100초 발화 중 spk 7은 2.0초(2% < 3%, 1턴 <= 2) -> 유령 화자
    # spk 7은 시간상 spk 1에 가깝지만 임베딩은 spk 2와 거의 동일
    turns = [
        Turn(0.0, 48.0, 1),
        Turn(50.0, 52.0, 7),   # 2.0s >= SHORT_TURN_S 이므로 Step 1 통과 후 Step 2에서 정리
        Turn(55.0, 105.0, 2),
    ]
    centroids = {
        1: _unit(1.0, 0.0, 0.0),
        2: _unit(0.0, 1.0, 0.0),
        7: _unit(0.05, 0.99, 0.0),
    }
    cleaned, id_map = diarize.postprocess_turns(turns, centroids=centroids)
    assert {t.speaker for t in cleaned} == {0, 1}
    # spk 1 -> 0, spk 2 -> 1, spk 7 -> spk 2(1)로 병합
    assert id_map == {1: 0, 2: 1, 7: 1}
    assert [t.speaker for t in cleaned] == [0, 1, 1]


def test_postprocess_step2_prunes_minor_ghost_by_temporal_when_no_centroids():
    turns = [
        Turn(0.0, 50.0, 10),
        Turn(50.2, 52.0, 99),  # 1.8s (< 3%), spk 10에 가장 가까움
        Turn(80.0, 130.0, 20),
    ]
    cleaned, id_map = diarize.postprocess_turns(turns, centroids=None)
    assert id_map == {10: 0, 99: 0, 20: 1}
    assert [t.speaker for t in cleaned] == [0, 0, 1]


def test_postprocess_step3_max_speakers_merges_most_similar_pair():
    turns = [
        Turn(0.0, 10.0, 3),
        Turn(10.5, 20.5, 1),
        Turn(21.0, 31.0, 2),
        Turn(31.5, 38.5, 4),
    ]
    # spk 2와 spk 4가 가장 유사 -> max_speakers=3이면 4가 2로 병합
    centroids = {
        3: _unit(1.0, 0.0, 0.0),
        1: _unit(0.0, 1.0, 0.0),
        2: _unit(0.0, 0.0, 1.0),
        4: _unit(0.0, 0.1, 0.99),
    }
    cleaned, id_map = diarize.postprocess_turns(turns, centroids=centroids, max_speakers=3)
    assert len({t.speaker for t in cleaned}) == 3
    # 첫 등장 순서: 3 -> 0, 1 -> 1, 2 -> 2 (4는 2에 병합되어 2)
    assert id_map == {3: 0, 1: 1, 2: 2, 4: 2}
    assert [t.speaker for t in cleaned] == [0, 1, 2, 2]


def test_postprocess_step3_max_speakers_without_centroids():
    turns = [
        Turn(0.0, 20.0, 10),
        Turn(20.5, 25.5, 30),  # 가장 짧은 5초 화자, spk 10에 인접
        Turn(40.0, 60.0, 20),
    ]
    cleaned, id_map = diarize.postprocess_turns(turns, centroids=None, max_speakers=2)
    assert len({t.speaker for t in cleaned}) == 2
    assert id_map[10] == 0
    assert id_map[30] == 0
    assert id_map[20] == 1


def test_diarize_file_end_to_end_mocked(monkeypatch, tmp_path):
    wav = tmp_path / "meeting.wav"
    wav.write_bytes(b"fake")

    class FakeResult:
        def __init__(self, items):
            self._items = items

        def sort_by_start_time(self):
            return sorted(self._items, key=lambda x: (x.start, x.end))

    class FakeDiarizer:
        sample_rate = 16000

        def process(self, audio, callback=None):
            if callback:
                callback(1, 2)
                callback(2, 2)
            return FakeResult([
                SimpleNamespace(start=0.0, end=5.0, speaker=2),
                SimpleNamespace(start=5.5, end=10.5, speaker=0),
                SimpleNamespace(start=11.0, end=16.0, speaker=5),
            ])

    # 구간별로 서로 다른 신호 값을 돌려주어 FakeEmbedder가 화자별 벡터를 구분하도록 함
    def fake_read_all(_path):
        return np.ones(16000 * 20, dtype=np.float32)

    def fake_read_segment(_path, start_s, end_s):
        n = int(round((end_s - start_s) * 16000))
        if start_s < 5.2:
            return np.full(n, 1.0, dtype=np.float32)
        if start_s < 10.7:
            return np.full(n, 2.0, dtype=np.float32)
        return np.full(n, 3.0, dtype=np.float32)

    def fake_embed_fn(samples):
        val = float(samples[0])
        if val == 1.0:
            return _unit(1.0, 0.0, 0.0)
        if val == 2.0:
            return _unit(0.0, 1.0, 0.0)
        return _unit(0.05, 0.99, 0.0)  # spk 5는 spk 0과 매우 유사

    monkeypatch.setattr(diarize, "make_diarizer", lambda **kw: FakeDiarizer())
    monkeypatch.setattr(diarize, "make_embedder", lambda **kw: FakeEmbedder(fake_embed_fn))
    monkeypatch.setattr(diarize, "read_all", fake_read_all)
    monkeypatch.setattr(diarize, "read_segment", fake_read_segment)

    progress_vals = []
    turns, centroids = diarize.diarize_file(
        wav,
        max_speakers=2,
        progress_cb=progress_vals.append,
    )
    assert progress_vals == [0.5, 1.0]
    assert len({t.speaker for t in turns}) == 2
    assert [t.speaker for t in turns] == [0, 1, 1]
    assert set(centroids.keys()) == {0, 1}
    assert np.isclose(np.linalg.norm(centroids[0]), 1.0, atol=1e-5)
    assert np.isclose(np.linalg.norm(centroids[1]), 1.0, atol=1e-5)


# ---------------------------------------------------------------------------
# voiceprint tests
# ---------------------------------------------------------------------------


def test_default_data_dir_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("MREC_DATA_DIR", str(tmp_path / "custom_data"))
    assert voiceprint.default_data_dir() == tmp_path / "custom_data"
    assert voiceprint.voiceprints_path() == tmp_path / "custom_data" / "voiceprints.json"


def test_voiceprint_enroll_pollution_resistance_and_persistence(tmp_path):
    store = voiceprint.VoiceprintStore(data_dir=tmp_path)
    base_vec = _unit(1.0, 0.0, 0.0, 0.0)
    near_vec = _unit(0.95, 0.31, 0.0, 0.0)     # cosine ~0.95 >= 0.45
    outlier_vec = _unit(0.1, 0.99, 0.0, 0.0)   # cosine ~0.10 < 0.45

    res = store.enroll_vectors(
        "김철수",
        [
            (base_vec, 2.5),      # < 3.0초 -> 거부
            (base_vec, 4.0),      # 정상 등록 (1)
            (near_vec, 5.0),      # 정상 업데이트 (2)
            (outlier_vec, 6.0),   # 이상치 -> 거부
        ],
    )
    assert res == {"accepted": 2, "rejected": 2, "total_samples": 2}

    store.save()
    assert voiceprint.voiceprints_path(tmp_path).is_file()

    # 디스크에서 다시 읽어 검증
    reloaded = voiceprint.VoiceprintStore(data_dir=tmp_path)
    profiles = reloaded.list_profiles()
    assert len(profiles) == 1
    assert profiles[0]["name"] == "김철수"
    assert profiles[0]["sample_count"] == 2
    assert profiles[0]["total_sec"] == pytest.approx(9.0)
    assert profiles[0]["updated_at"] != ""

    assert reloaded.delete_profile("김철수") is True
    assert reloaded.delete_profile("없는사람") is False
    assert reloaded.list_profiles() == []


def test_voiceprint_max_weight_samples_cap(tmp_path):
    store = voiceprint.VoiceprintStore(data_dir=tmp_path)
    v0 = _unit(1.0, 0.0)
    # 60개 샘플 학습 (MAX_WEIGHT_SAMPLES=50 상한 도달)
    store.enroll_vectors("화자A", [(v0, 3.5)] * 60)
    # 약간 다른 유효 벡터 추가 (cosine ~0.8 > 0.45)
    v_shift = _unit(0.8, 0.6)
    res = store.enroll_vectors("화자A", [(v_shift, 4.0)])
    assert res["accepted"] == 1
    assert res["total_samples"] == 61

    # 가중치가 50으로 제한되었으므로 새 벡터의 y 성분은 0.6 / norm([50.8, 0.6])
    expected = _unit(50.0 * 1.0 + 0.8, 0.6)
    actual = store._profiles["화자A"]["centroid"]
    assert np.allclose(actual, expected, atol=1e-5)


def test_voiceprint_match_clusters_bonus_and_greedy_1to1(tmp_path):
    store = voiceprint.VoiceprintStore(data_dir=tmp_path)
    store.enroll_vectors("Alice", [(_unit(1.0, 0.0, 0.0), 4.0)])
    store.enroll_vectors("Bob", [(_unit(0.0, 1.0, 0.0), 4.0)])

    # spk1은 Alice와 0.99, spk2는 Alice와 0.80 -> Alice는 spk1에만 1대1 배정
    # spk3은 Bob과 raw sim 0.55 (< 0.58), attendee_names에 " bob "이 있으면 +0.05 = 0.60 >= 0.58
    clusters = {
        "spk1": _unit(0.99, 0.14, 0.0),
        "spk2": _unit(0.80, 0.0, 0.60),
        "spk3": _unit(0.0, 0.55, 0.8352),
    }

    # 참석자 가산점 없이 매칭: spk3은 0.55 < 0.58 이므로 미매칭
    m_no_bonus = store.match_clusters(clusters)
    assert set(m_no_bonus.keys()) == {"spk1"}
    assert m_no_bonus["spk1"][0] == "Alice"
    assert m_no_bonus["spk1"][1] > 0.95

    # 참석자 가산점 포함: spk3 -> Bob 매칭, 반환 점수는 raw cosine sim(~0.55)
    m_bonus = store.match_clusters(clusters, attendee_names=["  bob  "])
    assert set(m_bonus.keys()) == {"spk1", "spk3"}
    assert m_bonus["spk1"][0] == "Alice"
    assert m_bonus["spk3"][0] == "Bob"
    assert 0.53 <= m_bonus["spk3"][1] < voiceprint.MATCH_THRESHOLD


def test_voiceprint_has_profile_and_find_matching_profile(tmp_path):
    store = voiceprint.VoiceprintStore(data_dir=tmp_path)
    store.enroll_vectors("홍길동", [(_unit(1.0, 0.0, 0.0), 4.0)])

    assert store.has_profile("홍길동") is True
    assert store.has_profile(" 홍길동 ") is True
    assert store.has_profile("없는사람") is False

    hit = store.find_matching_profile(_unit(0.9, 0.43, 0.0))
    assert hit is not None
    assert hit[0] == "홍길동"
    assert hit[1] >= 0.85

    miss = store.find_matching_profile(_unit(0.0, 1.0, 0.0))
    assert miss is None


def test_extract_and_enroll_from_wav(monkeypatch, tmp_path):
    store = voiceprint.VoiceprintStore(data_dir=tmp_path)
    wav = tmp_path / "rec.wav"
    wav.write_bytes(b"fake")

    monkeypatch.setattr(
        voiceprint,
        "read_segment",
        lambda _p, s, e: np.ones(int(round((e - s) * 16000)), dtype=np.float32),
    )
    emb = FakeEmbedder(fn=lambda _: _unit(0.0, 0.0, 1.0))

    res = voiceprint.extract_and_enroll_from_wav(
        store,
        wav,
        "이영희",
        [(0.0, 2.0), (5.0, 9.5), (12.0, 16.0)],
        embedder=emb,
    )
    assert res == {"accepted": 2, "rejected": 1, "total_samples": 2}
    assert store.list_profiles()[0]["name"] == "이영희"


def test_merge_speech_spans_merges_overlaps():
    merged = diarize._merge_speech_spans([(0.0, 2.0), (1.5, 4.0), (5.0, 6.0)])
    assert merged == [(0.0, 4.0), (5.0, 6.0)]
