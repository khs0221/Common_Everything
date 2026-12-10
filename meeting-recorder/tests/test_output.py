from mrec import output
from mrec.merge import ME, OTHER, Utterance


def _utts():
    return [Utterance(0.0, 2.0, ME, "Hello all."), Utterance(3.0, 5.0, OTHER, "Hi."),
            Utterance(3725.0, 3730.0, OTHER, "Bye\nnow.")]


def test_fmt_and_names():
    assert output.fmt_time(3725.9) == "01:02:05"
    assert output.display_name(ME) == "나"
    assert output.display_name(OTHER) == "상대방"
    assert output.display_name(OTHER, {OTHER: "Partner"}) == "Partner"
    assert output.display_name("spk2") == "참석자 2"  # 구 기록 호환
    assert output.display_name("t:김OO") == "김OO"
    assert output.clean_name("  **Bob**\n Lee ") == "Bob Lee"


def test_write_outputs_and_apply_names(tmp_path):
    meta = {"started_at": "2026-11-23T10:00:00", "seconds": 3730.0, "language": "auto"}
    outs = output.write_outputs(tmp_path, _utts(), meta)
    md = outs["record"].read_text(encoding="utf-8-sig")
    txt = outs["copilot"].read_text(encoding="utf-8-sig")
    assert outs["record"].read_bytes().startswith(b"\xef\xbb\xbf")  # 메모장 호환 BOM
    assert "**[00:00:00] 나:** Hello all." in md
    assert "[01:02:05] 상대방: Bye now." in txt  # 줄바꿈 제거
    assert "결정 사항" in txt and "할 일" in txt and "미결 사항" in txt and "주요 논의 내용" in txt
    assert txt.index("=== 회의 기록 시작 ===") > txt.index("미결 사항")
    output.apply_names(tmp_path, {OTHER: "Alice", ME: "김"})
    txt2 = (tmp_path / output.COPILOT_TXT).read_text(encoding="utf-8-sig")
    assert "[00:00:03] Alice: Hi." in txt2 and "[00:00:00] 김: Hello all." in txt2
    assert "발언자: 김, Alice" in txt2
    # 이름을 비우면 원래 표시로 돌아감
    output.apply_names(tmp_path, {OTHER: ""})
    txt3 = (tmp_path / output.COPILOT_TXT).read_text(encoding="utf-8-sig")
    assert "상대방: Hi." in txt3 and "김: Hello all." in txt3


def test_speaker_mode_and_copilot_attendee_hint(tmp_path):
    utts = [
        Utterance(0.0, 2.0, ME, "시작하겠습니다."),
        Utterance(3.0, 6.0, "spk1", "네, 김 팀장입니다."),
        Utterance(7.0, 10.0, "spk2", "일정 공유드릴게요."),
    ]
    meta = {
        "started_at": "2026-12-10T10:00:00",
        "seconds": 12.0,
        "language": "ko",
        "speaker_mode": "diarize+voiceprint",
        "attendees": ["김OO", "이OO", "박OO"],
    }
    outs = output.write_outputs(tmp_path, utts, meta, names={"spk1": "김OO"})
    md = outs["record"].read_text(encoding="utf-8-sig")
    txt = outs["copilot"].read_text(encoding="utf-8-sig")
    assert "화자 구분 방식: 오디오 화자 분리 + 음성 지문" in md
    assert "화자 구분 방식: 오디오 화자 분리 + 음성 지문" in txt
    assert "추가 요청(화자 이름 추정)" in txt
    assert "김OO, 이OO, 박OO" in txt
    assert "참석자 2" in txt

    # 모든 화자에 이름이 지정되면 추정 지시문이 빠짐
    output.apply_names(tmp_path, {"spk2": "이OO"})
    txt2 = (tmp_path / output.COPILOT_TXT).read_text(encoding="utf-8-sig")
    assert "추가 요청(화자 이름 추정)" not in txt2


def test_empty_result_message(tmp_path):
    outs = output.write_outputs(tmp_path, [], {"seconds": 5})
    assert "알아들은 말이 없습니다" in outs["record"].read_text(encoding="utf-8-sig")
