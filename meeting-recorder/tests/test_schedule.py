from datetime import datetime

import pytest

from mrec.schedule import default_schedule_inputs, format_schedule_status, parse_schedule


def test_default_schedule_inputs_rounds_to_next_5_min():
    s, e = default_schedule_inputs(datetime(2026, 12, 3, 13, 52, 10))
    assert (s, e) == ("13:55", "14:55")
    s2, e2 = default_schedule_inputs(datetime(2026, 12, 3, 13, 54, 0))
    assert (s2, e2) == ("14:00", "15:00")


def test_parse_schedule_clock_and_tomorrow_rollover():
    now = datetime(2026, 12, 3, 13, 30, 0)
    sc = parse_schedule("14:00", "15:30", now)
    assert sc.start_at == datetime(2026, 12, 3, 14, 0, 0)
    assert sc.end_at == datetime(2026, 12, 3, 15, 30, 0)

    # 이미 지난 시각은 내일로 자동 예약
    sc2 = parse_schedule("09:00", "10:00", now)
    assert sc2.start_at == datetime(2026, 12, 4, 9, 0, 0)
    assert sc2.end_at == datetime(2026, 12, 4, 10, 0, 0)
    assert "내일 09:00" in format_schedule_status(sc2, now)


def test_parse_schedule_duration_and_relative_start():
    now = datetime(2026, 12, 3, 13, 30, 0)
    sc1 = parse_schedule("1400", "60분", now)
    assert sc1.start_at == datetime(2026, 12, 3, 14, 0, 0)
    assert sc1.end_at == datetime(2026, 12, 3, 15, 0, 0)

    sc2 = parse_schedule("+5분", "1시간 30분", now)
    assert sc2.start_at == datetime(2026, 12, 3, 13, 35, 0)
    assert sc2.end_at == datetime(2026, 12, 3, 15, 5, 0)

    sc3 = parse_schedule("지금", "45", now)
    assert sc3.start_at == now
    assert sc3.end_at == datetime(2026, 12, 3, 14, 15, 0)


def test_parse_schedule_overnight_and_validation():
    now = datetime(2026, 12, 3, 23, 0, 0)
    sc = parse_schedule("23:30", "00:30", now)
    assert sc.start_at == datetime(2026, 12, 3, 23, 30, 0)
    assert sc.end_at == datetime(2026, 12, 4, 0, 30, 0)

    for bad_s, bad_e in [("", "15:00"), ("14:00", ""), ("25:00", "26:00"),
                         ("14:00", "14:00"), ("14:00", "13:00"), ("14:00", "13시간")]:
        with pytest.raises(ValueError):
            parse_schedule(bad_s, bad_e, now)


def test_format_schedule_status_waiting_and_recording():
    now = datetime(2026, 12, 3, 13, 50, 0)
    sc = parse_schedule("14:00", "15:00", now)
    st_wait = format_schedule_status(sc, now)
    assert "예약 대기" in st_wait and "14:00 시작" in st_wait and "15:00 자동 중지" in st_wait and "10분 남음" in st_wait

    sc.started = True
    st_rec = format_schedule_status(sc, datetime(2026, 12, 3, 14, 30, 0))
    assert "예약 녹음 중" in st_rec and "15:00 자동 중지" in st_rec and "30분 남음" in st_rec
