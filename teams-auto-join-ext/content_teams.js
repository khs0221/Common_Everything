(() => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function isVisible(el) {
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    return (
      rect.width > 0 &&
      rect.height > 0 &&
      style.visibility !== "hidden" &&
      style.display !== "none"
    );
  }

  function findFirstVisible(selectors) {
    for (const sel of selectors) {
      const nodes = document.querySelectorAll(sel);
      for (const el of nodes) {
        if (isVisible(el)) return el;
      }
    }
    return null;
  }

  function findButtonByText(keywords) {
    const nodes = document.querySelectorAll('button, a, [role="button"]');
    for (const el of nodes) {
      if (!isVisible(el)) continue;
      const txt = (el.innerText || el.getAttribute("aria-label") || "").trim().toLowerCase();
      if (keywords.some((k) => txt.includes(k))) {
        return el;
      }
    }
    return null;
  }

  function log(level, message) {
    chrome.runtime.sendMessage({ type: "CONTENT_LOG", level, message }).catch(() => {});
  }

  function turnToggleOff(selectors, label, title) {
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

    if (isOn) {
      el.click();
      log("INFO", `[${title}] ${label} OFF 전환 완료`);
    } else {
      log("INFO", `[${title}] ${label} OFF 상태 확인`);
    }
  }

  function tryLeaveMeeting() {
    const leaveBtn =
      findFirstVisible([
        '[data-tid="hangup-main-btn"]',
        "#hangup-button",
        'button[aria-label*="나가기"]',
        'button[aria-label*="Leave"]'
      ]) || findButtonByText(["나가기", "leave"]);
    if (leaveBtn) {
      leaveBtn.click();
    }
  }

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg && msg.type === "LEAVE_MEETING") {
      tryLeaveMeeting();
    }
  });

  async function runAutoJoin() {
    const { activeAutoJoin } = await chrome.storage.local.get("activeAutoJoin");
    if (!activeAutoJoin) return;
    if (Date.now() > activeAutoJoin.expiresAt) return;

    const title = activeAutoJoin.title || "회의";
    const deadline = Date.now() + 60000;
    let clickedContinueWeb = false;

    while (Date.now() < deadline) {
      // Re-check if another tab already completed the join
      const latest = await chrome.storage.local.get("activeAutoJoin");
      if (!latest.activeAutoJoin || latest.activeAutoJoin.meetingId !== activeAutoJoin.meetingId) {
        return;
      }

      // 1) Click "Continue on this browser" if launcher appears
      if (!clickedContinueWeb) {
        const webBtn =
          findFirstVisible(['[data-tid="joinOnWeb"]']) ||
          findButtonByText([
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

      // 2) Dismiss "Continue without audio or video" dialog if shown
      const dismissBtn = findButtonByText([
        "오디오 또는 비디오 없이 계속",
        "continue without audio or video"
      ]);
      if (dismissBtn) {
        dismissBtn.click();
        await sleep(800);
        continue;
      }

      // 3) Check for pre-join "Join now" / "지금 참가" button
      const joinBtn =
        findFirstVisible(['[data-tid="prejoin-join-button"]']) ||
        findButtonByText(["지금 참가", "join now"]);

      if (joinBtn && !joinBtn.disabled) {
        // Ensure camera & mic are OFF before joining
        turnToggleOff(
          [
            '[data-tid="toggle-video"]',
            'button[aria-label*="카메라"]',
            'button[aria-label*="Camera"]',
            'input[data-tid="toggle-video"]'
          ],
          "카메라",
          title
        );
        turnToggleOff(
          [
            '[data-tid="toggle-mute"]',
            'button[aria-label*="마이크"]',
            'button[aria-label*="Mic"]',
            'input[data-tid="toggle-mute"]'
          ],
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
  }

  runAutoJoin();
})();
