"""글 옮기기 결과를 발언 목록으로 합칩니다.

- 마이크 트랙의 말은 모두 '나'(me).
- 스피커 트랙(또는 단일 음성 파일)의 말은 하이브리드 화자 배정(웹 Teams 로그 → 오디오 화자 분리 → 기본 'other').
- 두 트랙의 발언을 시작 시각 순으로 합칩니다.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass

from .transcribe import Segment

ME = "me"
OTHER = "other"
UNKNOWN = "spk?"
TEAMS_PREFIX = "t:"
JOIN_GAP_S = 1.0       # 같은 트랙의 말이 이만큼 이내로 이어지면 한 발언으로 묶음
MAX_UTTERANCE_S = 60.0       # 한 줄(한 발언)의 최대 길이
MAX_UTTERANCE_CHARS = 600
LOW_CONF_PROB = 0.3    # 이보다 확률이 낮은 단어에 (?) 표시(측정 근거: R4 changes.md)
NEAREST_TURN_MAX_GAP_S = 1.5  # 겹치는 턴이 없을 때 가장 가까운 턴을 허용하는 최대 거리(초)


@dataclass
class Utterance:
    start: float
    end: float
    speaker: str   # 'me', 'other', 'spk1', 'spk2', ..., 't:<이름>', 'spk?'
    text: str
    lang: str = ""
    marked: str = ""  # 확신 낮은 단어에 (?) 를 붙인 글(대화록.txt·Copilot용.txt 에만 씀, R4)

    def to_dict(self) -> dict:
        return asdict(self)


def mark_low_conf(words, threshold: float = LOW_CONF_PROB) -> str:
    """단어 목록을 이어 붙이되, 확률이 threshold 보다 낮은 단어 뒤에 (?) 를 붙입니다."""
    parts = []
    for w in words:
        t = w.text
        if getattr(w, "prob", 1.0) < threshold and t.strip():
            t = t.rstrip() + "(?)"
        parts.append(t)
    return "".join(parts).strip()


def _seg_marked(seg) -> str:
    ws = [w for w in getattr(seg, "words", []) if w.text.strip()]
    return mark_low_conf(ws) if ws else ""


def mic_utterances(segments: list[Segment]) -> list[Utterance]:
    return join_utterances([Utterance(s.start, s.end, ME, s.text, s.lang, _seg_marked(s)) for s in segments])


def loop_utterances(segments: list[Segment]) -> list[Utterance]:
    return join_utterances([Utterance(s.start, s.end, OTHER, s.text, s.lang, _seg_marked(s)) for s in segments])


def _turn_for_segment(seg_start: float, seg_end: float, turns) -> int | None:
    """세그먼트와 가장 많이 겹치는 턴의 화자 ID(없으면 1.5초 이내 최근접 턴)를 반환합니다."""
    if not turns:
        return None
    overlaps: dict[int, float] = defaultdict(float)
    best_gap = float("inf")
    nearest_spk: int | None = None

    for t in turns:
        ov = min(seg_end, t.end) - max(seg_start, t.start)
        if ov > 0:
            overlaps[int(t.speaker)] += ov
        else:
            gap = max(t.start - seg_end, seg_start - t.end)
            if gap < best_gap:
                best_gap = gap
                nearest_spk = int(t.speaker)

    if overlaps:
        ranked = sorted(overlaps.items(), key=lambda x: (-x[1], x[0]))
        return ranked[0][0]
    if nearest_spk is not None and best_gap <= NEAREST_TURN_MAX_GAP_S:
        return nearest_spk
    return None


def assign_speakers_hybrid(
    segments: list[Segment],
    turns=None,
    teams_assigned: dict[int, str] | None = None,
    voiceprint_names: dict[str, str] | None = None,
    prefer_diarize: bool = False,
    mixed_clusters: set[str] | None = None,
) -> list[Utterance]:
    """스피커 트랙 세그먼트에 하이브리드 우선순위로 화자를 배정합니다.

    - prefer_diarize=True (실전 기본): 오디오 화자 분리(turns)의 정확한 발화 경계를 우선해
      'spk{id+1}' 를 부여하고(음성 지문·Teams 클러스터 이름으로 표시), 2명 이상이 섞인
      mixed_clusters 나 턴이 없는 구간에서만 teams_assigned('t:<이름>')를 사용합니다.
    - prefer_diarize=False (호환/화자분리 미사용): teams_assigned[i] -> turns -> OTHER 순.
    """
    teams_map = teams_assigned or {}
    vp_map = voiceprint_names or {}
    mixed = mixed_clusters or set()
    teams_names = {v.strip() for v in teams_map.values() if isinstance(v, str) and v.strip()}

    raw_utts: list[Utterance] = []
    for i, s in enumerate(segments):
        t_name = teams_map.get(i)
        has_t = isinstance(t_name, str) and bool(t_name.strip())
        if prefer_diarize and turns:
            spk_id = _turn_for_segment(s.start, s.end, turns)
            if spk_id is not None:
                spk_key = f"spk{spk_id + 1}"
                if spk_key in mixed and has_t:
                    speaker = f"{TEAMS_PREFIX}{t_name.strip()}"
                else:
                    speaker = spk_key
            elif has_t:
                speaker = f"{TEAMS_PREFIX}{t_name.strip()}"
            else:
                speaker = OTHER
        elif has_t:
            speaker = f"{TEAMS_PREFIX}{t_name.strip()}"
        elif turns:
            spk_id = _turn_for_segment(s.start, s.end, turns)
            if spk_id is not None:
                spk_key = f"spk{spk_id + 1}"
                vp_name = vp_map.get(spk_key)
                if isinstance(vp_name, str) and vp_name.strip() in teams_names:
                    speaker = f"{TEAMS_PREFIX}{vp_name.strip()}"
                else:
                    speaker = spk_key
            else:
                speaker = OTHER
        else:
            speaker = OTHER
        raw_utts.append(Utterance(s.start, s.end, speaker, s.text, s.lang, _seg_marked(s)))

    return join_utterances(raw_utts)


def join_utterances(utts: list[Utterance], gap: float = JOIN_GAP_S) -> list[Utterance]:
    """시간순으로 놓고, 같은 화자의 말이 gap 초 안에 이어지면 한 발언으로 묶습니다.

    한 발언이 MAX_UTTERANCE_S 초 또는 MAX_UTTERANCE_CHARS 자를 넘으면 새 줄(새 시각)로 시작합니다
    (긴 독백이 한 줄·한 시각으로 뭉치지 않게, 감사 F11).
    """
    out: list[Utterance] = []
    for u in sorted(utts, key=lambda u: (u.start, u.end)):
        if (out and out[-1].speaker == u.speaker and u.start - out[-1].end <= gap
                and (not u.lang or not out[-1].lang or u.lang == out[-1].lang)  # 언어가 바뀌면 새 줄(R3)
                and u.end - out[-1].start <= MAX_UTTERANCE_S
                and len(out[-1].text) + 1 + len(u.text) <= MAX_UTTERANCE_CHARS):
            prev = out[-1]
            old_text = prev.text
            prev.end = max(prev.end, u.end)
            prev.text = f"{old_text} {u.text}".strip()
            prev.marked = f"{prev.marked or old_text} {u.marked or u.text}".strip() if (prev.marked or u.marked) else ""
            prev.lang = prev.lang or u.lang
        else:
            out.append(Utterance(u.start, u.end, u.speaker, u.text, u.lang, u.marked))
    return out


def merge_tracks(mic: list[Utterance], loop: list[Utterance]) -> list[Utterance]:
    """두 트랙을 시작 시각 순으로 합칩니다(같은 시각이면 마이크가 먼저)."""
    tagged = [(u.start, 0, i, u) for i, u in enumerate(mic)] + [(u.start, 1, i, u) for i, u in enumerate(loop)]
    return [t[3] for t in sorted(tagged, key=lambda t: (t[0], t[1], t[2]))]


def speakers_in(utts: list[Utterance]) -> list[str]:
    """등장하는 상대방 키(나 제외), 정렬 순(other → spkN → 이름/팀즈 등장순 → spk?)."""
    first_pos: dict[str, int] = {}
    for idx, u in enumerate(utts):
        if u.speaker != ME and u.speaker not in first_pos:
            first_pos[u.speaker] = idx

    def k(s: str):
        if s == OTHER:
            return (0, 0)
        tail = s[3:] if s.startswith("spk") else ""
        if tail.isdigit():
            return (1, int(tail))
        if s == UNKNOWN:
            return (3, 0)
        return (2, first_pos[s])

    return sorted(first_pos.keys(), key=k)
