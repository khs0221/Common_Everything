const TEAMS_APP_URL = "https://teams.cloud.microsoft/";
const NATIVE_HOST_NAME = "com.teamsautojoin.power";
const AUTO_JOIN_TTL_MS = 8 * 60 * 1000; // 8 minutes window for auto-join + retries
const MAX_JOIN_RETRIES = 2;
const JOIN_RETRY_DELAY_MS = 5000;
const NATIVE_REQUEST_TIMEOUT_MS = 5000;
const NATIVE_RECONNECT_BASE_MS = 1000;
const NATIVE_RECONNECT_MAX_MS = 30000;
const NATIVE_QUEUE_MAX = 50;
const ACTIVE_SPEAKER_FRAME_TTL_MS = 15000;

let speakerNativeErrorLogged = false;
let nativePort = null;
let nativeReconnectTimer = null;
let nativeReconnectAttempts = 0;
let nativeHasConnectedOnce = false;
let nativeNextReqId = 1;
const pendingNativeRequests = new Map();
const nativeMessageQueue = [];
let activeSpeakerSource = null; // { tabId, frameId, updatedAt }

function clearPendingNativeRequests(errorMessage) {
  for (const [reqId, entry] of pendingNativeRequests.entries()) {
    clearTimeout(entry.timer);
    pendingNativeRequests.delete(reqId);
    entry.resolve({ ok: false, error: errorMessage });
  }
}

function flushNativeQueue() {
  if (!nativePort) return;
  while (nativeMessageQueue.length > 0 && nativePort) {
    const item = nativeMessageQueue.shift();
    try {
      nativePort.postMessage(item.message);
    } catch (err) {
      const pending = pendingNativeRequests.get(item.reqId);
      if (pending) {
        clearTimeout(pending.timer);
        pendingNativeRequests.delete(item.reqId);
        pending.resolve({ ok: false, error: err?.message || String(err) });
      }
    }
  }
}

function scheduleNativeReconnect() {
  if (nativeReconnectTimer) return;
  const delay = Math.min(
    NATIVE_RECONNECT_MAX_MS,
    NATIVE_RECONNECT_BASE_MS * Math.pow(2, nativeReconnectAttempts)
  );
  nativeReconnectAttempts += 1;
  nativeReconnectTimer = setTimeout(() => {
    nativeReconnectTimer = null;
    ensureNativePort();
  }, delay);
}

function ensureNativePort() {
  if (nativePort) return nativePort;
  try {
    const port = chrome.runtime.connectNative(NATIVE_HOST_NAME);
    nativePort = port;

    port.onMessage.addListener((response) => {
      nativeHasConnectedOnce = true;
      nativeReconnectAttempts = 0;
      speakerNativeErrorLogged = false;

      if (response && typeof response.reqId === "number") {
        const pending = pendingNativeRequests.get(response.reqId);
        if (pending) {
          clearTimeout(pending.timer);
          pendingNativeRequests.delete(response.reqId);
          pending.resolve(response);
        }
        return;
      }

      // Fallback FIFO resolution if host response lacks reqId
      const firstKey = pendingNativeRequests.keys().next().value;
      if (firstKey !== undefined) {
        const pending = pendingNativeRequests.get(firstKey);
        clearTimeout(pending.timer);
        pendingNativeRequests.delete(firstKey);
        pending.resolve(response || { ok: false, error: "empty_response" });
      }
    });

    port.onDisconnect.addListener(() => {
      const disconnectErr =
        chrome.runtime.lastError?.message || "native_host_disconnected";
      if (nativePort === port) {
        nativePort = null;
      }
      clearPendingNativeRequests(disconnectErr);

      if (!speakerNativeErrorLogged) {
        speakerNativeErrorLogged = true;
        console.warn("[TeamsAutoJoin] Native host disconnected:", disconnectErr);
      }

      if (nativeHasConnectedOnce || nativeMessageQueue.length > 0) {
        scheduleNativeReconnect();
      }
    });

    flushNativeQueue();
    return nativePort;
  } catch (err) {
    nativePort = null;
    if (!speakerNativeErrorLogged) {
      speakerNativeErrorLogged = true;
      console.warn(
        "[TeamsAutoJoin] Failed to connect native host:",
        err?.message || String(err)
      );
    }
    return null;
  }
}

function sendNativePowerCommand(payload) {
  return new Promise((resolve) => {
    const reqId = nativeNextReqId++;
    const message = { ...payload, reqId };

    const timer = setTimeout(() => {
      pendingNativeRequests.delete(reqId);
      resolve({ ok: false, error: "native_request_timeout" });
    }, NATIVE_REQUEST_TIMEOUT_MS);

    pendingNativeRequests.set(reqId, { resolve, timer });

    const port = ensureNativePort();
    if (!port) {
      if (payload.action === "log_speaker") {
        if (nativeMessageQueue.length >= NATIVE_QUEUE_MAX) {
          const dropped = nativeMessageQueue.shift();
          const droppedPending = pendingNativeRequests.get(dropped.reqId);
          if (droppedPending) {
            clearTimeout(droppedPending.timer);
            pendingNativeRequests.delete(dropped.reqId);
            droppedPending.resolve({ ok: false, error: "native_queue_overflow" });
          }
        }
        nativeMessageQueue.push({ reqId, message });
        scheduleNativeReconnect();
        return;
      }
      clearTimeout(timer);
      pendingNativeRequests.delete(reqId);
      resolve({ ok: false, error: "native_host_unavailable" });
      return;
    }

    try {
      port.postMessage(message);
    } catch (err) {
      clearTimeout(timer);
      pendingNativeRequests.delete(reqId);
      nativePort = null;
      scheduleNativeReconnect();
      resolve({ ok: false, error: err?.message || String(err) });
    }
  });
}

function nowStr() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function toLocalIsoMinute(date) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

async function getStore() {
  const data = await chrome.storage.local.get([
    "meetings",
    "logs",
    "activeAutoJoin",
    "shutdownScheduledUntil",
    "speakerLogStatus"
  ]);
  return {
    meetings: Array.isArray(data.meetings) ? data.meetings : [],
    logs: Array.isArray(data.logs) ? data.logs : [],
    activeAutoJoin: data.activeAutoJoin || null,
    shutdownScheduledUntil: data.shutdownScheduledUntil || 0,
    speakerLogStatus: data.speakerLogStatus || null
  };
}

async function addLog(level, message) {
  const { logs } = await getStore();
  logs.unshift({ time: nowStr(), level, message });
  if (logs.length > 80) logs.length = 80;
  await chrome.storage.local.set({ logs });
}

async function syncKeepAwake(meetings) {
  const isJoining = meetings.some((m) => m.status === "joining");
  const hasActive = meetings.some((m) =>
    ["scheduled", "joining", "joined"].includes(m.status)
  );
  try {
    if (isJoining) {
      chrome.power.requestKeepAwake("display");
    } else if (hasActive) {
      chrome.power.requestKeepAwake("system");
    } else {
      chrome.power.releaseKeepAwake();
    }
  } catch (_) {}
}

async function saveMeetings(meetings) {
  await chrome.storage.local.set({ meetings });
  await syncKeepAwake(meetings);
}

async function scheduleAlarmsForMeeting(meeting) {
  await chrome.alarms.clear(`join_${meeting.id}`);
  await chrome.alarms.clear(`leave_${meeting.id}`);
  await chrome.alarms.clear(`retry_${meeting.id}`);

  if (meeting.status === "scheduled") {
    const startMs = new Date(meeting.startTime).getTime();
    const earlyMs = (Number(meeting.joinEarlyMinutes) || 0) * 60 * 1000;
    const triggerMs = startMs - earlyMs;
    const now = Date.now();
    if (!Number.isNaN(triggerMs)) {
      chrome.alarms.create(`join_${meeting.id}`, {
        when: Math.max(triggerMs, now + 1500)
      });
    }
  }

  if (meeting.endTime && ["scheduled", "joining", "joined"].includes(meeting.status)) {
    const endMs = new Date(meeting.endTime).getTime();
    if (!Number.isNaN(endMs) && endMs > Date.now()) {
      chrome.alarms.create(`leave_${meeting.id}`, { when: endMs });
    }
  }
}

async function rebuildAllAlarms() {
  const { meetings } = await getStore();
  await chrome.alarms.clearAll();
  for (const m of meetings) {
    if (["scheduled", "joining", "joined"].includes(m.status)) {
      await scheduleAlarmsForMeeting(m);
    }
  }
  await syncKeepAwake(meetings);
}

function buildNextRecurrence(meeting) {
  if (!meeting.recurrence || meeting.recurrence === "none") return null;
  const start = new Date(meeting.startTime);
  if (Number.isNaN(start.getTime())) return null;

  let addDays = 0;
  if (meeting.recurrence === "daily") {
    addDays = 1;
  } else if (meeting.recurrence === "weekly") {
    addDays = 7;
  } else if (meeting.recurrence === "weekdays") {
    const day = start.getDay(); // 0=Sun, 5=Fri, 6=Sat
    addDays = day === 5 ? 3 : day === 6 ? 2 : 1;
  } else if (meeting.recurrence === "custom_days") {
    const days = Array.isArray(meeting.recurrenceDays)
      ? meeting.recurrenceDays.map(Number).filter((d) => d >= 0 && d <= 6)
      : [];
    if (days.length === 0) return null;
    for (let offset = 1; offset <= 7; offset += 1) {
      const candidateDay = (start.getDay() + offset) % 7;
      if (days.includes(candidateDay)) {
        addDays = offset;
        break;
      }
    }
    if (addDays === 0) return null;
  } else {
    return null;
  }

  const nextStart = new Date(start.getTime() + addDays * 86400000);
  let nextEnd = null;
  if (meeting.endTime) {
    const end = new Date(meeting.endTime);
    if (!Number.isNaN(end.getTime())) {
      nextEnd = toLocalIsoMinute(new Date(end.getTime() + addDays * 86400000));
    }
  }

  return {
    id: `${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    title: meeting.title,
    joinMode: meeting.joinMode,
    meetingCode: meeting.meetingCode || "",
    passcode: meeting.passcode || "",
    url: meeting.url || "",
    cameraOn: Boolean(meeting.cameraOn),
    micOn: Boolean(meeting.micOn),
    shutdownOnLeave: Boolean(meeting.shutdownOnLeave),
    startTime: toLocalIsoMinute(nextStart),
    endTime: nextEnd,
    joinEarlyMinutes: meeting.joinEarlyMinutes,
    recurrence: meeting.recurrence,
    recurrenceDays: Array.isArray(meeting.recurrenceDays) ? meeting.recurrenceDays : [],
    status: "scheduled",
    statusMessage: "반복 회의 자동 예약됨",
    tabId: null,
    reusedTab: false,
    createdAt: nowStr()
  };
}

async function findExistingTeamsTab() {
  const tabs = await chrome.tabs.query({
    url: [
      "https://teams.cloud.microsoft/*",
      "https://teams.microsoft.com/*",
      "https://teams.live.com/*"
    ]
  });
  if (tabs.length === 0) return null;

  // Prefer teams.cloud.microsoft and active/last-focused window tabs
  let lastFocusedWinId = null;
  try {
    const win = await chrome.windows.getLastFocused();
    lastFocusedWinId = win ? win.id : null;
  } catch (_) {}

  tabs.sort((a, b) => {
    const score = (t) => {
      let s = 0;
      if ((t.url || "").includes("teams.cloud.microsoft")) s += 10;
      if (t.windowId === lastFocusedWinId) s += 5;
      if (t.active) s += 2;
      return s;
    };
    return score(b) - score(a);
  });
  return tabs[0];
}

async function bringTabToFront(tab) {
  if (!tab || !tab.id) return;
  try {
    await chrome.tabs.update(tab.id, { active: true, autoDiscardable: false });
  } catch (_) {
    try {
      await chrome.tabs.update(tab.id, { active: true });
    } catch (_) {}
  }
  if (tab.windowId) {
    try {
      const win = await chrome.windows.get(tab.windowId);
      if (win && win.state === "minimized") {
        await chrome.windows.update(tab.windowId, { state: "normal", focused: true });
      } else {
        await chrome.windows.update(tab.windowId, { focused: true });
      }
    } catch (_) {
      chrome.windows.update(tab.windowId, { focused: true }).catch(() => {});
    }
  }
}

async function startAutoJoinInTab(tabId) {
  try {
    await chrome.tabs.sendMessage(tabId, { type: "START_AUTO_JOIN" });
  } catch (_) {
    // Content script wasn't loaded yet (e.g., tab opened before extension install/reload) -> inject directly
    try {
      await chrome.scripting.executeScript({
        target: { tabId, allFrames: true },
        files: ["content_teams.js"]
      });
    } catch (err) {
      await addLog("WARN", `기존 Teams 탭 스크립트 주입 실패: ${err.message || err}`);
    }
  }
}

async function triggerJoin(meetingId, isManual = false, retryAttempt = 0) {
  const { meetings } = await getStore();
  const idx = meetings.findIndex((m) => m.id === meetingId);
  if (idx === -1) return { ok: false, error: "회의를 찾을 수 없습니다." };

  const meeting = meetings[idx];
  meeting.status = "joining";
  meeting.retryAttempt = retryAttempt;
  if (retryAttempt > 0) {
    meeting.statusMessage = `자동 재시도 입장 중 (${retryAttempt}/${MAX_JOIN_RETRIES})...`;
  } else {
    meeting.statusMessage = isManual
      ? "수동 즉시 입장 진행 중..."
      : "예약 시간이 되어 자동 입장 중...";
  }

  if (!isManual && retryAttempt === 0) {
    const nextItem = buildNextRecurrence(meeting);
    if (nextItem) {
      meetings.push(nextItem);
      await scheduleAlarmsForMeeting(nextItem);
      await addLog("INFO", `[${meeting.title}] 다음 반복 회의 자동 예약 (${nextItem.startTime.replace("T", " ")})`);
    }
  }

  const activeAutoJoin = {
    meetingId: meeting.id,
    title: meeting.title,
    joinMode: meeting.joinMode,
    meetingCode: meeting.meetingCode || "",
    passcode: meeting.passcode || "",
    url: meeting.url || "",
    cameraOn: Boolean(meeting.cameraOn),
    micOn: Boolean(meeting.micOn),
    idSubmitted: false,
    attempt: retryAttempt,
    expiresAt: Date.now() + AUTO_JOIN_TTL_MS
  };

  await chrome.storage.local.set({ activeAutoJoin });

  let tab = null;
  let reusedTab = false;

  if (meeting.joinMode === "id") {
    const existing = retryAttempt < 2 ? await findExistingTeamsTab() : null;
    if (existing && retryAttempt === 0 && !existing.discarded) {
      tab = existing;
      reusedTab = true;
      await bringTabToFront(existing);
      await startAutoJoinInTab(existing.id);
      await addLog("INFO", `[${meeting.title}] 열려 있는 Teams 탭에서 'ID로 참가' 시작 (${meeting.meetingCode})`);
    } else if (existing && (retryAttempt === 1 || existing.discarded)) {
      reusedTab = true;
      await bringTabToFront(existing);
      if ((existing.url || "") === TEAMS_APP_URL) {
        await chrome.tabs.reload(existing.id, { bypassCache: true });
        tab = existing;
      } else {
        tab = await chrome.tabs.update(existing.id, { url: TEAMS_APP_URL, active: true });
      }
      await addLog(
        "INFO",
        `[${meeting.title}] ${retryAttempt > 0 ? `[재시도 ${retryAttempt}/${MAX_JOIN_RETRIES}] ` : ""}Teams 탭을 새로고침하여 'ID로 참가' 재시작`
      );
    } else {
      tab = await chrome.tabs.create({ url: TEAMS_APP_URL, active: true });
      await bringTabToFront(tab);
      await addLog(
        "INFO",
        `[${meeting.title}] ${retryAttempt > 0 ? `[재시도 ${retryAttempt}/${MAX_JOIN_RETRIES}] ` : ""}새 Teams(${TEAMS_APP_URL}) 탭을 열어 'ID로 참가' 시작`
      );
    }
  } else {
    if (retryAttempt > 0 && meeting.tabId && !meeting.reusedTab) {
      chrome.tabs.remove(meeting.tabId).catch(() => {});
    }
    tab = await chrome.tabs.create({ url: meeting.url, active: true });
    await bringTabToFront(tab);
    await addLog(
      "INFO",
      `[${meeting.title}] ${retryAttempt > 0 ? `[재시도 ${retryAttempt}/${MAX_JOIN_RETRIES}] ` : ""}회의 링크 입장 탭 오픈`
    );
  }

  meeting.tabId = tab ? tab.id : null;
  meeting.reusedTab = reusedTab;
  await saveMeetings(meetings);
  await scheduleAlarmsForMeeting(meeting);

  return { ok: true };
}

async function triggerLeave(meetingId, reason = "회의에서 퇴장했습니다.") {
  const { meetings } = await getStore();
  const meeting = meetings.find((m) => m.id === meetingId);
  if (!meeting) return { ok: false, error: "회의를 찾을 수 없습니다." };

  const tabId = meeting.tabId;
  const reusedTab = Boolean(meeting.reusedTab);
  meeting.status = "completed";
  meeting.statusMessage = reason;
  meeting.tabId = null;

  await chrome.alarms.clear(`leave_${meeting.id}`);
  await chrome.alarms.clear(`retry_${meeting.id}`);
  await saveMeetings(meetings);

  if (tabId) {
    try {
      await chrome.tabs.sendMessage(tabId, { type: "LEAVE_MEETING" });
    } catch (_) {}
    if (!reusedTab) {
      setTimeout(() => {
        chrome.tabs.remove(tabId).catch(() => {});
      }, 1200);
    }
  }

  await addLog("INFO", `[${meeting.title}] ${reason}`);

  if (meeting.shutdownOnLeave) {
    const res = await sendNativePowerCommand({ action: "shutdown", delay: 60 });
    if (res.ok) {
      await chrome.storage.local.set({ shutdownScheduledUntil: Date.now() + 60000 });
      await addLog("INFO", `[${meeting.title}] 60초 후 PC 자동 종료가 예약되었습니다. (취소 가능)`);
    } else {
      await addLog("WARN", `[${meeting.title}] PC 자동 종료 실행 실패 (연동 필요): ${res.error || "unknown"}`);
    }
  }
  return { ok: true };
}

// ------------------------------------------------------------------
// Chrome Event Listeners
// ------------------------------------------------------------------

chrome.runtime.onInstalled.addListener(() => {
  rebuildAllAlarms();
  addLog("INFO", "Teams 자동 회의 참석 확장프로그램이 준비되었습니다.");
});

chrome.runtime.onStartup.addListener(() => {
  rebuildAllAlarms();
});

chrome.alarms.onAlarm.addListener(async (alarm) => {
  if (alarm.name.startsWith("join_")) {
    const meetingId = alarm.name.slice(5);
    const { meetings } = await getStore();
    const meeting = meetings.find((m) => m.id === meetingId);
    if (meeting && meeting.status === "scheduled") {
      await triggerJoin(meetingId, false, 0);
    }
  } else if (alarm.name.startsWith("retry_")) {
    const meetingId = alarm.name.slice(6);
    const { meetings } = await getStore();
    const meeting = meetings.find((m) => m.id === meetingId);
    if (meeting && meeting.status === "joining") {
      const nextAttempt = Number(meeting.retryAttempt || 1);
      await triggerJoin(meetingId, false, nextAttempt);
    }
  } else if (alarm.name.startsWith("leave_")) {
    const meetingId = alarm.name.slice(6);
    const { meetings, activeAutoJoin } = await getStore();
    const meeting = meetings.find((m) => m.id === meetingId);
    if (meeting && meeting.status === "joined") {
      await triggerLeave(meetingId, "예정 종료 시간이 되어 자동 퇴장했습니다.");
    } else if (meeting && meeting.status === "joining") {
      await chrome.alarms.clear(`leave_${meeting.id}`);
      await chrome.alarms.clear(`retry_${meeting.id}`);
      meeting.status = "failed";
      meeting.statusMessage = "입장 완료 전 예정 종료 시각에 도달해 자동 입장을 중단했습니다.";
      if (meeting.tabId && !meeting.reusedTab) {
        chrome.tabs.remove(meeting.tabId).catch(() => {});
      }
      meeting.tabId = null;
      await saveMeetings(meetings);
      if (activeAutoJoin && activeAutoJoin.meetingId === meeting.id) {
        await chrome.storage.local.remove("activeAutoJoin");
      }
      await addLog("WARN", `[${meeting.title}] ${meeting.statusMessage}`);
    }
  }
});

chrome.tabs.onRemoved.addListener(async (closedTabId) => {
  if (activeSpeakerSource && activeSpeakerSource.tabId === closedTabId) {
    activeSpeakerSource = null;
  }
  const { meetings } = await getStore();
  let changed = false;
  for (const m of meetings) {
    if (m.tabId === closedTabId && m.status === "joined") {
      m.status = "completed";
      m.statusMessage = "회의 탭이 닫혀 종료되었습니다.";
      m.tabId = null;
      changed = true;
      await chrome.alarms.clear(`leave_${m.id}`);
      await addLog("INFO", `[${m.title}] 회의 탭 닫힘 감지`);
    }
  }
  if (changed) {
    await saveMeetings(meetings);
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  (async () => {
    if (msg.type === "GET_STATE") {
      const state = await getStore();
      const hasActive = state.meetings.some((m) =>
        ["scheduled", "joining", "joined"].includes(m.status)
      );
      sendResponse({ ...state, keepAwake: hasActive });
      return;
    }

    if (msg.type === "PING_NATIVE_HOST") {
      const res = await sendNativePowerCommand({ action: "ping" });
      sendResponse(res);
      return;
    }

    if (msg.type === "RUN_SPEAKER_DIAG") {
      try {
        const tabs = await chrome.tabs.query({
          url: [
            "https://teams.cloud.microsoft/*",
            "https://teams.microsoft.com/*",
            "https://teams.live.com/*"
          ]
        });
        if (!tabs || tabs.length === 0) {
          await addLog("WARN", "화자 점검: 열린 웹 Teams 탭이 없습니다.");
          sendResponse({ ok: false, error: "no_teams_tab" });
          return;
        }
        let reported = 0;
        for (const tab of tabs) {
          if (!tab.id) continue;
          try {
            const diag = await chrome.tabs.sendMessage(tab.id, { type: "DIAGNOSE_SPEAKER_DOM" });
            if (diag && diag.ok) {
              reported += 1;
              const spkTxt = diag.speakers && diag.speakers.length > 0 ? diag.speakers.join(", ") : "없음";
              await addLog(
                "INFO",
                `화자 점검(탭#${tab.id}): 통화=${diag.inCall ? "참여중" : "아님"}, vdi=${diag.vdiNodes}, outline=${diag.outlineNodes}, tiles=${diag.tiles}, 감지=[${spkTxt}]`
              );
            }
          } catch (_) {
            await addLog("WARN", `화자 점검(탭#${tab.id}): 스크립트 응답 없음 — 해당 Teams 탭을 F5로 새로고침하세요.`);
          }
        }
        sendResponse({ ok: reported > 0 });
      } catch (err) {
        await addLog("WARN", `화자 점검 오류: ${err?.message || String(err)}`);
        sendResponse({ ok: false, error: String(err) });
      }
      return;
    }

    if (msg.type === "CANCEL_SHUTDOWN") {
      const res = await sendNativePowerCommand({ action: "cancel_shutdown" });
      await chrome.storage.local.set({ shutdownScheduledUntil: 0 });
      if (res.ok) {
        await addLog("INFO", "예약된 PC 종료를 취소했습니다.");
      }
      sendResponse(res);
      return;
    }

    if (msg.type === "ADD_MEETING") {
      const { meetings } = await getStore();
      const item = {
        id: `${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
        title: msg.payload.title.trim(),
        joinMode: msg.payload.joinMode || "id",
        meetingCode: (msg.payload.meetingCode || "").trim(),
        passcode: (msg.payload.passcode || "").trim(),
        url: (msg.payload.url || "").trim(),
        cameraOn: Boolean(msg.payload.cameraOn),
        micOn: Boolean(msg.payload.micOn),
        shutdownOnLeave: Boolean(msg.payload.shutdownOnLeave),
        startTime: msg.payload.startTime,
        endTime: msg.payload.endTime || null,
        joinEarlyMinutes: Number(msg.payload.joinEarlyMinutes ?? 1),
        recurrence: msg.payload.recurrence || "none",
        recurrenceDays: Array.isArray(msg.payload.recurrenceDays) ? msg.payload.recurrenceDays : [],
        status: "scheduled",
        statusMessage: "예약됨",
        tabId: null,
        reusedTab: false,
        createdAt: nowStr()
      };
      meetings.push(item);
      await saveMeetings(meetings);
      await scheduleAlarmsForMeeting(item);
      await addLog("INFO", `회의 예약 등록: [${item.title}] (${item.startTime.replace("T", " ")})`);
      sendResponse({ ok: true, meeting: item });
      return;
    }

    if (msg.type === "UPDATE_MEETING") {
      const { meetings } = await getStore();
      const target = meetings.find((m) => m.id === msg.meetingId);
      if (!target) {
        sendResponse({ ok: false, error: "수정할 회의를 찾을 수 없습니다." });
        return;
      }
      target.title = msg.payload.title.trim();
      target.joinMode = msg.payload.joinMode || "id";
      target.meetingCode = (msg.payload.meetingCode || "").trim();
      target.passcode = (msg.payload.passcode || "").trim();
      target.url = (msg.payload.url || "").trim();
      target.cameraOn = Boolean(msg.payload.cameraOn);
      target.micOn = Boolean(msg.payload.micOn);
      target.shutdownOnLeave = Boolean(msg.payload.shutdownOnLeave);
      target.startTime = msg.payload.startTime;
      target.endTime = msg.payload.endTime || null;
      target.joinEarlyMinutes = Number(msg.payload.joinEarlyMinutes ?? 1);
      target.recurrence = msg.payload.recurrence || "none";
      target.recurrenceDays = Array.isArray(msg.payload.recurrenceDays) ? msg.payload.recurrenceDays : [];
      target.status = "scheduled";
      target.statusMessage = "예약 수정됨";

      await saveMeetings(meetings);
      await scheduleAlarmsForMeeting(target);
      await addLog("INFO", `회의 예약 수정: [${target.title}] (${target.startTime.replace("T", " ")})`);
      sendResponse({ ok: true, meeting: target });
      return;
    }

    if (msg.type === "DELETE_MEETING") {
      const { meetings } = await getStore();
      const target = meetings.find((m) => m.id === msg.meetingId);
      if (target) {
        await chrome.alarms.clear(`join_${target.id}`);
        await chrome.alarms.clear(`leave_${target.id}`);
        await chrome.alarms.clear(`retry_${target.id}`);
        if (target.tabId && !target.reusedTab && ["joining", "joined"].includes(target.status)) {
          chrome.tabs.remove(target.tabId).catch(() => {});
        }
        await addLog("INFO", `회의 예약 삭제: [${target.title}]`);
      }
      const next = meetings.filter((m) => m.id !== msg.meetingId);
      await saveMeetings(next);
      sendResponse({ ok: true });
      return;
    }

    if (msg.type === "JOIN_NOW") {
      const res = await triggerJoin(msg.meetingId, true, 0);
      sendResponse(res);
      return;
    }

    if (msg.type === "LEAVE_NOW") {
      const res = await triggerLeave(msg.meetingId, "사용자가 퇴장 버튼을 눌렀습니다.");
      sendResponse(res);
      return;
    }

    if (msg.type === "CONTENT_LOG") {
      await addLog(msg.level || "INFO", msg.message);
      sendResponse({ ok: true });
      return;
    }

    if (msg.type === "SPEAKER_EVENT") {
      const speakers = Array.isArray(msg.speakers) ? msg.speakers : [];
      const tabId = sender?.tab?.id ?? null;
      const frameId = typeof sender?.frameId === "number" ? sender.frameId : null;
      const now = Date.now();

      if (tabId !== null && frameId !== null) {
        const isSameFrame =
          activeSpeakerSource &&
          activeSpeakerSource.tabId === tabId &&
          activeSpeakerSource.frameId === frameId;
        const isActiveSourceFresh =
          activeSpeakerSource &&
          now - activeSpeakerSource.updatedAt < ACTIVE_SPEAKER_FRAME_TTL_MS;

        if (speakers.length > 0) {
          activeSpeakerSource = { tabId, frameId, updatedAt: now };
        } else if (isSameFrame) {
          activeSpeakerSource.updatedAt = now;
        } else if (isActiveSourceFresh) {
          sendResponse({ ok: true, ignored: true });
          return;
        }
      }

      try {
        const res = await sendNativePowerCommand({
          action: "log_speaker",
          ts_ms: typeof msg.ts_ms === "number" ? msg.ts_ms : now,
          speakers,
          meeting_title: typeof msg.meeting_title === "string" ? msg.meeting_title : ""
        });
        const prev = (await chrome.storage.local.get("speakerLogStatus")).speakerLogStatus || {};
        if (!res.ok) {
          const rawErr = res.error || "unknown";
          const friendly =
            rawErr === "unknown_action"
              ? "호스트 구버전(install_host.ps1 재실행 필요)"
              : rawErr;
          await chrome.storage.local.set({
            speakerLogStatus: {
              ...prev,
              lastError: friendly,
              lastErrorAt: now
            }
          });
          if (!speakerNativeErrorLogged) {
            speakerNativeErrorLogged = true;
            console.warn("[TeamsAutoJoin] Active speaker native logging unavailable:", rawErr);
            await addLog("WARN", `화자 로그 기록 실패: ${friendly}`);
          }
        } else {
          speakerNativeErrorLogged = false;
          await chrome.storage.local.set({
            speakerLogStatus: {
              count: Number(prev.count || 0) + 1,
              lastSpeakers: speakers,
              lastAt: now,
              lastError: null
            }
          });
        }
      } catch (err) {
        const errMsg = err?.message || String(err);
        if (!speakerNativeErrorLogged) {
          speakerNativeErrorLogged = true;
          console.warn("[TeamsAutoJoin] Active speaker native logging failed:", errMsg);
          await addLog("WARN", `화자 로그 기록 예외: ${errMsg}`);
        }
      }
      sendResponse({ ok: true });
      return;
    }

    if (msg.type === "JOIN_SUCCESS") {
      const { meetings } = await getStore();
      const meeting = meetings.find((m) => m.id === msg.meetingId);
      if (meeting) {
        await chrome.alarms.clear(`retry_${meeting.id}`);
        meeting.status = "joined";
        meeting.retryAttempt = 0;
        const mediaText = `카메라 ${meeting.cameraOn ? "ON" : "OFF"} · 마이크 ${meeting.micOn ? "ON" : "OFF"}`;
        meeting.statusMessage = meeting.endTime
          ? `회의 입장 완료 (${mediaText}) · ${meeting.endTime.slice(11)} 자동 퇴장`
          : `회의 입장 완료 (${mediaText})`;
        if (sender.tab && sender.tab.id) {
          meeting.tabId = sender.tab.id;
        }
        await saveMeetings(meetings);
        await addLog("INFO", `[${meeting.title}] ${meeting.statusMessage}`);
      }
      await chrome.storage.local.remove("activeAutoJoin");
      sendResponse({ ok: true });
      return;
    }

    if (msg.type === "JOIN_FAILED") {
      const { meetings, activeAutoJoin } = await getStore();
      const meeting = meetings.find((m) => m.id === msg.meetingId);
      if (!meeting || meeting.status !== "joining") {
        sendResponse({ ok: true, ignored: true });
        return;
      }
      const msgAttempt = Number(msg.attempt ?? 0);
      const curAttempt = activeAutoJoin && activeAutoJoin.meetingId === msg.meetingId
        ? Number(activeAutoJoin.attempt ?? 0)
        : Number(meeting.retryAttempt ?? 0);
      if (activeAutoJoin && activeAutoJoin.meetingId === msg.meetingId && msgAttempt !== curAttempt) {
        sendResponse({ ok: true, ignored: true });
        return;
      }

      const reason = msg.error || "입장 실패";
      if (!msg.fatal && curAttempt < MAX_JOIN_RETRIES) {
        const nextAttempt = curAttempt + 1;
        meeting.retryAttempt = nextAttempt;
        meeting.statusMessage = `입장 재시도 대기 중 (${nextAttempt}/${MAX_JOIN_RETRIES})...`;
        await chrome.storage.local.remove("activeAutoJoin");
        await saveMeetings(meetings);
        await chrome.alarms.create(`retry_${meeting.id}`, {
          when: Date.now() + JOIN_RETRY_DELAY_MS
        });
        await addLog(
          "WARN",
          `[${meeting.title}] ${curAttempt + 1}차 시도 실패(${reason}) → ${Math.round(JOIN_RETRY_DELAY_MS / 1000)}초 후 자동 재시도 (${nextAttempt}/${MAX_JOIN_RETRIES})`
        );
        sendResponse({ ok: true, retrying: true });
        return;
      }

      await chrome.alarms.clear(`retry_${meeting.id}`);
      meeting.status = "failed";
      meeting.statusMessage = reason;
      await saveMeetings(meetings);
      await addLog("ERROR", `[${meeting.title}] 입장 실패: ${meeting.statusMessage}`);
      await chrome.storage.local.remove("activeAutoJoin");
      sendResponse({ ok: true });
      return;
    }

    sendResponse({ ok: false });
  })();
  return true;
});
