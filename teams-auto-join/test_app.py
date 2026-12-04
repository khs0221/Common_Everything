from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from db import MeetingDB


def test_db_crud_and_recurrence_with_id_mode(tmp_path: Path) -> None:
    db = MeetingDB(tmp_path / "test.db")
    created = db.create_meeting(
        title="금요일 주간회의",
        start_time="2026-12-04T10:00",  # Friday
        join_mode="id",
        meeting_code="412 345 678 901",
        passcode="Ab3xYz",
        end_time="2026-12-04T11:00",
        join_early_minutes=2,
        recurrence="weekdays",
    )
    assert created["id"] == 1
    assert created["join_mode"] == "id"
    assert created["meeting_code"] == "412 345 678 901"
    assert created["passcode"] == "Ab3xYz"
    assert created["status"] == "scheduled"

    # Due check: 09:58 should trigger (2 minutes early)
    due = db.get_due_meetings(datetime(2026, 12, 4, 9, 58))
    assert len(due) == 1
    assert due[0]["id"] == 1

    # Not due yet at 09:57
    not_due = db.get_due_meetings(datetime(2026, 12, 4, 9, 57))
    assert len(not_due) == 0

    # Weekdays recurrence from Friday -> next Monday (Dec 7) preserving ID/passcode
    next_item = db.schedule_next_recurrence(created)
    assert next_item is not None
    assert next_item["start_time"] == "2026-12-07T10:00"
    assert next_item["end_time"] == "2026-12-07T11:00"
    assert next_item["join_mode"] == "id"
    assert next_item["meeting_code"] == "412 345 678 901"
    assert next_item["passcode"] == "Ab3xYz"

    assert db.delete_meeting(created["id"]) is True
    assert db.get_meeting(created["id"]) is None


def test_api_endpoints_id_and_url_modes(tmp_path: Path, monkeypatch) -> None:
    test_db = MeetingDB(tmp_path / "api_test.db")
    monkeypatch.setattr(app_module, "db", test_db)
    monkeypatch.setattr(app_module.browser_manager, "db", test_db)
    monkeypatch.setattr(app_module.browser_manager, "start", lambda: None)
    monkeypatch.setattr(app_module.browser_manager, "stop", lambda: None)

    with TestClient(app_module.app) as client:
        # Index HTML
        res_home = client.get("/")
        assert res_home.status_code == 200
        assert "회의 ID + 비밀번호" in res_home.text

        start = (datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
        end_after = (datetime.now() + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")

        # Missing meeting_code in ID mode rejected
        res_bad_id = client.post(
            "/api/meetings",
            json={"title": "ID 누락", "join_mode": "id", "meeting_code": "", "start_time": start},
        )
        assert res_bad_id.status_code == 422

        # Invalid URL in URL mode rejected
        res_bad_url = client.post(
            "/api/meetings",
            json={"title": "잘못된 링크", "join_mode": "url", "url": "not-a-url", "start_time": start},
        )
        assert res_bad_url.status_code == 422

        # Valid ID + passcode meeting creation
        res_id_ok = client.post(
            "/api/meetings",
            json={
                "title": "ID 입장 테스트",
                "join_mode": "id",
                "meeting_code": "412 345 678 901",
                "passcode": "Pass123",
                "start_time": start,
                "end_time": end_after,
                "join_early_minutes": 1,
                "recurrence": "none",
            },
        )
        assert res_id_ok.status_code == 200
        m1 = res_id_ok.json()["meeting"]
        assert m1["join_mode"] == "id"
        assert m1["meeting_code"] == "412 345 678 901"
        assert m1["passcode"] == "Pass123"

        # Valid URL meeting creation still works
        res_url_ok = client.post(
            "/api/meetings",
            json={
                "title": "URL 입장 테스트",
                "join_mode": "url",
                "url": "https://teams.microsoft.com/l/meetup-join/abc",
                "start_time": start,
                "end_time": end_after,
            },
        )
        assert res_url_ok.status_code == 200
        m2 = res_url_ok.json()["meeting"]
        assert m2["join_mode"] == "url"

        # List both meetings
        res_list = client.get("/api/meetings")
        assert res_list.status_code == 200
        assert len(res_list.json()["meetings"]) == 2

        # Delete meetings
        assert client.delete(f"/api/meetings/{m1['id']}").status_code == 200
        assert client.delete(f"/api/meetings/{m2['id']}").status_code == 200
