from mrec.diarize import Turn
from mrec.merge import (ME, OTHER, UNKNOWN, Utterance, assign_speakers_hybrid, join_utterances,
                        loop_utterances, mark_low_conf, merge_tracks, mic_utterances, speakers_in)
from mrec.transcribe import Segment, Word


def test_mic_and_loop_utterances_and_merge_order():
    mic = mic_utterances([Segment(0.0, 1.0, "A1", "en"), Segment(1.5, 2.0, "A2", "en"), Segment(10.0, 11.0, "A3", "en")])
    assert [(u.speaker, u.text) for u in mic] == [(ME, "A1 A2"), (ME, "A3")]
    loop = loop_utterances([Segment(2.5, 4.0, "B1", "en"), Segment(10.0, 12.0, "C1", "en")])
    assert [(u.speaker, u.text) for u in loop] == [(OTHER, "B1"), (OTHER, "C1")]
    merged = merge_tracks(mic, loop)
    assert [(u.speaker, u.text) for u in merged] == [(ME, "A1 A2"), (OTHER, "B1"), (ME, "A3"), (OTHER, "C1")]


def test_join_does_not_merge_across_other_speaker():
    utts = [Utterance(0, 1, ME, "a"), Utterance(1.2, 1.5, OTHER, "b"), Utterance(1.6, 2, ME, "c")]
    assert [u.text for u in join_utterances(utts)] == ["a", "b", "c"]


def test_speakers_in_orders_other_then_legacy():
    utts = [Utterance(0, 1, "spk10", "x"), Utterance(0, 1, OTHER, "partner"),
            Utterance(1, 2, ME, "me"), Utterance(2, 3, "spk2", "old"), Utterance(3, 4, UNKNOWN, "?")]
    assert speakers_in(utts) == [OTHER, "spk2", "spk10", UNKNOWN]


def test_speakers_in_preserves_appearance_order_for_teams_speakers():
    utts = [
        Utterance(0, 1, ME, "hi"),
        Utterance(1, 2, "t:박OO", "a"),
        Utterance(3, 4, "t:김OO", "b"),
        Utterance(5, 6, "spk1", "c"),
    ]
    assert speakers_in(utts) == ["spk1", "t:박OO", "t:김OO"]


def test_assign_speakers_hybrid_priorities():
    segs = [
        Segment(0.0, 2.0, "from teams", "ko"),
        Segment(3.0, 5.0, "overlap spk2", "ko"),
        Segment(6.0, 7.0, "near spk2", "ko"),
        Segment(20.0, 22.0, "far fallback", "ko"),
    ]
    turns = [
        Turn(0.0, 2.0, 0),   # spk1 (overridden by teams_assigned[0])
        Turn(2.8, 5.2, 1),   # spk2 (overlaps seg 1, within 1.5s of seg 2)
    ]
    utts = assign_speakers_hybrid(
        segs,
        turns=turns,
        teams_assigned={0: "김OO"},
    )
    assert [(u.speaker, u.text) for u in utts] == [
        ("t:김OO", "from teams"),
        ("spk2", "overlap spk2 near spk2"),
        (OTHER, "far fallback"),
    ]


def test_assign_speakers_hybrid_unifies_voiceprint_with_teams_name():
    segs = [
        Segment(0.0, 3.0, "teams part", "ko"),
        Segment(3.5, 6.0, "diarize part", "ko"),
    ]
    turns = [Turn(3.4, 6.0, 0)]  # spk1
    utts = assign_speakers_hybrid(
        segs,
        turns=turns,
        teams_assigned={0: "김OO"},
        voiceprint_names={"spk1": "김OO"},
    )
    assert len(utts) == 1
    assert utts[0].speaker == "t:김OO"
    assert utts[0].text == "teams part diarize part"


def test_assign_speakers_hybrid_prefer_diarize_and_mixed_clusters():
    segs = [
        Segment(0.0, 3.0, "spk1 clean", "ko"),        # spk1 (순수 클러스터 -> teams 오표시 무시하고 spk1 유지)
        Segment(5.0, 9.0, "mixed alice", "ko"),       # spk2 (혼합 클러스터 -> teams_assigned로 분리)
        Segment(10.5, 14.5, "mixed bob", "ko"),       # spk2 (혼합 클러스터 -> teams_assigned로 분리)
        Segment(20.0, 22.0, "uncovered teams", "ko"), # 턴 없음 -> teams_assigned 폴백
        Segment(30.0, 32.0, "uncovered other", "ko"), # 턴/teams 모두 없음 -> OTHER
    ]
    turns = [
        Turn(0.0, 3.0, 0),    # spk1
        Turn(5.0, 14.5, 1),   # spk2 (mixed)
    ]
    utts = assign_speakers_hybrid(
        segs,
        turns=turns,
        teams_assigned={0: "오표시화자", 1: "Alice", 2: "Bob", 3: "Charlie"},
        prefer_diarize=True,
        mixed_clusters={"spk2"},
    )
    assert [(u.speaker, u.text) for u in utts] == [
        ("spk1", "spk1 clean"),
        ("t:Alice", "mixed alice"),
        ("t:Bob", "mixed bob"),
        ("t:Charlie", "uncovered teams"),
        (OTHER, "uncovered other"),
    ]


def test_long_monologue_is_split_into_lines():
    utts = [Utterance(i * 5.0, i * 5.0 + 4.5, OTHER, f"sentence number {i}.") for i in range(40)]  # 200초 독백
    out = join_utterances(utts)
    assert len(out) >= 4
    assert all(u.end - u.start <= 60.0 for u in out)
    assert " ".join(u.text for u in out) == " ".join(u.text for u in utts)
    many = [Utterance(i * 0.5, i * 0.5 + 0.4, OTHER, "w" * 100) for i in range(20)]  # 글자 수 상한
    assert all(len(u.text) <= 600 for u in join_utterances(many))


def test_language_change_starts_new_line():
    utts = [Utterance(0, 2, ME, "안녕하세요.", "ko"), Utterance(2.3, 4, ME, "Let's start.", "en"),
            Utterance(4.2, 5, ME, "Okay.", "en")]
    out = join_utterances(utts)
    assert [(u.text, u.lang) for u in out] == [("안녕하세요.", "ko"), ("Let's start. Okay.", "en")]


def test_mark_low_conf_words_and_join():
    ws = [Word(0, 1, " The", 0.9), Word(1, 2, " CPK", 0.1), Word(2, 3, " is", 0.8)]
    assert mark_low_conf(ws, 0.3) == "The CPK(?) is"
    seg = Segment(0, 3, "The CPK is", "en", ws)
    u = mic_utterances([seg])[0]
    assert u.text == "The CPK is" and u.marked == "The CPK(?) is"


def test_join_utterances_marked_does_not_duplicate_text():
    """prev.marked 가 비어 있고 u.marked 가 있을 때 u.text 가 중복되지 않아야 합니다."""
    utts = [
        Utterance(0.0, 1.0, OTHER, "hello", "en", ""),
        Utterance(1.2, 2.0, OTHER, "world", "en", "world(?)"),
    ]
    out = join_utterances(utts)
    assert len(out) == 1
    assert out[0].text == "hello world"
    assert out[0].marked == "hello world(?)"

    utts2 = [
        Utterance(0.0, 1.0, OTHER, "hello", "en", "hello(?)"),
        Utterance(1.2, 2.0, OTHER, "world", "en", ""),
    ]
    out2 = join_utterances(utts2)
    assert out2[0].text == "hello world"
    assert out2[0].marked == "hello(?) world"
