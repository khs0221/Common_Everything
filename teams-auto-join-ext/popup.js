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
  weekly: "매주"
};

let currentJoinMode = "id";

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

async function sendMsg(msg) {
  return new Promise((resolve) => {
    chrome.runtime.sendMessage(msg, (res) => resolve(res || {}));
  });
}

async function renderState() {
  const state = await sendMsg({ type: "GET_STATE" });
  const meetings = state.meetings || [];
  const logs = state.logs || [];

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
        const recLabel = RECURRENCE_LABELS[m.recurrence] || m.recurrence;
        const startDisp = (m.startTime || "").replace("T", " ");
        const endDisp = m.endTime ? ` ~ ${m.endTime.replace("T", " ")}` : " (수동 퇴장)";
        const target =
          m.joinMode === "id"
            ? `회의 ID: ${m.meetingCode}${m.passcode ? " · 암호 입력됨" : ""}`
            : m.url;
        const mediaDisp = `카메라 ${m.cameraOn ? "ON" : "OFF"} · 마이크 ${m.micOn ? "ON" : "OFF"}`;
        const canJoin = ["scheduled", "failed", "completed"].includes(m.status);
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
          `<div class="log-row"><span style="color:#64748b">[${escapeHtml(l.time.slice(11))}]</span> <span class="log-${escapeHtml(l.level)}">[${escapeHtml(l.level)}]</span> ${escapeHtml(l.message)}</div>`
      )
      .join("");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  setStartOffset(10);
  renderState();

  document.getElementById("tabId").addEventListener("click", () => setJoinMode("id"));
  document.getElementById("tabUrl").addEventListener("click", () => setJoinMode("url"));
  document.getElementById("btnNextHour").addEventListener("click", setNextHour);
  document.getElementById("btnClearEnd").addEventListener("click", () => {
    document.getElementById("endTime").value = "";
  });
  document.getElementById("btnRefresh").addEventListener("click", renderState);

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

    await sendMsg({
      type: "ADD_MEETING",
      payload: {
        title: document.getElementById("title").value,
        joinMode: currentJoinMode,
        meetingCode: currentJoinMode === "id" ? document.getElementById("meetingCode").value : "",
        passcode: currentJoinMode === "id" ? document.getElementById("passcode").value : "",
        url: currentJoinMode === "url" ? document.getElementById("url").value : "",
        cameraOn: document.getElementById("cameraMode").value === "on",
        micOn: document.getElementById("micMode").value === "on",
        startTime,
        endTime,
        joinEarlyMinutes: Number(document.getElementById("joinEarly").value),
        recurrence: document.getElementById("recurrence").value
      }
    });

    document.getElementById("title").value = "";
    document.getElementById("meetingCode").value = "";
    document.getElementById("passcode").value = "";
    document.getElementById("url").value = "";
    document.getElementById("endTime").value = "";
    await renderState();
  });

  document.getElementById("meetingList").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-action]");
    if (!btn) return;
    const action = btn.dataset.action;
    const meetingId = btn.dataset.id;

    if (action === "join") {
      await sendMsg({ type: "JOIN_NOW", meetingId });
    } else if (action === "leave") {
      await sendMsg({ type: "LEAVE_NOW", meetingId });
    } else if (action === "delete") {
      await sendMsg({ type: "DELETE_MEETING", meetingId });
    }
    await renderState();
  });

  setInterval(renderState, 3000);
});
