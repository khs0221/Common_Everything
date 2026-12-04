from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from db import DATA_DIR, MeetingDB

PROFILE_DIR = DATA_DIR / "chrome_profile"
TEAMS_HOME_URL = "https://teams.microsoft.com/"
TEAMS_JOIN_BY_ID_URL = "https://www.microsoft.com/en-us/microsoft-teams/join-a-meeting"


@dataclass
class ActiveMeetingSession:
    meeting_id: int
    title: str
    url: str
    end_time: datetime | None
    page: Any
    joined_at: datetime


class TeamsBrowserManager:
    """
    Runs a dedicated single worker thread owning Playwright's sync API and a
    single persistent Chrome profile so there are never profile lock conflicts
    or cross-thread greenlet errors on Windows.
    """

    def __init__(self, db: MeetingDB, profile_dir: Path = PROFILE_DIR) -> None:
        self.db = db
        self.profile_dir = Path(profile_dir)
        self.profile_dir.mkdir(parents=True, exist_ok=True)

        self._cmd_queue: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()
        self._stop_event = threading.Event()
        self._worker_thread: threading.Thread | None = None

        self._playwright: Any = None
        self._context: Any = None
        self._login_page: Any = None
        self._active_sessions: dict[int, ActiveMeetingSession] = {}
        self._state_lock = threading.Lock()
        self._browser_mode: str = "idle"  # idle | ready | error
        self._last_error: str = ""

    def start(self) -> None:
        if self._worker_thread and self._worker_thread.is_alive():
            return
        self._stop_event.clear()
        self._worker_thread = threading.Thread(
            target=self._worker_loop,
            name="teams-browser-worker",
            daemon=True,
        )
        self._worker_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._cmd_queue.put(("shutdown", {}))
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=8)

    def open_login_window(self) -> None:
        self._cmd_queue.put(("open_login", {}))

    def join_meeting(
        self,
        meeting_id: int,
        title: str,
        join_mode: str = "id",
        url: str = "",
        meeting_code: str = "",
        passcode: str = "",
        end_time: str | None = None,
    ) -> None:
        self._cmd_queue.put(
            (
                "join_meeting",
                {
                    "meeting_id": meeting_id,
                    "title": title,
                    "join_mode": join_mode,
                    "url": url,
                    "meeting_code": meeting_code,
                    "passcode": passcode,
                    "end_time": end_time,
                },
            )
        )

    def leave_meeting(self, meeting_id: int, reason: str = "사용자 요청으로 퇴장했습니다.") -> None:
        self._cmd_queue.put(
            (
                "leave_meeting",
                {"meeting_id": meeting_id, "reason": reason},
            )
        )

    def get_status(self) -> dict[str, Any]:
        with self._state_lock:
            profile_exists = any(self.profile_dir.iterdir()) if self.profile_dir.exists() else False
            return {
                "browser_state": self._browser_mode,
                "profile_initialized": profile_exists,
                "profile_path": str(self.profile_dir),
                "active_meeting_ids": list(self._active_sessions.keys()),
                "login_window_open": self._login_page is not None,
                "last_error": self._last_error,
            }

    # ------------------------------------------------------------------
    # Worker thread internals
    # ------------------------------------------------------------------

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                cmd, payload = self._cmd_queue.get(timeout=1.0)
            except queue.Empty:
                self._housekeep()
                continue

            if cmd == "shutdown":
                self._close_browser()
                break
            elif cmd == "open_login":
                self._handle_open_login()
            elif cmd == "join_meeting":
                self._handle_join_meeting(payload)
            elif cmd == "leave_meeting":
                self._handle_leave_meeting(
                    int(payload["meeting_id"]),
                    str(payload.get("reason", "회의에서 퇴장했습니다.")),
                )

            self._housekeep()

    def _ensure_browser(self) -> Any:
        if self._context is not None:
            try:
                # Probe if browser context is still alive
                _ = self._context.pages
                return self._context
            except Exception:
                self._close_browser()

        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            msg = "Playwright가 설치되어 있지 않습니다. setup.bat 또는 pip install -r requirements.txt를 실행하세요."
            self._set_error(msg)
            raise RuntimeError(msg) from exc

        self._playwright = sync_playwright().start()
        launch_args = [
            "--disable-notifications",
            "--disable-infobars",
            "--no-first-run",
            "--no-default-browser-check",
            "--use-fake-ui-for-media-stream",
        ]

        # Prefer installed Windows Google Chrome so no separate browser download is needed.
        try:
            self._context = self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir),
                channel="chrome",
                headless=False,
                args=launch_args,
                permissions=[],
                viewport={"width": 1280, "height": 800},
            )
        except Exception as chrome_err:
            self.db.add_log(
                "WARN",
                f"설치된 Chrome 실행 실패({chrome_err}), 기본 Chromium으로 재시도합니다.",
            )
            self._context = self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir),
                headless=False,
                args=launch_args,
                permissions=[],
                viewport={"width": 1280, "height": 800},
            )

        with self._state_lock:
            self._browser_mode = "ready"
            self._last_error = ""
        return self._context

    def _close_browser(self) -> None:
        if self._context is not None:
            try:
                self._context.close()
            except Exception:
                pass
            self._context = None
        if self._playwright is not None:
            try:
                self._playwright.stop()
            except Exception:
                pass
            self._playwright = None
        with self._state_lock:
            self._login_page = None
            self._active_sessions.clear()
            self._browser_mode = "idle"

    def _set_error(self, message: str) -> None:
        with self._state_lock:
            self._browser_mode = "error"
            self._last_error = message

    def _handle_open_login(self) -> None:
        try:
            context = self._ensure_browser()
            if self._login_page is not None:
                try:
                    if not self._login_page.is_closed():
                        self._login_page.bring_to_front()
                        self.db.add_log("INFO", "이미 열려 있는 Teams 로그인 창을 앞으로 가져왔습니다.")
                        return
                except Exception:
                    pass

            page = context.pages[0] if context.pages and not self._active_sessions else context.new_page()
            page.goto(TEAMS_HOME_URL, wait_until="domcontentloaded", timeout=45000)
            with self._state_lock:
                self._login_page = page
            self.db.add_log(
                "INFO",
                "Teams 로그인용 Chrome 창을 열었습니다. 로그인을 완료한 뒤 창을 닫아주세요.",
            )
        except Exception as exc:
            err_msg = f"Teams 로그인 창 열기 실패: {exc}"
            self._set_error(err_msg)
            self.db.add_log("ERROR", err_msg)

    def _handle_join_meeting(self, payload: dict[str, Any]) -> None:
        meeting_id = int(payload["meeting_id"])
        title = str(payload["title"])
        join_mode = str(payload.get("join_mode", "id"))
        url = str(payload.get("url", "")).strip()
        meeting_code = str(payload.get("meeting_code", "")).strip()
        passcode = str(payload.get("passcode", "")).strip()
        end_time_str = payload.get("end_time")
        end_dt: datetime | None = None
        if end_time_str:
            try:
                end_dt = datetime.fromisoformat(end_time_str)
            except ValueError:
                end_dt = None

        with self._state_lock:
            if meeting_id in self._active_sessions:
                self.db.add_log("INFO", f"[{title}] 이미 참석 중인 회의입니다.", meeting_id)
                return

        self.db.update_status(meeting_id, "joining", "브라우저를 열고 회의 페이지로 이동 중...")
        if join_mode == "id":
            self.db.add_log("INFO", f"[{title}] 회의 ID({meeting_code})로 자동 입장 시작", meeting_id)
        else:
            self.db.add_log("INFO", f"[{title}] 회의 링크로 자동 입장 시작: {url}", meeting_id)

        page = None
        try:
            context = self._ensure_browser()
            page = context.new_page()

            if join_mode == "id":
                page = self._enter_meeting_id_and_passcode(
                    context=context,
                    page=page,
                    meeting_id=meeting_id,
                    title=title,
                    meeting_code=meeting_code,
                    passcode=passcode,
                )
            else:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(2500)

            # Step 1: If Teams launcher page appears, click "Continue on this browser"
            self._click_continue_in_browser(page, meeting_id, title)

            # Step 2: Wait for pre-join screen or detect login redirect
            join_btn = self._wait_for_prejoin_button(page, timeout_sec=60)
            if join_btn is None:
                if self._looks_like_login_page(page):
                    raise RuntimeError(
                        "Teams 로그인이 필요합니다. 상단의 'Teams 로그인 설정' 버튼으로 먼저 로그인해 주세요."
                    )
                raise RuntimeError(
                    "회의 참가('지금 참가' / 'Join now') 버튼을 찾지 못했습니다. 회의 ID/비밀번호 또는 링크가 올바른지 확인해 주세요."
                )

            # Step 3: Ensure camera & microphone are turned OFF before joining
            self._ensure_media_off(page, meeting_id, title)
            page.wait_for_timeout(800)

            # Step 4: Click Join Now
            join_btn.click(timeout=15000)
            page.wait_for_timeout(2000)

            with self._state_lock:
                self._active_sessions[meeting_id] = ActiveMeetingSession(
                    meeting_id=meeting_id,
                    title=title,
                    url=page.url or url,
                    end_time=end_dt,
                    page=page,
                    joined_at=datetime.now(),
                )

            msg = "회의 입장 완료 (마이크/카메라 OFF)"
            if end_dt:
                msg += f" · {end_dt.strftime('%H:%M')} 자동 퇴장 예정"
            self.db.update_status(meeting_id, "joined", msg)
            self.db.add_log("INFO", f"[{title}] {msg}", meeting_id)

        except Exception as exc:
            err_msg = str(exc)
            self.db.update_status(meeting_id, "failed", err_msg)
            self.db.add_log("ERROR", f"[{title}] 입장 실패: {err_msg}", meeting_id)
            if page is not None:
                try:
                    page.close()
                except Exception:
                    pass

    def _enter_meeting_id_and_passcode(
        self,
        context: Any,
        page: Any,
        meeting_id: int,
        title: str,
        meeting_code: str,
        passcode: str,
    ) -> Any:
        page.goto(TEAMS_JOIN_BY_ID_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(2500)

        # Normalize meeting ID (strip spaces)
        clean_code = "".join(meeting_code.split())

        id_selectors = [
            'input[placeholder*="meeting ID" i]',
            'input[aria-label*="meeting ID" i]',
            'input[placeholder*="회의 ID"]',
            'input[aria-label*="회의 ID"]',
            'input[id*="meeting" i][id*="id" i]',
            'input[name*="meeting" i]',
        ]
        id_input = self._find_first_visible(page, id_selectors, timeout_sec=15)
        if id_input is None:
            raise RuntimeError("Microsoft Teams 회의 ID 입력창을 찾지 못했습니다.")

        id_input.click()
        id_input.fill(clean_code)
        self.db.add_log("INFO", f"[{title}] 회의 ID 입력 완료", meeting_id)

        if passcode:
            pass_selectors = [
                'input[placeholder*="passcode" i]',
                'input[aria-label*="passcode" i]',
                'input[placeholder*="암호"]',
                'input[aria-label*="암호"]',
                'input[placeholder*="비밀번호"]',
                'input[id*="passcode" i]',
                'input[name*="passcode" i]',
            ]
            pass_input = self._find_first_visible(page, pass_selectors, timeout_sec=5)
            if pass_input is None:
                raise RuntimeError("회의 비밀번호(암호) 입력창을 찾지 못했습니다.")
            pass_input.click()
            pass_input.fill(passcode)
            self.db.add_log("INFO", f"[{title}] 회의 비밀번호 입력 완료", meeting_id)

        submit_selectors = [
            'button:has-text("Join a meeting")',
            'button:has-text("Join meeting")',
            'button:has-text("모임 참가")',
            'button:has-text("회의 참가")',
            'button[type="submit"]',
        ]
        submit_btn = self._find_first_visible(page, submit_selectors, timeout_sec=10)
        if submit_btn is None:
            raise RuntimeError("'Join a meeting' 버튼을 찾지 못했습니다.")

        pages_before = list(context.pages)
        submit_btn.click(timeout=10000)
        page.wait_for_timeout(3500)

        # If clicking Join opened a new tab for the Teams launcher, switch to it
        new_pages = [p for p in context.pages if p not in pages_before]
        if new_pages:
            target_page = new_pages[-1]
            try:
                page.close()
            except Exception:
                pass
            target_page.wait_for_timeout(1500)
            return target_page
        return page

    def _find_first_visible(self, page: Any, selectors: list[str], timeout_sec: int = 10) -> Any | None:
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            for sel in selectors:
                try:
                    loc = page.locator(sel).first
                    if loc.is_visible(timeout=250):
                        return loc
                except Exception:
                    continue
            page.wait_for_timeout(400)
        return None

    def _click_continue_in_browser(self, page: Any, meeting_id: int, title: str) -> None:
        selectors = [
            '[data-tid="joinOnWeb"]',
            'button:has-text("이 브라우저에서 계속")',
            'a:has-text("이 브라우저에서 계속")',
            'button:has-text("브라우저에서 계속")',
            'a:has-text("브라우저에서 계속")',
            'button:has-text("Continue on this browser")',
            'a:has-text("Continue on this browser")',
            'button:has-text("Join on the web instead")',
            'a:has-text("Join on the web instead")',
        ]
        for _ in range(5):
            for sel in selectors:
                try:
                    loc = page.locator(sel).first
                    if loc.is_visible(timeout=500):
                        loc.click(timeout=5000)
                        self.db.add_log("INFO", f"[{title}] '브라우저에서 계속' 클릭", meeting_id)
                        page.wait_for_timeout(2500)
                        return
                except Exception:
                    continue
            page.wait_for_timeout(1000)

    def _wait_for_prejoin_button(self, page: Any, timeout_sec: int = 60) -> Any | None:
        join_selectors = [
            '[data-tid="prejoin-join-button"]',
            'button:has-text("지금 참가")',
            'button:has-text("Join now")',
        ]
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            if page.is_closed():
                return None

            # Dismiss occasional "Continue without audio or video" prompt if camera/mic blocked
            for dismiss_sel in (
                'button:has-text("오디오 또는 비디오 없이 계속")',
                'button:has-text("Continue without audio or video")',
            ):
                try:
                    btn = page.locator(dismiss_sel).first
                    if btn.is_visible(timeout=200):
                        btn.click(timeout=3000)
                        page.wait_for_timeout(800)
                except Exception:
                    pass

            for sel in join_selectors:
                try:
                    loc = page.locator(sel).first
                    if loc.is_visible(timeout=300) and loc.is_enabled(timeout=300):
                        return loc
                except Exception:
                    continue

            if self._looks_like_login_page(page):
                # Give a brief moment in case SSO auto-redirects
                page.wait_for_timeout(2000)
                if self._looks_like_login_page(page):
                    return None

            page.wait_for_timeout(1000)
        return None

    def _looks_like_login_page(self, page: Any) -> bool:
        try:
            current_url = (page.url or "").lower()
            if "login.microsoftonline.com" in current_url or "login.live.com" in current_url:
                return True
        except Exception:
            pass
        return False

    def _ensure_media_off(self, page: Any, meeting_id: int, title: str) -> None:
        # 1) Camera OFF
        cam_selectors = [
            '[data-tid="toggle-video"]',
            'button[aria-label*="카메라"]',
            'button[aria-label*="Camera"]',
            'input[data-tid="toggle-video"]',
        ]
        self._turn_toggle_off(page, cam_selectors, "카메라", meeting_id, title)

        # 2) Microphone OFF
        mic_selectors = [
            '[data-tid="toggle-mute"]',
            'button[aria-label*="마이크"]',
            'button[aria-label*="Mic"]',
            'input[data-tid="toggle-mute"]',
        ]
        self._turn_toggle_off(page, mic_selectors, "마이크", meeting_id, title)

    def _turn_toggle_off(
        self,
        page: Any,
        selectors: list[str],
        label: str,
        meeting_id: int,
        title: str,
    ) -> None:
        for sel in selectors:
            try:
                loc = page.locator(sel).first
                if not loc.is_visible(timeout=500):
                    continue
                aria_checked = (loc.get_attribute("aria-checked") or "").lower()
                aria_pressed = (loc.get_attribute("aria-pressed") or "").lower()
                title_attr = (loc.get_attribute("title") or "").lower()
                aria_label = (loc.get_attribute("aria-label") or "").lower()

                is_on = (
                    aria_checked == "true"
                    or aria_pressed == "true"
                    or "끄기" in title_attr
                    or "음소거" in title_attr
                    or "turn camera off" in title_attr
                    or "mute" in title_attr
                    and "unmute" not in title_attr
                    or ("끄기" in aria_label and "켜기" not in aria_label)
                )
                if is_on:
                    loc.click(timeout=3000)
                    self.db.add_log("INFO", f"[{title}] {label} OFF 전환 완료", meeting_id)
                else:
                    self.db.add_log("INFO", f"[{title}] {label} 이미 OFF 상태 확인", meeting_id)
                return
            except Exception:
                continue

    def _handle_leave_meeting(self, meeting_id: int, reason: str) -> None:
        with self._state_lock:
            session = self._active_sessions.pop(meeting_id, None)

        if session is None:
            return

        page = session.page
        try:
            if not page.is_closed():
                leave_selectors = [
                    '[data-tid="hangup-main-btn"]',
                    '#hangup-button',
                    'button[aria-label*="나가기"]',
                    'button[aria-label*="Leave"]',
                    'button:has-text("나가기")',
                    'button:has-text("Leave")',
                ]
                for sel in leave_selectors:
                    try:
                        loc = page.locator(sel).first
                        if loc.is_visible(timeout=800):
                            loc.click(timeout=3000)
                            page.wait_for_timeout(1000)
                            break
                    except Exception:
                        continue
                page.close()
        except Exception:
            pass

        self.db.update_status(meeting_id, "completed", reason)
        self.db.add_log("INFO", f"[{session.title}] 퇴장 완료 ({reason})", meeting_id)
        self._maybe_close_idle_browser()

    def _housekeep(self) -> None:
        # 1) Check if login page was closed by user
        with self._state_lock:
            login_page = self._login_page
        if login_page is not None:
            try:
                if login_page.is_closed():
                    with self._state_lock:
                        self._login_page = None
                    self.db.add_log("INFO", "Teams 로그인 창이 닫혔습니다. 세션이 저장되었습니다.")
            except Exception:
                with self._state_lock:
                    self._login_page = None

        # 2) Check active meeting tabs for user-closed tabs or scheduled end_time
        now = datetime.now()
        to_leave: list[tuple[int, str]] = []
        closed_ids: list[int] = []

        with self._state_lock:
            sessions_snapshot = list(self._active_sessions.values())

        for session in sessions_snapshot:
            try:
                if session.page.is_closed():
                    closed_ids.append(session.meeting_id)
                    continue
            except Exception:
                closed_ids.append(session.meeting_id)
                continue

            if session.end_time and now >= session.end_time:
                to_leave.append((session.meeting_id, "예정 종료 시간이 되어 자동 퇴장했습니다."))

        for mid in closed_ids:
            with self._state_lock:
                session = self._active_sessions.pop(mid, None)
            if session:
                self.db.update_status(mid, "completed", "브라우저 탭이 닫혀 회의가 종료되었습니다.")
                self.db.add_log("INFO", f"[{session.title}] 브라우저 탭 종료 감지", mid)

        for mid, reason in to_leave:
            self._handle_leave_meeting(mid, reason)

        self._maybe_close_idle_browser()

    def _maybe_close_idle_browser(self) -> None:
        with self._state_lock:
            has_work = bool(self._active_sessions) or (self._login_page is not None)
        if not has_work and self._context is not None:
            self._close_browser()
