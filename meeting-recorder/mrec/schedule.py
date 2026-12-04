"""녹음 예약(1회 및 매주 요일 반복 일정) 파싱·계산·저장·상태 표시."""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta

MIN_DURATION_MIN = 1
MAX_DURATION_MIN = 12 * 60  # 12시간
MIN_CATCHUP_REMAIN_S = 5    # 이미 시작된 일정이라도 남은 시간이 5초 미만이면 건너뜀

WEEKDAY_LABELS = ("월", "화", "수", "목", "금", "토", "일")

_CLOCK_RE = re.compile(r"^(\d{1,2})\s*:\s*(\d{2})$")
_CLOCK4_RE = re.compile(r"^(\d{2})(\d{2})$")
_REL_MIN_RE = re.compile(r"^\+?\s*(\d{1,4})\s*분?$")
_REL_PLUS_RE = re.compile(r"^\+\s*(\d{1,4})\s*분?$")
_REL_KO_MIN_RE = re.compile(r"^(\d{1,4})\s*분$")
_REL_HM_RE = re.compile(r"^(?:(\d{1,2})\s*시간)(?:\s*(\d{1,2})\s*분)?$")


@dataclass
class RecordingSchedule:
    """단건(1회) 시작·종료 시각."""
    start_at: datetime
    end_at: datetime
    started: bool = False


@dataclass
class ScheduleRule:
    """녹음 예약 규칙(매주 요일 반복 또는 1회).

    weekdays 가 비어 있으면 1회 예약(once_date 기준), 값이 있으면 매주 해당 요일(0=월..6=일) 반복.
    """
    id: str
    start_hm: str                    # "HH:MM"
    end_hm: str                      # "HH:MM"
    weekdays: tuple[int, ...] = ()   # 정렬·중복 제거된 0..6
    enabled: bool = True
    label: str = ""
    once_date: str | None = None     # "YYYY-MM-DD" (1회 예약 전용)

    @property
    def is_recurring(self) -> bool:
        return bool(self.weekdays)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "start_hm": self.start_hm,
            "end_hm": self.end_hm,
            "weekdays": list(self.weekdays),
            "enabled": bool(self.enabled),
            "label": self.label,
            "once_date": self.once_date,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> ScheduleRule | None:
        if not isinstance(raw, dict):
            return None
        try:
            start_hm = str(raw.get("start_hm", "")).strip()
            end_hm = str(raw.get("end_hm", "")).strip()
            s_hm = _parse_clock(start_hm)
            e_hm = _parse_clock(end_hm)
            if s_hm is None or e_hm is None:
                return None
            start_norm = f"{s_hm[0]:02d}:{s_hm[1]:02d}"
            end_norm = f"{e_hm[0]:02d}:{e_hm[1]:02d}"
            wds_raw = raw.get("weekdays") or []
            wds = tuple(sorted({int(d) for d in wds_raw if isinstance(d, int) and 0 <= d <= 6}))
            once_date = raw.get("once_date")
            if not wds:
                if not isinstance(once_date, str):
                    return None
                date.fromisoformat(once_date)  # 형식 확인
            else:
                once_date = None
            dur = _duration_minutes_from_hm(s_hm, e_hm)
            if dur < MIN_DURATION_MIN or dur > MAX_DURATION_MIN:
                return None
            rid = str(raw.get("id") or uuid.uuid4().hex[:8]).strip() or uuid.uuid4().hex[:8]
            label = str(raw.get("label") or "").strip()[:40]
            return cls(
                id=rid,
                start_hm=start_norm,
                end_hm=end_norm,
                weekdays=wds,
                enabled=bool(raw.get("enabled", True)),
                label=label,
                once_date=once_date,
            )
        except (ValueError, TypeError):
            return None


def load_rules(raw_list) -> list[ScheduleRule]:
    if not isinstance(raw_list, list):
        return []
    out: list[ScheduleRule] = []
    seen: set[str] = set()
    for item in raw_list:
        r = ScheduleRule.from_dict(item)
        if r is not None and r.id not in seen:
            seen.add(r.id)
            out.append(r)
    return out


def dump_rules(rules: list[ScheduleRule]) -> list[dict]:
    return [r.to_dict() for r in rules]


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


def _duration_minutes_from_hm(start_hm: tuple[int, int], end_hm: tuple[int, int]) -> int:
    s_min = start_hm[0] * 60 + start_hm[1]
    e_min = end_hm[0] * 60 + end_hm[1]
    if e_min <= s_min:
        e_min += 24 * 60
    return e_min - s_min


def parse_schedule(start_text: str, end_text: str, now: datetime | None = None) -> RecordingSchedule:
    """단건(1회) 시작·종료 입력을 해석해 RecordingSchedule 을 반환합니다.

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


def parse_rule(
    start_text: str,
    end_text: str,
    weekdays: list[int] | tuple[int, ...] = (),
    now: datetime | None = None,
    label: str = "",
) -> ScheduleRule:
    """시작·종료·요일 입력을 해석해 ScheduleRule 을 만듭니다.

    - weekdays 가 비어 있으면 1회 예약(시작에 '+5분', '지금' 가능)
    - weekdays 가 있으면 매주 반복 예약(시작은 'HH:MM' 또는 'HHMM', 종료는 시각 또는 '60분'/'1시간 30분')
    """
    wds = tuple(sorted({int(d) for d in weekdays if 0 <= int(d) <= 6}))
    clean_label = label.strip()[:40]
    if not wds:
        sched = parse_schedule(start_text, end_text, now=now)
        end_dt = sched.end_at + timedelta(minutes=1) if sched.end_at.second > 0 else sched.end_at
        return ScheduleRule(
            id=uuid.uuid4().hex[:8],
            start_hm=sched.start_at.strftime("%H:%M"),
            end_hm=end_dt.strftime("%H:%M"),
            weekdays=(),
            enabled=True,
            label=clean_label,
            once_date=sched.start_at.strftime("%Y-%m-%d"),
        )

    s = start_text.strip()
    e = end_text.strip()
    if not s:
        raise ValueError("반복 예약 시작 시각을 입력해 주십시오(예: 10:00).")
    if not e:
        raise ValueError("종료 시각 또는 녹음 시간을 입력해 주십시오(예: 11:00 또는 60분).")
    s_hm = _parse_clock(s)
    if s_hm is None:
        raise ValueError("매주 반복 예약의 시작 시각은 '10:00' 같은 시각으로 입력해 주십시오.")

    e_hm = _parse_clock(e)
    if e_hm is not None:
        dur = _duration_minutes_from_hm(s_hm, e_hm)
        if dur > MAX_DURATION_MIN:
            raise ValueError("종료 시각은 시작 시각보다 뒤여야 합니다(최대 12시간).")
        end_norm = f"{e_hm[0]:02d}:{e_hm[1]:02d}"
    else:
        dur = _parse_duration_minutes(e)
        if dur is None:
            raise ValueError("종료 시각 형식이 올바르지 않습니다(예: 11:00, 60분, 1시간 30분).")
        end_total = (s_hm[0] * 60 + s_hm[1] + dur) % (24 * 60)
        end_norm = f"{end_total // 60:02d}:{end_total % 60:02d}"

    if dur < MIN_DURATION_MIN:
        raise ValueError("녹음 시간은 최소 1분 이상이어야 합니다.")
    if dur > MAX_DURATION_MIN:
        raise ValueError("예약 녹음은 최대 12시간까지 설정할 수 있습니다.")

    return ScheduleRule(
        id=uuid.uuid4().hex[:8],
        start_hm=f"{s_hm[0]:02d}:{s_hm[1]:02d}",
        end_hm=end_norm,
        weekdays=wds,
        enabled=True,
        label=clean_label,
        once_date=None,
    )


def _window_for_date(rule: ScheduleRule, d: date) -> tuple[datetime, datetime, str]:
    sh, sm = (int(x) for x in rule.start_hm.split(":"))
    eh, em = (int(x) for x in rule.end_hm.split(":"))
    start_at = datetime(d.year, d.month, d.day, sh, sm, 0)
    end_at = datetime(d.year, d.month, d.day, eh, em, 0)
    if end_at <= start_at:
        end_at += timedelta(days=1)
    occ_key = f"{rule.id}:{start_at.strftime('%Y%m%d_%H%M')}"
    return start_at, end_at, occ_key


def next_window(
    rule: ScheduleRule,
    now: datetime,
    done_keys: set[str] | None = None,
) -> tuple[datetime, datetime, str] | None:
    """규칙의 현재 진행 중이거나 가장 가까운 다음 (start_at, end_at, occ_key)."""
    if not rule.enabled:
        return None
    done = done_keys or set()
    if not rule.weekdays:
        if not rule.once_date:
            return None
        try:
            d = date.fromisoformat(rule.once_date)
        except ValueError:
            return None
        start_at, end_at, occ_key = _window_for_date(rule, d)
        if occ_key in done or now >= end_at:
            return None
        if start_at <= now and (end_at - now).total_seconds() < MIN_CATCHUP_REMAIN_S:
            return None
        return start_at, end_at, occ_key

    base = now.date()
    for offset in range(-1, 8):  # -1 포함: 자정 넘긴 일정(예: 23:30~00:30) 처리
        cand = base + timedelta(days=offset)
        if cand.weekday() not in rule.weekdays:
            continue
        start_at, end_at, occ_key = _window_for_date(rule, cand)
        if occ_key in done or now >= end_at:
            continue
        if start_at <= now and (end_at - now).total_seconds() < MIN_CATCHUP_REMAIN_S:
            continue
        return start_at, end_at, occ_key
    return None


def next_upcoming(
    rules: list[ScheduleRule],
    now: datetime,
    done_keys: set[str] | None = None,
) -> tuple[ScheduleRule, datetime, datetime, str] | None:
    """활성화된 규칙 중 가장 빠른(또는 지금 시작해야 할) 일정 1건을 돌려줍니다."""
    best: tuple[ScheduleRule, datetime, datetime, str] | None = None
    for r in rules:
        win = next_window(r, now, done_keys=done_keys)
        if win is None:
            continue
        if best is None or win[0] < best[1]:
            best = (r, win[0], win[1], win[2])
    return best


def is_rule_expired_once(rule: ScheduleRule, now: datetime, done_keys: set[str] | None = None) -> bool:
    """1회 예약이 끝났거나 종료 시각이 지났으면 True."""
    if rule.is_recurring:
        return False
    if not rule.once_date:
        return True
    try:
        d = date.fromisoformat(rule.once_date)
    except ValueError:
        return True
    _, end_at, occ_key = _window_for_date(rule, d)
    return now >= end_at or (done_keys is not None and occ_key in done_keys)


def format_weekdays(weekdays: tuple[int, ...]) -> str:
    if not weekdays:
        return "1회"
    w = tuple(sorted(set(weekdays)))
    if w == (0, 1, 2, 3, 4, 5, 6):
        return "매일"
    if w == (0, 1, 2, 3, 4):
        return "평일(월~금)"
    if w == (5, 6):
        return "주말(토·일)"
    return "·".join(WEEKDAY_LABELS[d] for d in w)


def format_rule_line(rule: ScheduleRule) -> str:
    state = "켜짐" if rule.enabled else "꺼짐"
    if rule.is_recurring:
        when = format_weekdays(rule.weekdays)
    else:
        d_txt = ""
        if rule.once_date:
            try:
                d = date.fromisoformat(rule.once_date)
                d_txt = f"{d.month}/{d.day}({WEEKDAY_LABELS[d.weekday()]})"
            except ValueError:
                d_txt = rule.once_date
        when = f"1회 {d_txt}".strip()
    memo = f" · {rule.label}" if rule.label else ""
    return f"[{state}] {when}  {rule.start_hm}~{rule.end_hm}{memo}"


def _fmt_dt(dt: datetime, now: datetime) -> str:
    delta_days = (dt.date() - now.date()).days
    wd = WEEKDAY_LABELS[dt.weekday()]
    if delta_days == 0:
        return dt.strftime("%H:%M")
    if delta_days == 1:
        return f"내일({wd}) {dt.strftime('%H:%M')}"
    return f"{dt.month}/{dt.day}({wd}) {dt.strftime('%H:%M')}"


def _fmt_remain(seconds: float) -> str:
    sec = max(0, int(seconds + 0.999))
    if sec < 60:
        return f"{sec}초 남음"
    mins = (sec + 59) // 60
    if mins < 60:
        return f"{mins}분 남음"
    h, m = divmod(mins, 60)
    if h < 24:
        return f"{h}시간 {m}분 남음" if m else f"{h}시간 남음"
    days, rem_h = divmod(h, 24)
    return f"{days}일 {rem_h}시간 남음" if rem_h else f"{days}일 남음"


def format_schedule_status(sched: RecordingSchedule, now: datetime | None = None) -> str:
    now = now or datetime.now()
    s_str = _fmt_dt(sched.start_at, now)
    e_str = _fmt_dt(sched.end_at, now)
    if not sched.started:
        rem = _fmt_remain((sched.start_at - now).total_seconds())
        return f"예약 대기: {s_str} 시작 · {e_str} 자동 중지 ({rem}, 절전 방지 켜짐)"
    rem = _fmt_remain((sched.end_at - now).total_seconds())
    return f"예약 녹음 중: {e_str} 자동 중지 예정 ({rem})"


def format_next_status(
    rules: list[ScheduleRule],
    now: datetime,
    active_end_at: datetime | None = None,
    active_label: str = "",
    done_keys: set[str] | None = None,
    default_hint: str = "",
) -> str:
    if active_end_at is not None:
        e_str = _fmt_dt(active_end_at, now)
        rem = _fmt_remain((active_end_at - now).total_seconds())
        tag = f" ({active_label})" if active_label else ""
        return f"예약 녹음 중{tag}: {e_str} 자동 중지 예정 ({rem})"
    nxt = next_upcoming(rules, now, done_keys=done_keys)
    if nxt is None:
        return default_hint
    rule, start_at, end_at, _ = nxt
    s_str = _fmt_dt(start_at, now)
    e_str = end_at.strftime("%H:%M")
    rem = _fmt_remain((start_at - now).total_seconds())
    tag = f" · {rule.label}" if rule.label else ""
    return f"다음 예약: {s_str}~{e_str}{tag} ({rem}, 절전 방지 켜짐)"
