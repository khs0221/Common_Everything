from __future__ import annotations

import asyncio
import ctypes
import sys
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator

from db import BASE_DIR, VALID_JOIN_MODES, VALID_RECURRENCES, MeetingDB
from teams_bot import TeamsBrowserManager

STATIC_DIR = BASE_DIR / "static"

db = MeetingDB()
browser_manager = TeamsBrowserManager(db=db)

# Windows execution state flags (prevent system sleep while allowing screen lock/off)
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def prevent_system_sleep() -> bool:
    if sys.platform != "win32":
        return False
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        return True
    except Exception:
        return False


def restore_system_sleep() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
    except Exception:
        pass


class MeetingCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    join_mode: str = Field(default="id")
    url: str = Field(default="", max_length=2000)
    meeting_code: str = Field(default="", max_length=100)
    passcode: str = Field(default="", max_length=100)
    start_time: str = Field(..., description="YYYY-MM-DDTHH:MM")
    end_time: str | None = Field(default=None, description="YYYY-MM-DDTHH:MM")
    join_early_minutes: int = Field(default=1, ge=0, le=15)
    recurrence: str = Field(default="none")

    @field_validator("title")
    @classmethod
    def clean_title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("회의 제목을 입력해 주세요.")
        return v

    @field_validator("join_mode")
    @classmethod
    def validate_join_mode(cls, v: str) -> str:
        if v not in VALID_JOIN_MODES:
            raise ValueError(f"지원하지 않는 입장 방식입니다: {v}")
        return v

    @field_validator("url", "meeting_code", "passcode")
    @classmethod
    def strip_strings(cls, v: str) -> str:
        return v.strip()

    @field_validator("start_time")
    @classmethod
    def validate_start_time(cls, v: str) -> str:
        try:
            dt = datetime.fromisoformat(v)
        except ValueError as exc:
            raise ValueError("시작 시간 형식이 올바르지 않습니다.") from exc
        return dt.strftime("%Y-%m-%dT%H:%M")

    @field_validator("end_time")
    @classmethod
    def validate_end_time(cls, v: str | None) -> str | None:
        if not v or not v.strip():
            return None
        try:
            dt = datetime.fromisoformat(v)
        except ValueError as exc:
            raise ValueError("종료 시간 형식이 올바르지 않습니다.") from exc
        return dt.strftime("%Y-%m-%dT%H:%M")

    @field_validator("recurrence")
    @classmethod
    def validate_recurrence(cls, v: str) -> str:
        if v not in VALID_RECURRENCES:
            raise ValueError(f"지원하지 않는 반복 옵션입니다: {v}")
        return v

    @model_validator(mode="after")
    def validate_mode_fields(self) -> "MeetingCreateRequest":
        if self.join_mode == "id":
            if not self.meeting_code:
                raise ValueError("회의 ID를 입력해 주세요.")
        else:
            parsed = urlparse(self.url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError("올바른 http/https 회의 링크를 입력해 주세요.")
        return self


async def scheduler_loop() -> None:
    while True:
        try:
            due_meetings = db.get_due_meetings()
            for meeting in due_meetings:
                meeting_id = int(meeting["id"])
                # Mark as joining immediately so it isn't picked up twice
                db.update_status(meeting_id, "joining", "예약 시간이 되어 입장을 준비 중입니다...")
                browser_manager.join_meeting(
                    meeting_id=meeting_id,
                    title=meeting["title"],
                    join_mode=meeting.get("join_mode", "id"),
                    url=meeting.get("url", ""),
                    meeting_code=meeting.get("meeting_code", ""),
                    passcode=meeting.get("passcode", ""),
                    end_time=meeting.get("end_time"),
                )
                # If recurring, automatically queue the next occurrence
                next_item = db.schedule_next_recurrence(meeting)
                if next_item:
                    db.add_log(
                        "INFO",
                        f"[{meeting['title']}] 다음 반복 회의 자동 예약됨 ({next_item['start_time']})",
                        int(next_item["id"]),
                    )
        except Exception as exc:
            db.add_log("ERROR", f"스케줄러 오류: {exc}")
        await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.reset_stale_active_meetings()
    sleep_blocked = prevent_system_sleep()
    browser_manager.start()
    if sleep_blocked:
        db.add_log("INFO", "Teams 자동 참석 서버가 시작되었습니다. (Windows 절전 자동 방지 활성화)")
    else:
        db.add_log("INFO", "Teams 자동 참석 서버가 시작되었습니다.")
    task = asyncio.create_task(scheduler_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        browser_manager.stop()
        restore_system_sleep()


app = FastAPI(title="Teams Auto Join", lifespan=lifespan)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(Path(STATIC_DIR) / "index.html")


@app.get("/api/status")
def get_status() -> dict[str, Any]:
    return {
        "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        **browser_manager.get_status(),
    }


@app.post("/api/auth/open-login")
def open_login() -> dict[str, str]:
    browser_manager.open_login_window()
    return {"message": "Teams 로그인용 Chrome 창을 여는 중입니다."}


@app.get("/api/meetings")
def list_meetings() -> dict[str, Any]:
    return {"meetings": db.list_meetings()}


@app.post("/api/meetings")
def create_meeting(payload: MeetingCreateRequest) -> dict[str, Any]:
    if payload.end_time:
        start_dt = datetime.fromisoformat(payload.start_time)
        end_dt = datetime.fromisoformat(payload.end_time)
        if end_dt <= start_dt:
            raise HTTPException(status_code=400, detail="종료 시간은 시작 시간보다 뒤여야 합니다.")

    meeting = db.create_meeting(
        title=payload.title,
        start_time=payload.start_time,
        join_mode=payload.join_mode,
        url=payload.url,
        meeting_code=payload.meeting_code,
        passcode=payload.passcode,
        end_time=payload.end_time,
        join_early_minutes=payload.join_early_minutes,
        recurrence=payload.recurrence,
    )
    return {"meeting": meeting}


@app.post("/api/meetings/{meeting_id}/join-now")
def join_meeting_now(meeting_id: int) -> dict[str, Any]:
    meeting = db.get_meeting(meeting_id)
    if not meeting:
        raise HTTPException(status_code=404, detail="회의를 찾을 수 없습니다.")
    db.update_status(meeting_id, "joining", "수동 즉시 입장 요청됨...")
    browser_manager.join_meeting(
        meeting_id=meeting_id,
        title=meeting["title"],
        join_mode=meeting.get("join_mode", "id"),
        url=meeting.get("url", ""),
        meeting_code=meeting.get("meeting_code", ""),
        passcode=meeting.get("passcode", ""),
        end_time=meeting.get("end_time"),
    )
    return {"message": "즉시 입장을 시작했습니다.", "meeting": db.get_meeting(meeting_id)}


@app.post("/api/meetings/{meeting_id}/leave")
def leave_meeting(meeting_id: int) -> dict[str, Any]:
    meeting = db.get_meeting(meeting_id)
    if not meeting:
        raise HTTPException(status_code=404, detail="회의를 찾을 수 없습니다.")
    browser_manager.leave_meeting(meeting_id, reason="사용자가 퇴장 버튼을 눌렀습니다.")
    return {"message": "회의 퇴장을 요청했습니다."}


@app.delete("/api/meetings/{meeting_id}")
def delete_meeting(meeting_id: int) -> dict[str, Any]:
    meeting = db.get_meeting(meeting_id)
    if not meeting:
        raise HTTPException(status_code=404, detail="회의를 찾을 수 없습니다.")
    if meeting["status"] in ("joining", "joined"):
        browser_manager.leave_meeting(meeting_id, reason="예약이 삭제되어 퇴장했습니다.")
    db.delete_meeting(meeting_id)
    db.add_log("INFO", f"회의 예약 삭제: [{meeting['title']}]", meeting_id)
    return {"deleted": True}


@app.get("/api/logs")
def get_logs(limit: int = 50) -> dict[str, Any]:
    return {"logs": db.list_logs(limit=min(max(limit, 1), 200))}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8765, reload=False)
