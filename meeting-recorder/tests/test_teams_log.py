"""mrec.teams_log 단위 테스트."""
from __future__ import annotations

import json

import pytest

from mrec import teams_log
from mrec.teams_log import SpeakerInterval


def _write_jsonl(path, rows):
    lines = []
    for row in rows:
        lines.append(row if isinstance(row, str) else json.dumps(row, ensure_ascii=False))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_teams_log_path_env_and_default(monkeypatch, tmp_path):
    monkeypatch.delenv("MREC_TEAMS_LOG", raising=False)
    assert teams_log.teams_log_path(data_dir=tmp_path) == tmp_path / "teams_speakers.jsonl"

    custom = tmp_path / "custom_teams.jsonl"
    monkeypatch.setenv("MREC_TEAMS_LOG", str(custom))
    assert teams_log.teams_log_path() == custom


def test_load_teams_intervals_filtering_clamping_and_max_gap(tmp_path):
    log = tmp_path / "teams_speakers.jsonl"
    rec_start = 1000.0
    rec_dur = 30.0

    _write_jsonl(
        log,
        [
            # 윈도우 밖(너무 이전): 무시
            {"ts_ms": int((rec_start - 25.0) * 1000), "speakers": ["Old"]},
            # 깨진 JSON 줄: 무시
            "{not-valid-json",
            "",
            # 녹음 시작 2초 전부터 Alice 발언 -> [0.0, 4.0] 로 클램핑 (max_gap=6.0)
            {"ts_ms": int((rec_start - 2.0) * 1000), "speakers": [" Alice ", "Alice", ""]},
            # t=3.0 에서 Bob 으로 전환 -> Alice는 [0.0, 3.0], Bob은 t=5.0 빈 이벤트까지 [3.0, 5.0]
            {"ts_ms": int((rec_start + 3.0) * 1000), "speakers": ["Bob"]},
            {"ts_ms": int((rec_start + 5.0) * 1000), "speakers": []},
            # t=12.0 에서 Charlie 발언, 다음 이벤트 없음 -> max_gap=6.0 적용되어 [12.0, 18.0]
            {"ts_ms": int((rec_start + 12.0) * 1000), "speakers": ["Charlie"]},
            # t=28.0 에서 다중 화자 -> rec_dur=30.0 으로 클램핑 [28.0, 30.0]
            {"ts_ms": int((rec_start + 28.0) * 1000), "speakers": ["Alice", "Bob"]},
            # 윈도우 밖(너무 이후): 무시
            {"ts_ms": int((rec_start + 50.0) * 1000), "speakers": ["Future"]},
        ],
    )

    intervals = teams_log.load_teams_intervals(rec_start, rec_dur, log_path=log, max_gap_s=6.0)
    assert intervals == [
        SpeakerInterval(0.0, 3.0, ("Alice",)),
        SpeakerInterval(3.0, 5.0, ("Bob",)),
        SpeakerInterval(12.0, 18.0, ("Charlie",)),
        SpeakerInterval(28.0, 30.0, ("Alice", "Bob")),
    ]


def test_load_teams_intervals_missing_file(tmp_path):
    assert teams_log.load_teams_intervals(1000.0, 60.0, log_path=tmp_path / "missing.jsonl") == []


def test_match_segments_to_teams_solo_overlap_and_clean_spans():
    intervals = [
        SpeakerInterval(0.0, 5.0, ("Alice",)),
        SpeakerInterval(6.0, 8.0, ("Bob",)),
        SpeakerInterval(10.0, 14.0, ("Alice", "Bob")),   # 겹말(다중 화자)
        SpeakerInterval(15.0, 20.0, ("Charlie",)),
        SpeakerInterval(20.0, 21.0, ("Bob",)),           # 세그먼트 3 끝부분에 다른 화자 1초 끼어듦
        SpeakerInterval(25.0, 27.0, ("Alice",)),
        SpeakerInterval(27.0, 29.0, ("Bob",)),           # 세그먼트 4에서 동점(2s vs 2s)
    ]
    segments = [
        (0.0, 4.5),    # idx 0: Alice 단독 4.5s (>= 3.0s) -> 배정 + clean_solo_spans 포함
        (6.0, 8.0),    # idx 1: Bob 단독 2.0s (< 3.0s) -> 배정, clean_solo_spans 제외
        (10.0, 14.0),  # idx 2: 다중 화자만 존재 -> uncovered
        (15.0, 21.0),  # idx 3: Charlie 5s vs Bob 1s -> Charlie 배정, 타 화자 존재로 clean_solo_spans 제외
        (25.0, 29.0),  # idx 4: Alice 2s vs Bob 2s 동점 -> uncovered
        (35.0, 40.0),  # idx 5: 겹침 없음 -> uncovered
    ]

    res = teams_log.match_segments_to_teams(segments, intervals, min_overlap_ratio=0.30)
    assert res["assigned"] == {0: "Alice", 1: "Bob", 3: "Charlie"}
    assert res["uncovered"] == [2, 4, 5]
    assert res["coverage"] == pytest.approx(3 / 6)
    assert res["clean_solo_spans"] == {"Alice": [(0.0, 4.5)]}


def test_match_segments_min_overlap_ratio_and_empty():
    intervals = [SpeakerInterval(0.0, 1.0, ("Alice",))]
    # 5초 세그먼트에 1초 겹침(20% < 30%) -> uncovered
    res = teams_log.match_segments_to_teams([(0.0, 5.0)], intervals, min_overlap_ratio=0.30)
    assert res["assigned"] == {}
    assert res["uncovered"] == [0]
    assert res["coverage"] == 0.0
    assert res["clean_solo_spans"] == {}

    empty = teams_log.match_segments_to_teams([], intervals)
    assert empty == {"assigned": {}, "uncovered": [], "coverage": 0.0, "clean_solo_spans": {}}


def test_map_clusters_from_teams_propagates_pure_clusters():
    from mrec.diarize import Turn

    segments = [
        (0.0, 4.0),   # spk1 -> Alice
        (5.0, 9.0),   # spk1 -> (uncovered)
        (10.0, 14.0), # spk2 -> Bob
        (15.0, 17.0), # spk3 -> Alice 2s
        (18.0, 20.0), # spk3 -> Bob 2s (혼합 50%: 전파 제외)
    ]
    turns = [
        Turn(0.0, 9.0, 0),
        Turn(10.0, 14.0, 1),
        Turn(15.0, 20.0, 2),
    ]
    teams_assigned = {0: "Alice", 2: "Bob", 3: "Alice", 4: "Bob"}
    mapped = teams_log.map_clusters_from_teams(segments, turns, teams_assigned)
    assert mapped == {"spk1": "Alice", "spk2": "Bob"}


def test_load_teams_intervals_default_max_gap_handles_background_throttle(tmp_path):
    log = tmp_path / "teams_speakers.jsonl"
    rec_start = 2000.0
    _write_jsonl(log, [{"ts_ms": int((rec_start + 1.0) * 1000), "speakers": ["Alice"]}])
    intervals = teams_log.load_teams_intervals(rec_start, 30.0, log_path=log)
    assert intervals == [SpeakerInterval(1.0, 13.0, ("Alice",))]


def test_estimate_teams_lag_and_shift_intervals():
    # 실제 발화 [1.0, 5.0], [10.0, 14.0] 대비 Teams UI가 1.5초 늦게 표시된 경우
    segments = [(1.0, 5.0), (10.0, 14.0)]
    delayed = [
        SpeakerInterval(2.5, 6.5, ("Alice",)),
        SpeakerInterval(11.5, 15.5, ("Bob",)),
    ]
    lag = teams_log.estimate_teams_lag(segments, delayed)
    assert lag == pytest.approx(1.5, abs=0.25)

    shifted = teams_log.shift_intervals(delayed, lag, rec_duration_s=20.0)
    assert shifted == [
        SpeakerInterval(1.0, 5.0, ("Alice",)),
        SpeakerInterval(10.0, 14.0, ("Bob",)),
    ]

    # 이미 정렬된 구간이면 보정값 0.0 유지
    assert teams_log.estimate_teams_lag(segments, shifted) == 0.0


def test_analyze_clusters_with_teams_pure_vs_mixed():
    from mrec.diarize import Turn

    segments = [
        (0.0, 5.0),    # spk1: Alice 5s (가중치 1.5x -> 7.5)
        (5.2, 6.4),    # spk1: Bob 1.2s (짧은 테두리 잔상 -> 순도 7.5/8.7=86% >= 70%)
        (10.0, 16.0),  # spk2: Alice 6s
        (17.0, 23.0),  # spk2: Bob 6s (2위 50% >= 25% 및 6s >= 4s -> 혼합 클러스터)
        (25.0, 27.0),  # spk3: Alice 2s
        (27.5, 29.5),  # spk3: Bob 2s (2위 2s < 4s -> 순수 아님, 혼합도 아님)
    ]
    turns = [
        Turn(0.0, 6.5, 0),
        Turn(10.0, 23.0, 1),
        Turn(25.0, 29.5, 2),
    ]
    teams_assigned = {0: "Alice", 1: "Bob", 2: "Alice", 3: "Bob", 4: "Alice", 5: "Bob"}
    res = teams_log.analyze_clusters_with_teams(segments, turns, teams_assigned)
    assert res["cluster_names"] == {"spk1": "Alice"}
    assert res["mixed_clusters"] == {"spk2"}


