"""웹 Teams 발화자 로그(JSONL) 읽기 및 타임라인 구간 매칭.

브라우저 확장이 기록한 active speaker 이벤트(`{"ts_ms": ..., "speakers": [...]}`)를
녹음 상대 시각 구간으로 복원하고, 발화 세그먼트에 화자 이름을 부여합니다.
"""
from __future__ import annotations

import json
import logging
import os
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .voiceprint import MIN_ENROLL_SEC, default_data_dir

_WINDOW_PAD_S = 10.0
log = logging.getLogger("mrec")


@dataclass(frozen=True)
class SpeakerInterval:
    start: float
    end: float
    speakers: tuple[str, ...]


def teams_log_path(data_dir: Path | None = None) -> Path:
    """Teams 화자 로그 JSONL 파일 경로."""
    env = os.environ.get("MREC_TEAMS_LOG")
    if env:
        return Path(env)
    base = Path(data_dir) if data_dir is not None else default_data_dir()
    return base / "teams_speakers.jsonl"


def _normalize_speakers(raw: object) -> tuple[str, ...]:
    if not isinstance(raw, list):
        return ()
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        name = item.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(name)
    return tuple(out)


def load_teams_intervals(
    rec_start_epoch_s: float,
    rec_duration_s: float,
    log_path: Path | None = None,
    max_gap_s: float = 12.0,
) -> list[SpeakerInterval]:
    """JSONL 로그에서 녹음 구간에 해당하는 상대 시각 화자 구간 목록을 만듭니다."""
    if rec_duration_s <= 0 or max_gap_s <= 0:
        return []
    path = Path(log_path) if log_path is not None else teams_log_path()
    if not path.is_file():
        log.info("웹 Teams 화자 로그 없음(건너뜀): %s", path)
        return []

    win_start = float(rec_start_epoch_s) - _WINDOW_PAD_S
    win_end = float(rec_start_epoch_s) + float(rec_duration_s) + _WINDOW_PAD_S

    events: list[tuple[float, tuple[str, ...]]] = []
    lines: list[str] | None = None
    for attempt in range(3):
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                lines = fh.readlines()
            break
        except PermissionError as e:
            if attempt < 2:
                time.sleep(0.1)
                continue
            log.warning("Teams 로그 파일 읽기 권한 오류(%s): %s", path, e)
            return []
        except OSError as e:
            log.warning("Teams 로그 파일 읽기 실패(%s): %s", path, e)
            return []

    if not lines:
        log.info("웹 Teams 화자 로그가 비어 있음: %s", path)
        return []

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict) or "ts_ms" not in obj:
            continue
        try:
            ts_s = float(obj["ts_ms"]) / 1000.0
        except (TypeError, ValueError):
            continue
        if ts_s < win_start or ts_s > win_end:
            continue
        speakers = _normalize_speakers(obj.get("speakers", []))
        events.append((ts_s, speakers))

    if not events:
        log.info("웹 Teams 화자 로그에 이 회의 시간대 이벤트가 없음(%s, 전체 %d줄)", path.name, len(lines))
        return []

    events.sort(key=lambda x: x[0])
    intervals: list[SpeakerInterval] = []
    rec_start = float(rec_start_epoch_s)
    rec_dur = float(rec_duration_s)

    for i, (ts_s, speakers) in enumerate(events):
        next_ts_s = events[i + 1][0] if i + 1 < len(events) else ts_s + max_gap_s
        end_epoch_s = min(next_ts_s, ts_s + max_gap_s)
        if not speakers:
            continue
        rel_s = max(0.0, ts_s - rec_start)
        rel_e = min(rec_dur, end_epoch_s - rec_start)
        if rel_e > rel_s:
            intervals.append(SpeakerInterval(rel_s, rel_e, speakers))

    return intervals


def match_segments_to_teams(
    segments: list[tuple[float, float]],
    intervals: list[SpeakerInterval],
    min_overlap_ratio: float = 0.30,
) -> dict:
    """발화 세그먼트에 Teams 로그 화자를 매칭하고 성문 학습용 단독 발화 구간을 수집합니다."""
    assigned: dict[int, str] = {}
    uncovered: list[int] = []
    clean_solo_spans: dict[str, list[tuple[float, float]]] = {}

    for idx, (seg_s, seg_e) in enumerate(segments):
        seg_s = float(seg_s)
        seg_e = float(seg_e)
        seg_dur = seg_e - seg_s
        if seg_dur <= 0:
            uncovered.append(idx)
            continue

        solo_overlap: dict[str, float] = defaultdict(float)
        multi_overlap = 0.0
        all_seen: set[str] = set()

        for iv in intervals:
            if iv.end <= seg_s:
                continue
            if iv.start >= seg_e:
                continue
            if not iv.speakers:
                continue
            ov = min(seg_e, iv.end) - max(seg_s, iv.start)
            if ov <= 0:
                continue
            all_seen.update(iv.speakers)
            if len(iv.speakers) == 1:
                solo_overlap[iv.speakers[0]] += ov
            else:
                multi_overlap += ov

        if not solo_overlap:
            uncovered.append(idx)
            continue

        ranked = sorted(solo_overlap.items(), key=lambda x: (-x[1], x[0]))
        best_spk, best_ov = ranked[0]
        second_ov = ranked[1][1] if len(ranked) > 1 else 0.0

        # 단독 겹침 비율이 기준 이상이고, 다른 단독 화자 및 다중 화자 겹침보다 엄격히 우세할 때만 배정
        if (
            best_ov >= min_overlap_ratio * seg_dur
            and best_ov > second_ov
            and best_ov > multi_overlap
        ):
            assigned[idx] = best_spk
            if seg_dur >= MIN_ENROLL_SEC and multi_overlap == 0.0 and all_seen == {best_spk}:
                clean_solo_spans.setdefault(best_spk, []).append((seg_s, seg_e))
        else:
            uncovered.append(idx)

    coverage = (len(assigned) / len(segments)) if segments else 0.0
    return {
        "assigned": assigned,
        "uncovered": uncovered,
        "coverage": coverage,
        "clean_solo_spans": clean_solo_spans,
    }


def map_clusters_from_teams(
    segments: list,
    turns,
    teams_assigned: dict[int, str],
    min_purity: float = 0.70,
) -> dict[str, str]:
    """같은 회의에서 Teams 로그로 확인된 실명을 겹치는 오디오 화자 클러스터(spkN)로 전파합니다."""
    if not segments or not turns or not teams_assigned:
        return {}
    from .merge import _turn_for_segment

    votes: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for idx, t_name in teams_assigned.items():
        if not isinstance(t_name, str) or not t_name.strip():
            continue
        if idx < 0 or idx >= len(segments):
            continue
        seg = segments[idx]
        seg_s = float(seg.start) if hasattr(seg, "start") else float(seg[0])
        seg_e = float(seg.end) if hasattr(seg, "end") else float(seg[1])
        dur = max(0.0, seg_e - seg_s)
        if dur <= 0:
            continue
        spk_id = _turn_for_segment(seg_s, seg_e, turns)
        if spk_id is None:
            continue
        votes[f"spk{spk_id + 1}"][t_name.strip()] += dur

    mapped: dict[str, str] = {}
    for spk_key, name_durs in votes.items():
        total = sum(name_durs.values())
        if total <= 0:
            continue
        ranked = sorted(name_durs.items(), key=lambda x: (-x[1], x[0]))
        best_name, best_dur = ranked[0]
        second_dur = ranked[1][1] if len(ranked) > 1 else 0.0
        if best_dur / total >= min_purity and best_dur > second_dur:
            mapped[spk_key] = best_name
    return mapped
