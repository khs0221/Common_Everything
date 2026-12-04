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
    const buttons = document.querySelectorAll('button, a[role="button"], input[type="submit"]');
    for (const btn of buttons) {
      if (!isVisible(btn)) continue;
      const txt = (btn.innerText || btn.value || btn.getAttribute("aria-label") || "").trim().toLowerCase();
      if (keywords.some((k) => txt.includes(k))) {
        return btn;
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

  async function waitForElement(finder, timeoutMs = 15000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const el = finder();
      if (el) return el;
      await sleep(400);
    }
    return null;
  }

  function log(level, message) {
    chrome.runtime.sendMessage({ type: "CONTENT_LOG", level, message }).catch(() => {});
  }

  async function run() {
    const { activeAutoJoin } = await chrome.storage.local.get("activeAutoJoin");
    if (!activeAutoJoin) return;
    if (activeAutoJoin.joinMode !== "id") return;
    if (activeAutoJoin.idSubmitted) return;
    if (Date.now() > activeAutoJoin.expiresAt) return;

    const title = activeAutoJoin.title || "회의";
    const cleanCode = String(activeAutoJoin.meetingCode || "").replace(/\s+/g, "");
    const passcode = String(activeAutoJoin.passcode || "").trim();

    const idInput = await waitForElement(() =>
      findFirstVisible([
        'input[placeholder*="meeting ID" i]',
        'input[aria-label*="meeting ID" i]',
        'input[placeholder*="회의 ID"]',
        'input[aria-label*="회의 ID"]',
        'input[id*="meeting" i][id*="id" i]',
        'input[name*="meeting" i]'
      ]),
      15000
    );

    if (!idInput) {
      chrome.runtime.sendMessage({
        type: "JOIN_FAILED",
        meetingId: activeAutoJoin.meetingId,
        error: "회의 ID 입력창을 찾지 못했습니다."
      });
      return;
    }

    idInput.focus();
    setNativeInputValue(idInput, cleanCode);
    log("INFO", `[${title}] 회의 ID 입력 완료`);

    if (passcode) {
      const passInput = await waitForElement(() =>
        findFirstVisible([
          'input[placeholder*="passcode" i]',
          'input[aria-label*="passcode" i]',
          'input[placeholder*="암호"]',
          'input[aria-label*="암호"]',
          'input[placeholder*="비밀번호"]',
          'input[id*="passcode" i]',
          'input[name*="passcode" i]'
        ]),
        5000
      );

      if (passInput) {
        passInput.focus();
        setNativeInputValue(passInput, passcode);
        log("INFO", `[${title}] 회의 비밀번호 입력 완료`);
      }
    }

    await sleep(500);

    const submitBtn = await waitForElement(
      () =>
        findButtonByText(["join a meeting", "join meeting", "모임 참가", "회의 참가"]) ||
        findFirstVisible(['button[type="submit"]']),
      10000
    );

    if (!submitBtn) {
      chrome.runtime.sendMessage({
        type: "JOIN_FAILED",
        meetingId: activeAutoJoin.meetingId,
        error: "'Join a meeting' 버튼을 찾지 못했습니다."
      });
      return;
    }

    // Mark submitted before clicking to prevent duplicate submissions
    activeAutoJoin.idSubmitted = true;
    await chrome.storage.local.set({ activeAutoJoin });

    submitBtn.click();
    log("INFO", `[${title}] 회의 입장 페이지로 이동 중...`);
  }

  run();
})();
