"""녹음 예약(단건: 시작 시각 ~ 종료 시각/길이) 파싱과 상태 표시."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

MIN_DURATION_MIN = 1
MAX_DURATION_MIN = 12 * 60  # 12시간

_CLOCK_RE = re.compile(r"^(\d{1,2})\s*:\s*(\d{2})$")
_CLOCK4_RE = re.compile(r"^(\d{2})(\d{2})$")
_REL_MIN_RE = re.compile(r"^\+?\s*(\d{1,4})\s*분?$")
_REL_PLUS_RE = re.compile(r"^\+\s*(\d{1,4})\s*분?$")
_REL_KO_MIN_RE = re.compile(r"^(\d{1,4})\s*분$")
_REL_HM_RE = re.compile(r"^(?:(\d{1,2})\s*시간)(?:\s*(\d{1,2})\s*분)?$")


@dataclass
class RecordingSchedule:
    start_at: datetime
    end_at: datetime
    started: bool = False


def default_schedule_inputs(now: datetime | None = None) -> tuple[str, str]:
    """기본 예약 입력값: 현재보다 최소 2분 뒤의 5분 단위 시각 ~ +60분."""
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    base = now + timedelta(minutes=2)
    rem = base.minute % 5
    start = base + timedelta(minutes=(5 - rem) % 5)
    end = start + timedelta(minutes=60)
    return start.strftime("%H:%M"), end.strftime("%H:%M")


def _parse_clock(text: str) -> tuple[int, int] | None:
    m = _CLOCK_RE.match(text) or _CLOCK4_RE.match(text)
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError(f"올바른 시각(00:00~23:59)을 입력해 주십시오: {text}")
    return hh, mm


def _parse_duration_minutes(text: str) -> int | None:
    m = _REL_HM_RE.match(text)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2) or 0)
    m = _REL_MIN_RE.match(text)
    if m:
        return int(m.group(1))
    return None


def parse_schedule(start_text: str, end_text: str, now: datetime | None = None) -> RecordingSchedule:
    """시작·종료 입력을 해석해 RecordingSchedule 을 반환합니다.

    - 시작: '14:00', '1400', '+5', '5분', '지금' (지나간 HH:MM 은 내일로 예약)
    - 종료: '15:00', '1500' 또는 길이('60', '60분', '1시간', '1시간 30분')
    """
    now = (now or datetime.now()).replace(microsecond=0)
    s = start_text.strip()
    e = end_text.strip()
    if not s:
        raise ValueError("시작 시각을 입력해 주십시오(예: 14:00 또는 +5분).")
    if not e:
        raise ValueError("종료 시각 또는 녹음 시간을 입력해 주십시오(예: 15:00 또는 60분).")

    # 1) 시작 시각
    low = s.lower()
    if low in ("지금", "now"):
        start_at = now
    elif (m := _REL_PLUS_RE.match(s) or _REL_KO_MIN_RE.match(s)) is not None:
        mins = int(m.group(1))
        if mins < 1 or mins > 24 * 60:
            raise ValueError("상대 시작 시간은 1분~1440분 사이로 입력해 주십시오.")
        start_at = now + timedelta(minutes=mins)
    else:
        hm = _parse_clock(s)
        if hm is None:
            raise ValueError("시작 시각 형식이 올바르지 않습니다(예: 14:00, +5분, 지금).")
        hh, mm = hm
        start_at = now.replace(hour=hh, minute=mm, second=0)
        if start_at <= now:
            start_at += timedelta(days=1)

    # 2) 종료 시각(시각 또는 길이)
    hm_end = _parse_clock(e)
    if hm_end is not None:
        eh, em = hm_end
        end_at = start_at.replace(hour=eh, minute=em, second=0)
        if end_at <= start_at:
            candidate = end_at + timedelta(days=1)
            if (candidate - start_at).total_seconds() <= MAX_DURATION_MIN * 60:
                end_at = candidate
            else:
                raise ValueError("종료 시각은 시작 시각보다 뒤여야 합니다(최대 12시간).")
    else:
        dur = _parse_duration_minutes(e)
        if dur is None:
            raise ValueError("종료 시각 형식이 올바르지 않습니다(예: 15:00, 60분, 1시간 30분).")
        end_at = start_at + timedelta(minutes=dur)

    total_s = (end_at - start_at).total_seconds()
    if total_s < MIN_DURATION_MIN * 60:
        raise ValueError("녹음 시간은 최소 1분 이상이어야 합니다.")
    if total_s > MAX_DURATION_MIN * 60:
        raise ValueError("예약 녹음은 최대 12시간까지 설정할 수 있습니다.")
    return RecordingSchedule(start_at=start_at, end_at=end_at)


def _fmt_dt(dt: datetime, now: datetime) -> str:
    prefix = "내일 " if dt.date() > now.date() else ""
    return f"{prefix}{dt.strftime('%H:%M')}"


def _fmt_remain(seconds: float) -> str:
    sec = max(0, int(seconds + 0.999))
    if sec < 60:
        return f"{sec}초 남음"
    mins = (sec + 59) // 60
    if mins < 60:
        return f"{mins}분 남음"
    h, m = divmod(mins, 60)
    return f"{h}시간 {m}분 남음" if m else f"{h}시간 남음"


def format_schedule_status(sched: RecordingSchedule, now: datetime | None = None) -> str:
    now = now or datetime.now()
    s_str = _fmt_dt(sched.start_at, now)
    e_str = _fmt_dt(sched.end_at, now)
    if not sched.started:
        rem = _fmt_remain((sched.start_at - now).total_seconds())
        return f"예약 대기: {s_str} 시작 · {e_str} 자동 중지 ({rem}, 절전 방지 켜짐)"
    rem = _fmt_remain((sched.end_at - now).total_seconds())
    return f"예약 녹음 중: {e_str} 자동 중지 예정 ({rem})"
