(() => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let isRunning = false;

  function isVisible(el) {
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    if (
      rect.width > 0 &&
      rect.height > 0 &&
      style.visibility !== "hidden" &&
      style.display !== "none" &&
      style.opacity !== "0"
    ) {
      return true;
    }
    // Fluent UI checkbox switches often hide the native <input> with opacity:0 inside a visible wrapper
    if (el.tagName === "INPUT" && (el.type === "checkbox" || el.getAttribute("role") === "switch") && el.parentElement) {
      const pRect = el.parentElement.getBoundingClientRect();
      const pStyle = window.getComputedStyle(el.parentElement);
      return (
        pRect.width > 0 &&
        pRect.height > 0 &&
        pStyle.visibility !== "hidden" &&
        pStyle.display !== "none"
      );
    }
    return false;
  }

  function findFirstVisible(selectors, root = document) {
    for (const sel of selectors) {
      let nodes;
      try {
        nodes = root.querySelectorAll(sel);
      } catch (_) {
        continue;
      }
      for (const el of nodes) {
        if (isVisible(el)) return el;
      }
    }
    return null;
  }

  function findClickableByText(keywords, root = document, selector = 'button, a, [role="button"], [role="menuitem"], [role="tab"]') {
    const nodes = root.querySelectorAll(selector);
    for (const el of nodes) {
      if (!isVisible(el)) continue;
      const txt = (
        (el.innerText || "") +
        " " +
        (el.getAttribute("aria-label") || "") +
        " " +
        (el.getAttribute("title") || "")
      )
        .trim()
        .toLowerCase();
      if (keywords.some((k) => txt.includes(k.toLowerCase()))) {
        return el;
      }
    }
    return null;
  }

  function setNativeInputValue(input, value) {
    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype,
      "value"
    )?.set;
    if (setter) {
      setter.call(input, value);
    } else {
      input.value = value;
    }
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function log(level, message) {
    chrome.runtime.sendMessage({ type: "CONTENT_LOG", level, message }).catch(() => {});
  }

  function detectMediaIsOn(el) {
    const ariaChecked = (el.getAttribute("aria-checked") || "").toLowerCase();
    const ariaPressed = (el.getAttribute("aria-pressed") || "").toLowerCase();
    const textHint = (
      (el.getAttribute("title") || "") +
      " " +
      (el.getAttribute("aria-label") || "")
    ).toLowerCase();

    // Explicit action labels take precedence (action text describes what clicking WILL do)
    if (
      textHint.includes("음소거 해제") ||
      textHint.includes("unmute") ||
      textHint.includes("켜기") ||
      textHint.includes("turn camera on") ||
      textHint.includes("turn mic on") ||
      textHint.includes("turn microphone on")
    ) {
      return false; // Currently OFF
    }

    if (
      (textHint.includes("음소거") && !textHint.includes("해제")) ||
      (textHint.includes("mute") && !textHint.includes("unmute")) ||
      (textHint.includes("끄기") && !textHint.includes("켜기")) ||
      textHint.includes("turn camera off") ||
      textHint.includes("turn mic off") ||
      textHint.includes("turn microphone off")
    ) {
      return true; // Currently ON
    }

    // Fallback to switch/checkbox boolean state
    if (ariaChecked === "true" || ariaChecked === "false") {
      return ariaChecked === "true";
    }
    if (ariaPressed === "true" || ariaPressed === "false") {
      return ariaPressed === "true";
    }
    if (typeof el.checked === "boolean") {
      return el.checked;
    }
    return null;
  }

  async function setMediaToggle(selectors, desiredOn, label, title) {
    const el = findFirstVisible(selectors);
    if (!el) {
      log("WARN", `[${title}] ${label} 토글 버튼을 찾지 못했습니다.`);
      return;
    }

    const isOn = detectMediaIsOn(el);
    const targetLabel = desiredOn ? "ON" : "OFF";

    if (isOn === null) {
      log("WARN", `[${title}] ${label} 현재 상태를 판별할 수 없어 클릭을 건너뜁니다.`);
      return;
    }

    if (isOn !== desiredOn) {
      el.click();
      await sleep(350);
      // Verify toggle actually changed; if not, try clicking wrapper switch/label
      if (detectMediaIsOn(el) !== desiredOn) {
        const wrapper = el.closest('[role="switch"], label, button');
        if (wrapper && wrapper !== el) {
          wrapper.click();
          await sleep(300);
        }
      }
      log("INFO", `[${title}] ${label} ${targetLabel} 전환 완료`);
    } else {
      log("INFO", `[${title}] ${label} ${targetLabel} 상태 확인`);
    }
  }

  function tryLeaveMeeting() {
    const leaveBtn =
      findFirstVisible([
        '[data-tid="hangup-main-btn"]',
        "#hangup-button",
        'button[aria-label*="나가기"]',
        'button[aria-label*="Leave"]'
      ]) || findClickableByText(["나가기", "leave"]);
    if (leaveBtn) {
      leaveBtn.click();
    }
  }

  function findJoinByIdDialog() {
    const dialogs = document.querySelectorAll('[role="dialog"], [role="alertdialog"], .fui-DialogSurface, .fui-PopoverSurface');
    for (const dlg of dialogs) {
      if (!isVisible(dlg)) continue;
      const txt = (dlg.innerText || "").toLowerCase();
      if (
        txt.includes("id로 참가") ||
        txt.includes("회의 id") ||
        txt.includes("모임 id") ||
        txt.includes("join with an id") ||
        txt.includes("meeting id")
      ) {
        return dlg;
      }
    }
    return null;
  }

  function findMeetingIdInput(root = document) {
    return (
      findFirstVisible(
        [
          'input[placeholder*="회의 ID"]',
          'input[placeholder*="모임 ID"]',
          'input[aria-label*="회의 ID"]',
          'input[aria-label*="모임 ID"]',
          'input[placeholder*="meeting id" i]',
          'input[aria-label*="meeting id" i]',
          'input[data-tid*="meeting-id" i]',
          'input[id*="meeting" i]'
        ],
        root
      ) ||
      (root !== document ? findFirstVisible(['input[type="text"]', "input:not([type])"], root) : null)
    );
  }

  function findPasscodeInput(root = document) {
    const explicit = findFirstVisible(
      [
        'input[placeholder*="암호"]',
        'input[aria-label*="암호"]',
        'input[placeholder*="비밀번호"]',
        'input[aria-label*="비밀번호"]',
        'input[placeholder*="passcode" i]',
        'input[aria-label*="passcode" i]',
        'input[data-tid*="passcode" i]'
      ],
      root
    );
    if (explicit) return explicit;
    if (root !== document) {
      const inputs = Array.from(root.querySelectorAll('input[type="text"], input[type="password"], input:not([type])')).filter(isVisible);
      if (inputs.length >= 2) return inputs[1];
    }
    return null;
  }

  async function runJoinByIdInTeams(activeAutoJoin) {
    const title = activeAutoJoin.title || "회의";
    const cleanCode = String(activeAutoJoin.meetingCode || "").replace(/\s+/g, "");
    const passcode = String(activeAutoJoin.passcode || "").trim();

    let clickedCalendar = false;
    let clickedJoinWithId = false;
    const deadline = Date.now() + 45000;

    while (Date.now() < deadline) {
      // Check if pre-join button is already visible
      const prejoinBtn =
        findFirstVisible(['[data-tid="prejoin-join-button"]']) ||
        findClickableByText(["지금 참가", "join now"]);
      if (prejoinBtn) return true;

      // Step 3: Check if Join-by-ID modal/inputs are already open
      const dlg = findJoinByIdDialog();
      const searchRoot = dlg || document;
      const idInput = findMeetingIdInput(searchRoot);

      if (idInput) {
        idInput.focus();
        setNativeInputValue(idInput, cleanCode);
        log("INFO", `[${title}] Teams 내부 회의 ID 입력 완료`);

        if (passcode) {
          const passInput = findPasscodeInput(searchRoot);
          if (passInput) {
            passInput.focus();
            setNativeInputValue(passInput, passcode);
            log("INFO", `[${title}] Teams 내부 암호 입력 완료`);
          }
        }

        await sleep(500);

        const submitBtn =
          findFirstVisible(
            [
              '[data-tid*="join-with-id-submit"]',
              '[data-tid*="joinByIdSubmit"]',
              'button[type="submit"]'
            ],
            searchRoot
          ) ||
          findClickableByText(
            ["ID로 모임 참가", "모임 참가", "회의 참가", "join with an id", "join meeting", "참가"],
            searchRoot,
            'button, [role="button"]'
          );

        if (submitBtn && !submitBtn.disabled) {
          submitBtn.click();
          activeAutoJoin.idSubmitted = true;
          await chrome.storage.local.set({ activeAutoJoin });
          log("INFO", `[${title}] '모임 참가' 클릭 완료, 대기 화면 이동 중...`);
          await sleep(2000);
          return true;
        }
      }

      // Step 2: Look for "ID로 참가" / "Join with an ID" button on Calendar toolbar
      if (!clickedJoinWithId) {
        const joinIdBtn =
          findFirstVisible([
            '[data-tid*="join-with-id"]',
            '[data-tid*="joinWithId"]',
            '[data-tid*="join-by-id"]'
          ]) ||
          findClickableByText(["# id로 참가", "id로 참가", "id로 모임 참가", "join with an id"]);

        if (joinIdBtn) {
          clickedJoinWithId = true;
          joinIdBtn.click();
          log("INFO", `[${title}] 'ID로 참가' 버튼 클릭`);
          await sleep(1200);
          continue;
        }

        // Some Teams layouts put "ID로 참가" inside the "Meet now / 지금 모임" split dropdown
        const meetDropdown = findClickableByText(
          ["지금 모임", "meet now", "더 많은 모임 옵션", "more meeting options"],
          document,
          'button[aria-haspopup="menu"], button[aria-expanded]'
        );
        if (meetDropdown) {
          meetDropdown.click();
          await sleep(800);
          const menuItem = findClickableByText(
            ["id로 참가", "join with an id"],
            document,
            '[role="menuitem"], button'
          );
          if (menuItem) {
            clickedJoinWithId = true;
            menuItem.click();
            log("INFO", `[${title}] 드롭다운에서 'ID로 참가' 선택`);
            await sleep(1200);
            continue;
          }
        }
      }

      // Step 1: Navigate to Calendar / 일정 tab on left app bar
      if (!clickedCalendar) {
        const calBtn =
          findFirstVisible([
            '[data-tid*="app-bar-link-calendar"]',
            'button[aria-label*="일정"]',
            'button[aria-label*="캘린더"]',
            'button[aria-label*="Calendar"]'
          ]) || findClickableByText(["일정", "캘린더", "calendar"], document, 'button, a, [role="tab"]');

        if (calBtn) {
          clickedCalendar = true;
          calBtn.click();
          log("INFO", `[${title}] Teams '일정(캘린더)' 메뉴로 이동`);
          await sleep(2000);
          continue;
        }
      }

      await sleep(1000);
    }

    return false;
  }

  async function runAutoJoin() {
    if (isRunning) return;
    const { activeAutoJoin } = await chrome.storage.local.get("activeAutoJoin");
    if (!activeAutoJoin) return;
    if (Date.now() > activeAutoJoin.expiresAt) return;

    isRunning = true;
    try {
      const title = activeAutoJoin.title || "회의";

      // If joining by ID inside Teams web and not submitted yet (top frame only)
      if (window.top === window && activeAutoJoin.joinMode === "id" && !activeAutoJoin.idSubmitted) {
        const ok = await runJoinByIdInTeams(activeAutoJoin);
        if (!ok) {
          chrome.runtime.sendMessage({
            type: "JOIN_FAILED",
            meetingId: activeAutoJoin.meetingId,
            error: "Teams 일정 화면에서 'ID로 참가' 입력창을 찾지 못했습니다."
          });
          return;
        }
      }

      // Wait for pre-join screen and click Join now with mic/camera OFF
      const deadline = Date.now() + 90000;
      let clickedContinueWeb = false;

      while (Date.now() < deadline) {
        const latest = await chrome.storage.local.get("activeAutoJoin");
        if (!latest.activeAutoJoin || latest.activeAutoJoin.meetingId !== activeAutoJoin.meetingId) {
          return;
        }

        if (!clickedContinueWeb) {
          const webBtn =
            findFirstVisible(['[data-tid="joinOnWeb"]']) ||
            findClickableByText([
              "이 브라우저에서 계속",
              "브라우저에서 계속",
              "continue on this browser",
              "join on the web instead"
            ]);
          if (webBtn) {
            clickedContinueWeb = true;
            webBtn.click();
            log("INFO", `[${title}] '브라우저에서 계속' 클릭`);
            await sleep(2000);
            continue;
          }
        }

        const dismissBtn = findClickableByText([
          "오디오 또는 비디오 없이 계속",
          "continue without audio or video"
        ]);
        if (dismissBtn) {
          dismissBtn.click();
          await sleep(800);
          continue;
        }

        let joinBtn =
          findFirstVisible(['[data-tid="prejoin-join-button"]']) ||
          findClickableByText(["지금 참가", "join now"], document, 'button, [role="button"]');

        // Under Win+L lock screen Chrome may report 0x0 rects while occluded; fall back to DOM presence for explicit prejoin button
        if (!joinBtn && document.hidden) {
          const rawBtn = document.querySelector('[data-tid="prejoin-join-button"]');
          if (rawBtn) {
            const st = window.getComputedStyle(rawBtn);
            if (st.display !== "none" && st.visibility !== "hidden") {
              joinBtn = rawBtn;
            }
          }
        }

        if (joinBtn && !joinBtn.disabled) {
          await setMediaToggle(
            [
              '[data-tid="toggle-video"]',
              '[data-tid*="toggle-video"]',
              '[role="switch"][aria-label*="카메라"]',
              '[role="switch"][aria-label*="Camera" i]',
              '[role="switch"][aria-label*="비디오"]',
              '[role="switch"][aria-label*="Video" i]',
              'input[type="checkbox"][aria-label*="카메라"]',
              'input[type="checkbox"][aria-label*="Camera" i]',
              'button[aria-label*="카메라"]',
              'button[aria-label*="Camera" i]'
            ],
            Boolean(activeAutoJoin.cameraOn),
            "카메라",
            title
          );
          await setMediaToggle(
            [
              '[data-tid="toggle-mute"]',
              '[data-tid*="toggle-mute"]',
              '[data-tid*="mic-toggle"]',
              '[role="switch"][aria-label*="마이크"]',
              '[role="switch"][aria-label*="Mic" i]',
              '[role="switch"][aria-label*="음소거"]',
              '[role="switch"][aria-label*="Mute" i]',
              'input[type="checkbox"][aria-label*="마이크"]',
              'input[type="checkbox"][aria-label*="Mic" i]',
              'input[type="checkbox"][aria-label*="음소거"]',
              'button[aria-label*="마이크"]',
              'button[aria-label*="Mic" i]',
              'button[aria-label*="음소거"]',
              'button[aria-label*="Mute" i]'
            ],
            Boolean(activeAutoJoin.micOn),
            "마이크",
            title
          );

          await sleep(600);
          joinBtn.click();

          chrome.runtime.sendMessage({
            type: "JOIN_SUCCESS",
            meetingId: activeAutoJoin.meetingId
          });
          return;
        }

        await sleep(1000);
      }

      // Only report failure from top frame so sub-frames don't prematurely abort
      if (window.top === window) {
        const vis = document.visibilityState;
        const btnSample = Array.from(document.querySelectorAll("button"))
          .map((b) => (b.innerText || b.getAttribute("aria-label") || "").trim())
          .filter(Boolean)
          .slice(0, 8)
          .join(", ");
        chrome.runtime.sendMessage({
          type: "JOIN_FAILED",
          meetingId: activeAutoJoin.meetingId,
          error: `프리조인 화면('지금 참가' 버튼)이 나타나지 않았습니다. (상태: ${vis}, 버튼: ${btnSample || "없음"})`
        });
      }
    } finally {
      isRunning = false;
    }
  }

  // ------------------------------------------------------------------
  // Active Speaker Observer (Feature C: Web Teams speaker logging)
  // ------------------------------------------------------------------

  const SPEAKER_POLL_ACTIVE_MS = 400;
  const SPEAKER_POLL_IDLE_MS = 2000;
  const SPEAKER_HEARTBEAT_MS = 5000;

  const CALL_ACTIVE_SELECTORS = [
    '[data-tid="hangup-main-btn"]',
    "#hangup-button",
    'button[data-tid*="hangup"]',
    '[data-tid="call-duration"]',
    '[data-tid="calling-screen"]',
    '[data-tid="calling-stage"]',
    '[data-tid="calling-unified-bar"]',
    '[data-tid="video-gallery"]',
    '[data-tid="roster-button"]',
    'button[aria-label*="통화 끊기"]',
    'button[aria-label*="Hang up" i]',
    'button[aria-label*="나가기"]',
    'button[aria-label*="Leave" i]'
  ];

  const SPEAKER_CONTAINER_SELECTORS = [
    '[data-tid*="video-tile"]',
    '[data-tid*="participant-tile"]',
    '[data-tid*="participant-item"]',
    '[data-tid*="roster-participant"]',
    '[data-tid*="calling-participant"]',
    '[data-tid*="attendee"]',
    '[data-tid="call-participant"]',
    '[data-cid*="calling-participant"]',
    '[data-cid*="participant"]',
    '[role="menuitem"]',
    '[role="listitem"]',
    '[role="treeitem"]'
  ];

  const SPEAKER_CONTAINER_SELECTOR = SPEAKER_CONTAINER_SELECTORS.join(", ");

  const SELF_CONTAINER_SELECTOR = [
    '[data-tid="self-video"]',
    '[data-tid*="self-video" i]',
    '[data-tid*="selfVideo" i]',
    '[data-tid*="local-video" i]',
    '[data-tid*="localVideo" i]',
    '[data-tid*="me-tile" i]',
    '[data-tid*="self-tile" i]',
    '[data-cid*="self-video" i]',
    '[aria-label*="내 비디오"]',
    '[aria-label*="Myself video" i]',
    '[aria-label*="My video" i]',
    '[aria-label*="Self video" i]'
  ].join(", ");

  // Note: Do NOT exclude [role="menu"] — New Teams gallery puts participant tiles ([role="menuitem"]) inside [role="menu"]!
  const EXCLUDED_SPEAKER_ANCESTOR_SELECTOR =
    'button, [role="tooltip"], [role="dialog"], [role="alertdialog"], [role="menubar"]';

  const SPEAKER_INDICATOR_SELECTORS = [
    '[data-tid="voice-level-stream-outline"].vdi-frame-occlusion',
    ".vdi-frame-occlusion",
    '[data-tid="voice-level-stream-outline"]',
    '[data-is-speaking="true"]',
    '[data-tid*="roster-participant" i] [data-tid*="speaking" i]',
    '[data-tid*="participant-item" i] [class*="speaking" i]',
    '[data-tid*="attendee" i] [class*="speaking" i]',
    ...SPEAKER_CONTAINER_SELECTORS.flatMap((containerSel) => [
      `${containerSel}[class*="speaking" i]`,
      `${containerSel}[aria-label*="speaking" i]`,
      `${containerSel}[aria-label*="말하는 중"]`,
      `${containerSel} [class*="speaking" i]`,
      `${containerSel} [aria-label*="speaking" i]`,
      `${containerSel} [aria-label*="말하는 중"]`
    ])
  ];

  const SPEAKER_NAME_SELECTORS = [
    '[data-tid="video-tile-name"]',
    '[data-tid*="display-name"]',
    '[data-tid*="participant-name"]',
    '[data-tid*="roster-participant-name"]',
    '[data-tid="call-participant-name"]',
    '[data-tid*="avatar-name"]',
    ".fui-Persona__primaryText",
    '[class*="displayName" i]',
    '[class*="participantName" i]'
  ];

  const IGNORED_SPEAKER_LABELS = new Set([
    "speaking",
    "말하는 중",
    "음소거",
    "음소거됨",
    "음소거 해제됨",
    "mute",
    "muted",
    "unmute",
    "unmuted",
    "나가기",
    "leave",
    "더 보기",
    "more",
    "participants",
    "참가자",
    "나",
    "본인",
    "you",
    "me"
  ]);

  const SELF_MARKER_REGEX = /(?:\((?:나|본인|you|me)\)|\b(?:myself|my|self)\s+video\b|내\s*비디오)/i;

  // Comma-separated accessibility metadata tokens Teams appends/prepends to tile aria-labels
  const TILE_META_PART_REGEX = /^(?:has\s+control\b|context\s+menu\b|has\s+context\s+menu\b|bad\s+network\b|poor\s+network\b|network\s+connection\b|muted|unmuted|hand\s+raised|pinned|spotlight(?:ed)?|presenting|presenter|organizer|attendee|verified|unverified|guest|external|speaking|is\s+speaking|currently\s+speaking|video\s+(?:on|off)|camera\s+(?:on|off)|발표자\s*도구|상황에\s*맞는\s*메뉴|컨텍스트\s*메뉴|메뉴\s*사용\s*가능|제어\s*권한|네트워크\s*연결|음소거(?:됨|\s*해제됨)?|손을\s*듦|고정됨|스포트라이트|발표\s*중|말하는\s*중|비디오\s*(?:켜짐|꺼짐)|카메라\s*(?:켜짐|꺼짐))/i;

  function isSelfMarkerText(raw) {
    if (!raw || typeof raw !== "string") return false;
    const normalized = raw.replace(/\s+/g, " ").trim();
    if (!normalized) return false;
    return SELF_MARKER_REGEX.test(normalized);
  }

  function isElementPresentOrVisible(el) {
    if (!el || !el.isConnected) return false;
    if (isVisible(el)) return true;
    // Background tab, minimized window, or Win+L lock screen may report 0x0 rects
    if (document.hidden) {
      const style = window.getComputedStyle(el);
      if (style.display !== "none" && style.visibility !== "hidden" && style.opacity !== "0") {
        return true;
      }
    }
    return false;
  }

  function findFirstPresentOrVisible(selectors, root = document) {
    for (const sel of selectors) {
      let nodes;
      try {
        nodes = root.querySelectorAll(sel);
      } catch (_) {
        continue;
      }
      for (const el of nodes) {
        if (isElementPresentOrVisible(el)) return el;
      }
    }
    return null;
  }

  function isInTeamsCall() {
    try {
      return Boolean(findFirstPresentOrVisible(CALL_ACTIVE_SELECTORS));
    } catch (_) {
      return false;
    }
  }

  function getMeetingTitle() {
    try {
      const titleEl = findFirstPresentOrVisible([
        '[data-tid="call-title"]',
        '[data-tid="meeting-title"]'
      ]);
      const rawTitle = (titleEl && (titleEl.innerText || titleEl.textContent)) || document.title || "";
      const cleaned = rawTitle
        .replace(/^\(\d+\)\s*/, "")
        .replace(/\s*\|\s*Microsoft Teams.*$/i, "")
        .replace(/\s*-\s*Microsoft Teams.*$/i, "")
        .trim();
      return cleaned === "Microsoft Teams" ? "" : cleaned;
    } catch (_) {
      return "";
    }
  }

  function cleanSpeakerName(raw) {
    if (!raw || typeof raw !== "string") return "";
    let s = raw.replace(/\s+/g, " ").trim();
    if (!s) return "";

    // Exclude local user / self participant completely so it never pollutes speaker logs
    if (isSelfMarkerText(s)) return "";

    // Strip Teams accessibility comma-separated metadata parts (e.g. "<Name>, Has control..., muted, Context menu is available")
    if (s.includes(",")) {
      const parts = s.split(",").map((p) => p.trim()).filter(Boolean);
      const kept = parts.filter((p) => !TILE_META_PART_REGEX.test(p));
      if (kept.length === 0) return "";
      s = kept.join(", ");
    }

    // Strip speaking / status phrases in aria-labels
    s = s
      .replace(/[,·•|\-–—]?\s*(is\s+currently\s+speaking|is\s+speaking|currently\s+speaking|speaking)\b.*$/i, "")
      .replace(/[,·•|\-–—]?\s*(이\(가\)\s*)?말하는\s*중.*$/i, "")
      .replace(/[,·•|\-–—]?\s*(muted|unmuted|음소거됨|음소거\s*해제됨|음소거)\b.*$/i, "");

    // Strip common parenthetical status suffixes (repeat to handle stacked tags like "(외부) (발표자)")
    const suffixPattern = /\s*\((?:외부|게스트|발표자|주최자|참석자|음소거됨|음소거|음소거\s*해제됨|손을\s*듦|대기실|확인되지\s*않음|external|guest|presenter|organizer|attendee|muted|unmuted|hand\s*raised|verified|unverified)\)\s*$/i;
    let prev;
    do {
      prev = s;
      s = s.replace(suffixPattern, "").trim();
    } while (s !== prev);

    // Strip trailing punctuation/separators
    s = s.replace(/[\s,·•|:;\-–—]+$/g, "").replace(/^[\s,·•|:;\-–—]+/g, "").trim();

    if (!s || s.length > 80) return "";
    if (IGNORED_SPEAKER_LABELS.has(s.toLowerCase())) return "";
    return s;
  }

  function hasClassToken(el, token) {
    if (!el) return false;
    if (el.classList && typeof el.classList.contains === "function") {
      return el.classList.contains(token);
    }
    const cls = typeof el.className === "string" ? el.className : "";
    return cls.split(/\s+/).includes(token);
  }

  function isActiveSpeakingElement(el) {
    if (!el || !isElementPresentOrVisible(el)) return false;

    // Exclude buttons, tooltips, dialogs, and menubars (NOT [role="menu"] since gallery tiles live inside it)
    if (el.matches(EXCLUDED_SPEAKER_ANCESTOR_SELECTOR) || el.closest(EXCLUDED_SPEAKER_ANCESTOR_SELECTOR)) {
      return false;
    }

    // Must belong to a participant tile / roster item
    const container = el.closest(SPEAKER_CONTAINER_SELECTOR);
    if (!container) return false;

    // Exclude self-video / local preview containers
    if (el.closest(SELF_CONTAINER_SELECTOR) || container.matches(SELF_CONTAINER_SELECTOR)) {
      return false;
    }

    const isSpeakingAttr = (el.getAttribute("data-is-speaking") || "").toLowerCase();
    if (isSpeakingAttr === "false") return false;
    const containerSpeakingAttr = (container.getAttribute("data-is-speaking") || "").toLowerCase();
    if (containerSpeakingAttr === "false") return false;

    // New Teams (v2 / teams.cloud.microsoft) primary active-speaker marker:
    // empty div with class "vdi-frame-occlusion" (often on [data-tid="voice-level-stream-outline"])
    if (hasClassToken(el, "vdi-frame-occlusion")) {
      return true;
    }

    const cls = typeof el.className === "string" ? el.className.toLowerCase() : "";
    if (
      cls.includes("not-speaking") ||
      cls.includes("non-speaking") ||
      cls.includes("notspeaking") ||
      cls.includes("inactive") ||
      cls.includes("hidden")
    ) {
      return false;
    }

    const aria = (el.getAttribute("aria-label") || "").toLowerCase();
    if (
      aria.includes("not speaking") ||
      aria.includes("stopped speaking") ||
      aria.includes("말하지 않는")
    ) {
      return false;
    }

    // New Teams keeps voice-level-stream-outline in DOM; if it lacks vdi-frame-occlusion and data-is-speaking="true",
    // verify it has a visible border/shadow/outline/pseudo-element or explicit speaking class
    if (el.getAttribute("data-tid") === "voice-level-stream-outline" && isSpeakingAttr !== "true") {
      if (cls.includes("speaking")) return true;
      const transparentColor = (c) => !c || c === "transparent" || c === "rgba(0, 0, 0, 0)";
      const hasVisual = (st) => {
        if (!st || st.display === "none" || st.visibility === "hidden" || st.opacity === "0") return false;
        const bw = parseFloat(st.borderTopWidth || "0") || parseFloat(st.borderWidth || "0") || 0;
        const hasBorder = bw > 0 && !transparentColor(st.borderTopColor || st.borderColor);
        const hasShadow = Boolean(st.boxShadow && st.boxShadow !== "none");
        const hasOutline = Boolean(st.outlineStyle && st.outlineStyle !== "none" && !transparentColor(st.outlineColor));
        const hasBg = !transparentColor(st.backgroundColor);
        return hasBorder || hasShadow || hasOutline || hasBg;
      };
      const st = window.getComputedStyle(el);
      const stAfter = window.getComputedStyle(el, "::after");
      const stBefore = window.getComputedStyle(el, "::before");
      if (!hasVisual(st) && !hasVisual(stAfter) && !hasVisual(stBefore) && el.children.length === 0) {
        return false;
      }
    }

    return true;
  }

  function extractSpeakerNameFromElement(el) {
    const container = el.closest(SPEAKER_CONTAINER_SELECTOR);
    if (!container) return "";

    if (el.closest(SELF_CONTAINER_SELECTOR) || container.matches(SELF_CONTAINER_SELECTOR)) {
      return "";
    }

    // Check container aria-label early for self marker ("Myself video, ...")
    const containerLabel = container.getAttribute("aria-label") || container.getAttribute("title") || "";
    if (isSelfMarkerText(containerLabel)) return "";

    // 1. Direct aria-label mentioning speaking
    const selfAria = el.getAttribute("aria-label") || "";
    if (isSelfMarkerText(selfAria)) return "";
    if (/speaking|말하는\s*중/i.test(selfAria)) {
      const cleaned = cleanSpeakerName(selfAria);
      if (cleaned) return cleaned;
    }

    // 2. Nearest participant tile / roster container name selectors
    for (const nameSel of SPEAKER_NAME_SELECTORS) {
      let nameNode = null;
      try {
        nameNode = container.querySelector(nameSel);
      } catch (_) {
        continue;
      }
      if (nameNode) {
        const text = nameNode.innerText || nameNode.textContent || nameNode.getAttribute("aria-label") || nameNode.getAttribute("title") || "";
        if (isSelfMarkerText(text)) return "";
        const cleaned = cleanSpeakerName(text);
        if (cleaned) return cleaned;
      }
    }

    // 3. Container's own aria-label / title (New Teams role="menuitem" tiles expose "<Name>, ..., Context menu is available")
    if (containerLabel) {
      const cleaned = cleanSpeakerName(containerLabel);
      if (cleaned) return cleaned;
    }

    // 4. Last fallback: short visible span[dir="auto"] inside container
    try {
      const autoSpans = container.querySelectorAll('span[dir="auto"]');
      for (const sp of autoSpans) {
        const text = sp.innerText || sp.textContent || "";
        if (isSelfMarkerText(text)) return "";
        const cleaned = cleanSpeakerName(text);
        if (cleaned) return cleaned;
      }
    } catch (_) {}

    return "";
  }

  function detectActiveSpeakers() {
    const speakerSet = new Set();
    for (const sel of SPEAKER_INDICATOR_SELECTORS) {
      let nodes;
      try {
        nodes = document.querySelectorAll(sel);
      } catch (_) {
        continue;
      }
      for (const el of nodes) {
        if (!isActiveSpeakingElement(el)) continue;
        const name = extractSpeakerNameFromElement(el);
        if (name) speakerSet.add(name);
      }
    }
    return Array.from(speakerSet).sort();
  }

  function diagnoseSpeakerDom() {
    const inCall = isInTeamsCall();
    const vdiNodes = document.querySelectorAll(".vdi-frame-occlusion").length;
    const outlineNodes = document.querySelectorAll('[data-tid="voice-level-stream-outline"]').length;
    const menuItems = document.querySelectorAll('[role="menuitem"]').length;
    const tiles = document.querySelectorAll(SPEAKER_CONTAINER_SELECTOR).length;
    const speakers = inCall ? detectActiveSpeakers() : [];
    return {
      ok: true,
      inCall,
      vdiNodes,
      outlineNodes,
      menuItems,
      tiles,
      speakers,
      title: getMeetingTitle()
    };
  }

  function startSpeakerObserver() {
    let lastSpeakerKey = null;
    let lastSentAt = 0;
    let wasInCall = false;

    function emitSpeakerEvent(speakers) {
      try {
        const ts_ms = Date.now();
        const meeting_title = getMeetingTitle();
        lastSpeakerKey = speakers.join("\u0000");
        lastSentAt = ts_ms;
        chrome.runtime
          .sendMessage({
            type: "SPEAKER_EVENT",
            ts_ms,
            speakers,
            meeting_title
          })
          .catch(() => {});
      } catch (_) {
        // Ignore extension context invalidation or transient runtime errors
      }
    }

    function poll() {
      let nextDelay = SPEAKER_POLL_IDLE_MS;
      try {
        const inCall = isInTeamsCall();
        if (inCall) {
          const enteredCall = !wasInCall;
          wasInCall = true;
          nextDelay = SPEAKER_POLL_ACTIVE_MS;
          const speakers = detectActiveSpeakers();
          const key = speakers.join("\u0000");
          const now = Date.now();

          // Always emit once on call entry so teams_speakers.jsonl creation & host health are verified immediately
          if (enteredCall || key !== lastSpeakerKey) {
            emitSpeakerEvent(speakers);
          } else if (speakers.length > 0 && now - lastSentAt >= SPEAKER_HEARTBEAT_MS) {
            emitSpeakerEvent(speakers);
          }
        } else if (wasInCall) {
          wasInCall = false;
          if (lastSpeakerKey !== "" && lastSpeakerKey !== null) {
            emitSpeakerEvent([]);
          }
          lastSpeakerKey = null;
        }
      } catch (_) {
        // Never interfere with Teams UI or auto-join flow
      }
      setTimeout(poll, nextDelay);
    }

    setTimeout(poll, SPEAKER_POLL_IDLE_MS);
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg) return;
    if (msg.type === "START_AUTO_JOIN") {
      runAutoJoin();
    } else if (msg.type === "LEAVE_MEETING") {
      tryLeaveMeeting();
    } else if (msg.type === "DIAGNOSE_SPEAKER_DOM") {
      try {
        sendResponse(diagnoseSpeakerDom());
      } catch (err) {
        sendResponse({ ok: false, error: String(err) });
      }
      return true;
    }
  });

  runAutoJoin();
  try {
    startSpeakerObserver();
  } catch (_) {}
})();
