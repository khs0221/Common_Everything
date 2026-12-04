from datetime import datetime

import pytest

from mrec.schedule import (
    ScheduleRule,
    default_schedule_inputs,
    dump_rules,
    format_next_status,
    format_rule_line,
    format_schedule_status,
    format_weekdays,
    is_rule_expired_once,
    load_rules,
    next_upcoming,
    next_window,
    parse_rule,
    parse_schedule,
)


def test_default_schedule_inputs_rounds_to_next_5_min():
    s, e = default_schedule_inputs(datetime(2026, 12, 3, 13, 52, 10))
    assert (s, e) == ("13:55", "14:55")
    s2, e2 = default_schedule_inputs(datetime(2026, 12, 3, 13, 54, 0))
    assert (s2, e2) == ("14:00", "15:00")


def test_parse_schedule_clock_and_tomorrow_rollover():
    now = datetime(2026, 12, 3, 13, 30, 0)  # 목요일
    sc = parse_schedule("14:00", "15:30", now)
    assert sc.start_at == datetime(2026, 12, 3, 14, 0, 0)
    assert sc.end_at == datetime(2026, 12, 3, 15, 30, 0)

    # 이미 지난 시각은 내일로 자동 예약
    sc2 = parse_schedule("09:00", "10:00", now)
    assert sc2.start_at == datetime(2026, 12, 4, 9, 0, 0)
    assert sc2.end_at == datetime(2026, 12, 4, 10, 0, 0)
    assert "내일(금) 09:00" in format_schedule_status(sc2, now)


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


def test_parse_rule_recurring_and_once():
    now = datetime(2026, 12, 3, 13, 30, 0)  # 목요일(3)
    rec = parse_rule("10:00", "60분", weekdays=[0, 2, 4], now=now, label="주간 회의")
    assert rec.is_recurring
    assert rec.start_hm == "10:00" and rec.end_hm == "11:00"
    assert rec.weekdays == (0, 2, 4)
    assert rec.once_date is None
    assert "월·수·금" in format_rule_line(rec) and "주간 회의" in format_rule_line(rec)

    once = parse_rule("14:00", "15:00", weekdays=[], now=now)
    assert not once.is_recurring
    assert once.once_date == "2026-12-03"
    assert "1회" in format_rule_line(once)

    # 반복 예약에는 상대 시각 불가
    with pytest.raises(ValueError):
        parse_rule("+5분", "60분", weekdays=[0, 1], now=now)


def test_next_window_weekday_rollover_overnight_and_done_keys():
    # 2026-12-04 는 금요일(4), 2026-12-07 은 월요일(0)
    rule = ScheduleRule(id="r1", start_hm="10:00", end_hm="11:00", weekdays=(0, 1, 2, 3, 4), label="평일 미팅")
    # 금요일 오전 9:30 → 오늘 10:00
    w1 = next_window(rule, datetime(2026, 12, 4, 9, 30, 0))
    assert w1 is not None and w1[0] == datetime(2026, 12, 4, 10, 0, 0) and w1[1] == datetime(2026, 12, 4, 11, 0, 0)

    # 금요일 오전 10:20(진행 중) → 오늘 창 반환, 단 done_keys 에 있으면 월요일로 넘어감
    w_mid = next_window(rule, datetime(2026, 12, 4, 10, 20, 0))
    assert w_mid is not None and w_mid[2] == w1[2]
    w_skip = next_window(rule, datetime(2026, 12, 4, 10, 20, 0), done_keys={w1[2]})
    assert w_skip is not None and w_skip[0] == datetime(2026, 12, 7, 10, 0, 0)

    # 금요일 오후 12:00 → 다음 평일(월요일 10:00)
    w_mon = next_window(rule, datetime(2026, 12, 4, 12, 0, 0))
    assert w_mon is not None and w_mon[0] == datetime(2026, 12, 7, 10, 0, 0)

    # 자정을 넘기는 반복 일정(목요일 23:30 ~ 금요일 00:30)을 금요일 00:10 에 확인
    night = ScheduleRule(id="r2", start_hm="23:30", end_hm="00:30", weekdays=(3,))
    wn = next_window(night, datetime(2026, 12, 4, 0, 10, 0))
    assert wn is not None
    assert wn[0] == datetime(2026, 12, 3, 23, 30, 0)
    assert wn[1] == datetime(2026, 12, 4, 0, 30, 0)


def test_rules_serialization_and_next_upcoming():
    r1 = ScheduleRule(id="a", start_hm="10:00", end_hm="11:00", weekdays=(0, 1, 2, 3, 4), label="오전")
    r2 = ScheduleRule(id="b", start_hm="14:00", end_hm="15:00", weekdays=(), once_date="2026-12-03", label="단건")
    dumped = dump_rules([r1, r2])
    loaded = load_rules(dumped + [{"bad": 1}, "not-a-dict"])
    assert len(loaded) == 2
    assert loaded[0] == r1 and loaded[1] == r2

    now = datetime(2026, 12, 3, 12, 0, 0)  # 목요일 12시 → 오늘 14시 단건이 내일 10시보다 빠름
    nxt = next_upcoming(loaded, now)
    assert nxt is not None and nxt[0].id == "b"
    st = format_next_status(loaded, now, default_hint="없음")
    assert "14:00~15:00" in st and "단건" in st

    # 단건 종료 후 만료 판정
    assert is_rule_expired_once(r2, datetime(2026, 12, 3, 15, 0, 1))
    assert not is_rule_expired_once(r1, datetime(2026, 12, 3, 15, 0, 1))
    assert format_weekdays((0, 1, 2, 3, 4)) == "평일(월~금)"
    assert format_weekdays((0, 1, 2, 3, 4, 5, 6)) == "매일"
    assert format_weekdays((5, 6)) == "주말(토·일)"
    assert format_weekdays(()) == "1회"
