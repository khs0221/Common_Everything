const STATUS_LABELS = {
  scheduled: "대기 중",
  joining: "입장 중",
  joined: "참석 중",
  completed: "완료",
  failed: "실패"
};

const RECURRENCE_LABELS = {
  none: "1회",
  daily: "매일",
  weekdays: "평일",
  weekly: "매주",
  custom_days: "요일선택"
};

const DAY_NAMES = { 1: "월", 2: "화", 3: "수", 4: "목", 5: "금", 6: "토", 0: "일" };
const DAY_ORDER = [1, 2, 3, 4, 5, 6, 0];

let currentJoinMode = "id";
let editingMeetingId = null;
let cachedMeetings = [];

function pad(n) {
  return String(n).padStart(2, "0");
}

function toLocalInputValue(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function getSelectedDays() {
  const days = [];
  document.querySelectorAll("#dayPicker .day-btn.active").forEach((btn) => {
    days.push(Number(btn.dataset.day));
  });
  return DAY_ORDER.filter((d) => days.includes(d));
}

function updateSelectedDaysHint() {
  const hint = document.getElementById("selectedDaysHint");
  if (!hint) return;
  const days = getSelectedDays();
  hint.textContent = days.length > 0 ? `선택됨: ${days.map((d) => DAY_NAMES[d]).join(" · ")}` : "요일을 클릭하세요";
}

function setSelectedDays(days) {
  const set = new Set((days || []).map(Number));
  document.querySelectorAll("#dayPicker .day-btn").forEach((btn) => {
    btn.classList.toggle("active", set.has(Number(btn.dataset.day)));
  });
  updateSelectedDaysHint();
}

function syncCustomDaysVisibility() {
  const isCustom = document.getElementById("recurrence").value === "custom_days";
  document.getElementById("customDaysGroup").classList.toggle("hidden", !isCustom);
  updateSelectedDaysHint();
}

function formatRecurrenceLabel(m) {
  if (m.recurrence === "custom_days" && Array.isArray(m.recurrenceDays) && m.recurrenceDays.length > 0) {
    const ordered = DAY_ORDER.filter((d) => m.recurrenceDays.map(Number).includes(d));
    return `매주(${ordered.map((d) => DAY_NAMES[d]).join("·")})`;
  }
  return RECURRENCE_LABELS[m.recurrence] || m.recurrence;
}

function setJoinMode(mode) {
  currentJoinMode = mode;
  const isId = mode === "id";
  document.getElementById("tabId").classList.toggle("active", isId);
  document.getElementById("tabUrl").classList.toggle("active", !isId);
  document.getElementById("idFields").classList.toggle("hidden", !isId);
  document.getElementById("urlFields").classList.toggle("hidden", isId);
  document.getElementById("meetingCode").required = isId;
  document.getElementById("url").required = !isId;
}

function setStartOffset(minutes) {
  const d = new Date(Date.now() + minutes * 60000);
  document.getElementById("startTime").value = toLocalInputValue(d);
}

function setNextHour() {
  const d = new Date();
  d.setHours(d.getHours() + 1, 0, 0, 0);
  document.getElementById("startTime").value = toLocalInputValue(d);
}

function setEndDuration(minutes) {
  const startVal = document.getElementById("startTime").value;
  const base = startVal ? new Date(startVal) : new Date();
  const end = new Date(base.getTime() + minutes * 60000);
  document.getElementById("endTime").value = toLocalInputValue(end);
}

function startEditMeeting(meetingId) {
  const m = cachedMeetings.find((item) => item.id === meetingId);
  if (!m) return;

  editingMeetingId = m.id;
  setJoinMode(m.joinMode || "id");
  document.getElementById("title").value = m.title || "";
  document.getElementById("meetingCode").value = m.meetingCode || "";
  document.getElementById("passcode").value = m.passcode || "";
  document.getElementById("url").value = m.url || "";
  document.getElementById("startTime").value = m.startTime || "";
  document.getElementById("endTime").value = m.endTime || "";
  document.getElementById("cameraMode").value = m.cameraOn ? "on" : "off";
  document.getElementById("micMode").value = m.micOn ? "on" : "off";
  document.getElementById("shutdownOnLeave").checked = Boolean(m.shutdownOnLeave);
  document.getElementById("joinEarly").value = String(m.joinEarlyMinutes ?? 1);
  document.getElementById("recurrence").value = m.recurrence || "none";
  setSelectedDays(m.recurrenceDays || []);
  syncCustomDaysVisibility();

  document.getElementById("formHeading").textContent = "회의 예약 수정";
  document.getElementById("btnSubmit").textContent = "수정 저장";
  document.getElementById("btnCancelEdit").classList.remove("hidden");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function exitEditMode() {
  editingMeetingId = null;
  document.getElementById("title").value = "";
  document.getElementById("meetingCode").value = "";
  document.getElementById("passcode").value = "";
  document.getElementById("url").value = "";
  document.getElementById("endTime").value = "";
  document.getElementById("cameraMode").value = "off";
  document.getElementById("micMode").value = "off";
  document.getElementById("shutdownOnLeave").checked = false;
  document.getElementById("joinEarly").value = "1";
  document.getElementById("recurrence").value = "none";
  setSelectedDays([]);
  syncCustomDaysVisibility();
  setStartOffset(10);

  document.getElementById("formHeading").textContent = "새 회의 예약";
  document.getElementById("btnSubmit").textContent = "예약 등록";
  document.getElementById("btnCancelEdit").classList.add("hidden");
}

async function sendMsg(msg) {
  return new Promise((resolve) => {
    chrome.runtime.sendMessage(msg, (res) => resolve(res || {}));
  });
}

async function checkNativeHost() {
  const statusEl = document.getElementById("nativeHostStatus");
  const res = await sendMsg({ type: "PING_NATIVE_HOST" });
  if (res && res.ok && res.supports_speaker_log) {
    statusEl.textContent = "연동됨 (PC 종료 + 화자 로그 준비 완료)";
    statusEl.style.color = "#22c55e";
  } else if (res && res.ok) {
    statusEl.textContent = "호스트 구버전 — 오른쪽 버튼으로 재등록 필요 (화자 로그 미지원)";
    statusEl.style.color = "#f59e0b";
  } else {
    statusEl.textContent = "미연동 (오른쪽 버튼으로 1회 등록)";
    statusEl.style.color = "#f59e0b";
  }
}

async function renderState() {
  const state = await sendMsg({ type: "GET_STATE" });
  const meetings = state.meetings || [];
  const logs = state.logs || [];
  cachedMeetings = meetings;

  const spkEl = document.getElementById("speakerLogStatus");
  if (spkEl) {
    const st = state.speakerLogStatus;
    if (st && st.lastError) {
      spkEl.textContent = `화자 로그 오류: ${st.lastError}`;
      spkEl.style.color = "#ef4444";
    } else if (st && st.lastAt) {
      const t = new Date(st.lastAt);
      const ts = `${pad(t.getHours())}:${pad(t.getMinutes())}:${pad(t.getSeconds())}`;
      const names = Array.isArray(st.lastSpeakers) && st.lastSpeakers.length > 0
        ? st.lastSpeakers.join(", ")
        : "발언 대기";
      spkEl.textContent = `화자 로그: ${ts} (${names}) · 총 ${st.count || 0}건 기록`;
      spkEl.style.color = "#38bdf8";
    } else {
      spkEl.textContent = "화자 로그: 대기 중 (웹 Teams 통화 진입 시 자동 기록)";
      spkEl.style.color = "#94a3b8";
    }
  }

  const banner = document.getElementById("shutdownBanner");
  const isShutdownPending = Number(state.shutdownScheduledUntil || 0) > Date.now();
  banner.classList.toggle("hidden", !isShutdownPending);
  banner.style.display = isShutdownPending ? "flex" : "none";

  const dot = document.getElementById("awakeDot");
  const text = document.getElementById("awakeText");
  dot.className = "dot" + (state.keepAwake ? " ok" : "");
  text.textContent = state.keepAwake ? "절전 방지 ON" : "대기 중";

  const listEl = document.getElementById("meetingList");
  if (meetings.length === 0) {
    listEl.innerHTML = `<div class="empty">예약된 회의가 없습니다.<br/>위에서 회의 ID·비밀번호와 시간을 입력해 등록하세요.</div>`;
  } else {
    const order = { joined: 0, joining: 1, scheduled: 2, failed: 3, completed: 4 };
    meetings.sort((a, b) => {
      const oa = order[a.status] ?? 9;
      const ob = order[b.status] ?? 9;
      if (oa !== ob) return oa - ob;
      return String(a.startTime).localeCompare(String(b.startTime));
    });

    listEl.innerHTML = meetings
      .map((m) => {
        const badgeClass = `badge badge-${m.status}`;
        const statusLabel = STATUS_LABELS[m.status] || m.status;
        const recLabel = formatRecurrenceLabel(m);
        const startDisp = (m.startTime || "").replace("T", " ");
        const endDisp = m.endTime ? ` ~ ${m.endTime.replace("T", " ")}` : " (수동 퇴장)";
        const target =
          m.joinMode === "id"
            ? `회의 ID: ${m.meetingCode}${m.passcode ? " · 암호 입력됨" : ""}`
            : m.url;
        const mediaDisp = `카메라 ${m.cameraOn ? "ON" : "OFF"} · 마이크 ${m.micOn ? "ON" : "OFF"}${m.shutdownOnLeave ? " · 퇴장 시 PC종료" : ""}`;
        const canJoin = ["scheduled", "failed", "completed"].includes(m.status);
        const canEdit = m.status === "scheduled";
        const canLeave = ["joining", "joined"].includes(m.status);

        return `
          <div class="meeting-item">
            <div class="meeting-top">
              <div class="meeting-title">${escapeHtml(m.title)}</div>
              <span class="${badgeClass}">${escapeHtml(statusLabel)}</span>
            </div>
            <div class="meta">${escapeHtml(startDisp)}${escapeHtml(endDisp)} · ${m.joinEarlyMinutes}분 전 · ${escapeHtml(recLabel)} · ${mediaDisp}</div>
            <div class="target" title="${escapeHtml(target)}">${escapeHtml(target)}</div>
            ${m.statusMessage ? `<div class="msg">${escapeHtml(m.statusMessage)}</div>` : ""}
            <div class="actions">
              ${canJoin ? `<button type="button" class="btn btn-success btn-sm" data-action="join" data-id="${escapeHtml(m.id)}">지금 입장</button>` : ""}
              ${canEdit ? `<button type="button" class="btn btn-sm" data-action="edit" data-id="${escapeHtml(m.id)}">수정</button>` : ""}
              ${canLeave ? `<button type="button" class="btn btn-danger btn-sm" data-action="leave" data-id="${escapeHtml(m.id)}">퇴장</button>` : ""}
              <button type="button" class="btn btn-secondary btn-sm" data-action="delete" data-id="${escapeHtml(m.id)}">삭제</button>
            </div>
          </div>
        `;
      })
      .join("");
  }

  const logEl = document.getElementById("logList");
  if (logs.length === 0) {
    logEl.innerHTML = `<div class="empty" style="padding: 6px;">로그 없음</div>`;
  } else {
    logEl.innerHTML = logs
      .slice(0, 20)
      .map(
        (l) =>
          `<div class="log-row"><span style="color:#64748b">[${escapeHtml((l.time || "").length >= 16 ? l.time.slice(5) : (l.time || ""))}]</span> <span class="log-${escapeHtml(l.level)}">[${escapeHtml(l.level)}]</span> ${escapeHtml(l.message)}</div>`
      )
      .join("");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  setStartOffset(10);
  renderState();
  checkNativeHost();

  document.getElementById("tabId").addEventListener("click", () => setJoinMode("id"));
  document.getElementById("tabUrl").addEventListener("click", () => setJoinMode("url"));
  document.getElementById("btnNextHour").addEventListener("click", setNextHour);
  document.getElementById("btnClearEnd").addEventListener("click", () => {
    document.getElementById("endTime").value = "";
  });
  document.getElementById("recurrence").addEventListener("change", syncCustomDaysVisibility);
  document.getElementById("dayPicker").addEventListener("click", (e) => {
    const btn = e.target.closest(".day-btn");
    if (!btn) return;
    e.preventDefault();
    btn.classList.toggle("active");
    updateSelectedDaysHint();
  });
  document.getElementById("btnCancelEdit").addEventListener("click", exitEditMode);
  document.getElementById("btnRefresh").addEventListener("click", () => {
    renderState();
    checkNativeHost();
  });

  document.getElementById("btnCancelShutdown").addEventListener("click", async () => {
    await sendMsg({ type: "CANCEL_SHUTDOWN" });
    await renderState();
  });

  document.getElementById("btnDiagSpeaker")?.addEventListener("click", async () => {
    const btn = document.getElementById("btnDiagSpeaker");
    btn.textContent = "점검 중...";
    try {
      await sendMsg({ type: "RUN_SPEAKER_DIAG" });
      await renderState();
    } finally {
      btn.textContent = "화자 점검";
    }
  });

  document.getElementById("btnCopyHostCmd").addEventListener("click", async () => {
    const extId = chrome.runtime.id;
    const cmd = `powershell -ExecutionPolicy Bypass -File "$env:USERPROFILE\\Desktop\\teams-auto-join-ext\\native-host\\install_host.ps1" -ExtensionId "${extId}"`;
    try {
      await navigator.clipboard.writeText(cmd);
      const btn = document.getElementById("btnCopyHostCmd");
      btn.textContent = "복사됨! PowerShell에 붙여넣으세요";
      setTimeout(() => {
        btn.textContent = "연동 명령어 복사";
      }, 3000);
    } catch (_) {
      prompt("아래 명령어를 복사해 PowerShell에서 실행하세요:", cmd);
    }
  });

  document.querySelectorAll("[data-start-offset]").forEach((btn) => {
    btn.addEventListener("click", () => setStartOffset(Number(btn.dataset.startOffset)));
  });
  document.querySelectorAll("[data-end-dur]").forEach((btn) => {
    btn.addEventListener("click", () => setEndDuration(Number(btn.dataset.endDur)));
  });

  document.getElementById("meetingForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const startTime = document.getElementById("startTime").value;
    const endTime = document.getElementById("endTime").value || null;
    if (endTime && new Date(endTime) <= new Date(startTime)) {
      alert("종료 시간은 시작 시간보다 뒤여야 합니다.");
      return;
    }

    const recurrence = document.getElementById("recurrence").value;
    const recurrenceDays = recurrence === "custom_days" ? getSelectedDays() : [];
    if (recurrence === "custom_days" && recurrenceDays.length === 0) {
      alert("반복할 요일을 1개 이상 선택해 주세요.");
      return;
    }

    const payload = {
      title: document.getElementById("title").value,
      joinMode: currentJoinMode,
      meetingCode: currentJoinMode === "id" ? document.getElementById("meetingCode").value : "",
      passcode: currentJoinMode === "id" ? document.getElementById("passcode").value : "",
      url: currentJoinMode === "url" ? document.getElementById("url").value : "",
      cameraOn: document.getElementById("cameraMode").value === "on",
      micOn: document.getElementById("micMode").value === "on",
      shutdownOnLeave: document.getElementById("shutdownOnLeave").checked,
      startTime,
      endTime,
      joinEarlyMinutes: Number(document.getElementById("joinEarly").value),
      recurrence,
      recurrenceDays
    };

    if (editingMeetingId) {
      await sendMsg({ type: "UPDATE_MEETING", meetingId: editingMeetingId, payload });
      exitEditMode();
    } else {
      await sendMsg({ type: "ADD_MEETING", payload });
      document.getElementById("title").value = "";
      document.getElementById("meetingCode").value = "";
      document.getElementById("passcode").value = "";
      document.getElementById("url").value = "";
      document.getElementById("endTime").value = "";
      document.getElementById("shutdownOnLeave").checked = false;
      document.getElementById("recurrence").value = "none";
      setSelectedDays([]);
      syncCustomDaysVisibility();
    }
    await renderState();
  });

  document.getElementById("meetingList").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-action]");
    if (!btn) return;
    const action = btn.dataset.action;
    const meetingId = btn.dataset.id;

    if (action === "edit") {
      startEditMeeting(meetingId);
      return;
    } else if (action === "join") {
      await sendMsg({ type: "JOIN_NOW", meetingId });
    } else if (action === "leave") {
      await sendMsg({ type: "LEAVE_NOW", meetingId });
    } else if (action === "delete") {
      if (editingMeetingId === meetingId) exitEditMode();
      await sendMsg({ type: "DELETE_MEETING", meetingId });
    }
    await renderState();
  });

  setInterval(renderState, 3000);
});
