(() => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let isRunning = false;

  function isVisible(el) {
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    return (
      rect.width > 0 &&
      rect.height > 0 &&
      style.visibility !== "hidden" &&
      style.display !== "none" &&
      style.opacity !== "0"
    );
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

  function setMediaToggle(selectors, desiredOn, label, title) {
    const el = findFirstVisible(selectors);
    if (!el) return;

    const ariaChecked = (el.getAttribute("aria-checked") || "").toLowerCase();
    const ariaPressed = (el.getAttribute("aria-pressed") || "").toLowerCase();
    const titleAttr = (el.getAttribute("title") || "").toLowerCase();
    const ariaLabel = (el.getAttribute("aria-label") || "").toLowerCase();

    const isOn =
      ariaChecked === "true" ||
      ariaPressed === "true" ||
      titleAttr.includes("끄기") ||
      titleAttr.includes("음소거") ||
      titleAttr.includes("turn camera off") ||
      (titleAttr.includes("mute") && !titleAttr.includes("unmute")) ||
      (ariaLabel.includes("끄기") && !ariaLabel.includes("켜기"));

    const targetLabel = desiredOn ? "ON" : "OFF";
    if (isOn !== desiredOn) {
      el.click();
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

      // If joining by ID inside Teams web and not submitted yet
      if (activeAutoJoin.joinMode === "id" && !activeAutoJoin.idSubmitted) {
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
      const deadline = Date.now() + 60000;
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

        const joinBtn =
          findFirstVisible(['[data-tid="prejoin-join-button"]']) ||
          findClickableByText(["지금 참가", "join now"], document, 'button, [role="button"]');

        if (joinBtn && !joinBtn.disabled) {
          setMediaToggle(
            [
              '[data-tid="toggle-video"]',
              'button[aria-label*="카메라"]',
              'button[aria-label*="Camera"]',
              'input[data-tid="toggle-video"]'
            ],
            Boolean(activeAutoJoin.cameraOn),
            "카메라",
            title
          );
          setMediaToggle(
            [
              '[data-tid="toggle-mute"]',
              'button[aria-label*="마이크"]',
              'button[aria-label*="Mic"]',
              'input[data-tid="toggle-mute"]'
            ],
            Boolean(activeAutoJoin.micOn),
            "마이크",
            title
          );

          await sleep(700);
          joinBtn.click();

          chrome.runtime.sendMessage({
            type: "JOIN_SUCCESS",
            meetingId: activeAutoJoin.meetingId
          });
          return;
        }

        await sleep(1000);
      }

      chrome.runtime.sendMessage({
        type: "JOIN_FAILED",
        meetingId: activeAutoJoin.meetingId,
        error: "프리조인 화면('지금 참가' 버튼)이 나타나지 않았습니다."
      });
    } finally {
      isRunning = false;
    }
  }

  chrome.runtime.onMessage.addListener((msg) => {
    if (!msg) return;
    if (msg.type === "START_AUTO_JOIN") {
      runAutoJoin();
    } else if (msg.type === "LEAVE_MEETING") {
      tryLeaveMeeting();
    }
  });

  runAutoJoin();
})();
