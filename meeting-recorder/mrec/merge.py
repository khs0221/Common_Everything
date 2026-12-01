"""글 옮기기 결과를 발언 목록으로 합칩니다.

- 마이크 트랙의 말은 모두 '나'(me).
- 스피커 트랙(또는 단일 음성 파일)의 말은 모두 '상대방'(other).
- 두 트랙의 발언을 시작 시각 순으로 합칩니다.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .transcribe import Segment

ME = "me"
OTHER = "other"
UNKNOWN = "spk?"
JOIN_GAP_S = 1.0       # 같은 트랙의 말이 이만큼 이내로 이어지면 한 발언으로 묶음
MAX_UTTERANCE_S = 60.0       # 한 줄(한 발언)의 최대 길이
MAX_UTTERANCE_CHARS = 600
LOW_CONF_PROB = 0.3    # 이보다 확률이 낮은 단어에 (?) 표시(측정 근거: R4 changes.md)


@dataclass
class Utterance:
    start: float
    end: float
    speaker: str   # 'me', 'other' (구 기록 호환: 'spk1', 'spk2', ..., 'spk?')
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
    """등장하는 상대방 키(나 제외), 정렬 순."""
    keys = {u.speaker for u in utts if u.speaker != ME}

    def k(s: str):
        if s == OTHER:
            return (0, 0)
        tail = s[3:] if s.startswith("spk") else ""
        return (1, int(tail)) if tail.isdigit() else (2, 0)

    return sorted(keys, key=k)
