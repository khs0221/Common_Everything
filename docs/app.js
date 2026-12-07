(() => {
  "use strict";

  const WATCHLIST_URL = "./data/watchlist.json";
  const RESEARCH_URL = "./data/research.json";
  const BOOKMARK_KEY = "research_bookmarks_v1";
  const THEME_KEY = "research_theme_v1";

  const CATEGORIES = ["전체", "배당", "자사주", "실적", "IR", "지배구조", "기타"];

  const state = {
    watchlist: [],
    items: [],
    updatedAt: "",
    selectedStock: "전체",
    selectedCategory: "전체",
    bookmarkOnly: false,
    query: "",
    bookmarks: loadBookmarks(),
    loadError: "",
  };

  const els = {
    updatedAt: document.getElementById("updatedAt"),
    themeToggle: document.getElementById("themeToggle"),
    themeIcon: document.getElementById("themeIcon"),
    searchInput: document.getElementById("searchInput"),
    clearSearchBtn: document.getElementById("clearSearchBtn"),
    bookmarkOnlyToggle: document.getElementById("bookmarkOnlyToggle"),
    stockChips: document.getElementById("stockChips"),
    categoryChips: document.getElementById("categoryChips"),
    resultCount: document.getElementById("resultCount"),
    resetFiltersBtn: document.getElementById("resetFiltersBtn"),
    cardList: document.getElementById("cardList"),
  };

  function loadBookmarks() {
    try {
      const raw = localStorage.getItem(BOOKMARK_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return new Set(Array.isArray(parsed) ? parsed : []);
    } catch {
      return new Set();
    }
  }

  function saveBookmarks() {
    try {
      localStorage.setItem(BOOKMARK_KEY, JSON.stringify([...state.bookmarks]));
    } catch {
      // localStorage 사용 불가 환경에서도 동작 유지
    }
  }

  function initTheme() {
    let theme = "light";
    try {
      const saved = localStorage.getItem(THEME_KEY);
      if (saved === "dark" || saved === "light") {
        theme = saved;
      } else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
        theme = "dark";
      }
    } catch {
      theme = "light";
    }
    applyTheme(theme, false);
  }

  function applyTheme(theme, persist = true) {
    document.documentElement.setAttribute("data-theme", theme);
    els.themeIcon.textContent = theme === "dark" ? "☀️" : "🌙";
    els.themeToggle.setAttribute(
      "aria-label",
      theme === "dark" ? "라이트모드로 전환" : "다크모드로 전환"
    );
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) {
      metaTheme.setAttribute("content", theme === "dark" ? "#0b1120" : "#0f172a");
    }
    if (persist) {
      try {
        localStorage.setItem(THEME_KEY, theme);
      } catch {
        // ignore storage errors
      }
    }
  }

  function formatUpdatedAt(isoString) {
    if (!isoString) return "업데이트 기록 없음";
    const dt = new Date(isoString);
    if (Number.isNaN(dt.getTime())) {
      return `업데이트: ${isoString}`;
    }
    const y = dt.getFullYear();
    const m = String(dt.getMonth() + 1).padStart(2, "0");
    const d = String(dt.getDate()).padStart(2, "0");
    const hh = String(dt.getHours()).padStart(2, "0");
    const mm = String(dt.getMinutes()).padStart(2, "0");
    return `마지막 업데이트 ${y}-${m}-${d} ${hh}:${mm}`;
  }

  function sentimentBadgeClass(sentiment) {
    if (sentiment === "호재") return "badge-pos";
    if (sentiment === "주의") return "badge-warn";
    return "badge-neu";
  }

  function isSafeHttpUrl(url) {
    return typeof url === "string" && (url.startsWith("https://") || url.startsWith("http://"));
  }

  function renderStockChips() {
    els.stockChips.replaceChildren();
    const names = ["전체"];
    const seen = new Set(names);

    state.watchlist.forEach((w) => {
      if (w && w.name && !seen.has(w.name)) {
        seen.add(w.name);
        names.push(w.name);
      }
    });
    state.items.forEach((it) => {
      if (it && it.stock_name && !seen.has(it.stock_name)) {
        seen.add(it.stock_name);
        names.push(it.stock_name);
      }
    });

    names.forEach((name) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `chip${state.selectedStock === name ? " is-active" : ""}`;
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", String(state.selectedStock === name));
      btn.textContent = name;
      btn.addEventListener("click", () => {
        state.selectedStock = name;
        renderStockChips();
        renderCards();
      });
      els.stockChips.appendChild(btn);
    });
  }

  function renderCategoryChips() {
    els.categoryChips.replaceChildren();
    CATEGORIES.forEach((cat) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `chip${state.selectedCategory === cat ? " is-active" : ""}`;
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", String(state.selectedCategory === cat));
      btn.textContent = cat === "IR" ? "IR·리포트" : cat;
      btn.addEventListener("click", () => {
        state.selectedCategory = cat;
        renderCategoryChips();
        renderCards();
      });
      els.categoryChips.appendChild(btn);
    });
  }

  function hasActiveFilter() {
    return (
      state.selectedStock !== "전체" ||
      state.selectedCategory !== "전체" ||
      state.bookmarkOnly ||
      state.query.trim() !== ""
    );
  }

  function getFilteredItems() {
    const q = state.query.trim().toLowerCase();
    return state.items.filter((item) => {
      if (state.selectedStock !== "전체" && item.stock_name !== state.selectedStock) {
        return false;
      }
      if (state.selectedCategory !== "전체" && item.category !== state.selectedCategory) {
        return false;
      }
      if (state.bookmarkOnly && !state.bookmarks.has(item.rcept_no)) {
        return false;
      }
      if (q) {
        const haystack = [
          item.stock_name || "",
          item.stock_code || "",
          item.report_nm || "",
          item.category || "",
          ...(Array.isArray(item.summary) ? item.summary : []),
        ]
          .join(" ")
          .toLowerCase();
        if (!haystack.includes(q)) {
          return false;
        }
      }
      return true;
    });
  }

  function createStateBox(title, desc) {
    const box = document.createElement("div");
    box.className = "state-box";

    const t = document.createElement("p");
    t.className = "state-title";
    t.textContent = title;
    box.appendChild(t);

    if (desc) {
      const d = document.createElement("p");
      d.className = "state-desc";
      d.textContent = desc;
      box.appendChild(d);
    }
    return box;
  }

  function createCard(item) {
    const article = document.createElement("article");
    article.className = "card";

    // Header meta row
    const meta = document.createElement("div");
    meta.className = "card-meta";

    const stockWrap = document.createElement("div");
    stockWrap.className = "card-stock-wrap";

    const stockEl = document.createElement("span");
    stockEl.className = "card-stock";
    stockEl.textContent = item.stock_name || "종목명 없음";

    const codeEl = document.createElement("span");
    codeEl.className = "card-code";
    codeEl.textContent = item.stock_code || "";

    const dateEl = document.createElement("span");
    dateEl.className = "card-date";
    dateEl.textContent = item.rcept_dt ? `· ${item.rcept_dt}` : "";

    stockWrap.append(stockEl, codeEl, dateEl);

    const isBookmarked = state.bookmarks.has(item.rcept_no);
    const bmBtn = document.createElement("button");
    bmBtn.type = "button";
    bmBtn.className = `bookmark-btn${isBookmarked ? " is-bookmarked" : ""}`;
    bmBtn.setAttribute("aria-label", isBookmarked ? "북마크 해제" : "북마크 저장");
    bmBtn.setAttribute("aria-pressed", String(isBookmarked));
    bmBtn.textContent = isBookmarked ? "★" : "☆";
    bmBtn.addEventListener("click", () => {
      if (state.bookmarks.has(item.rcept_no)) {
        state.bookmarks.delete(item.rcept_no);
      } else {
        state.bookmarks.add(item.rcept_no);
      }
      saveBookmarks();
      renderCards();
    });

    meta.append(stockWrap, bmBtn);

    // Badges
    const badgeRow = document.createElement("div");
    badgeRow.className = "badge-row";

    const catBadge = document.createElement("span");
    catBadge.className = "badge badge-category";
    catBadge.textContent = item.category || "기타";

    const sentBadge = document.createElement("span");
    sentBadge.className = `badge ${sentimentBadgeClass(item.sentiment)}`;
    sentBadge.textContent = item.sentiment || "중립";

    badgeRow.append(catBadge, sentBadge);

    // Title
    const titleEl = document.createElement("h2");
    titleEl.className = "card-title";
    titleEl.textContent = item.report_nm || "(제목 없음)";

    // Summary bullets
    const ul = document.createElement("ul");
    ul.className = "summary-list";
    const summaryLines =
      Array.isArray(item.summary) && item.summary.length > 0
        ? item.summary
        : ["AI 요약 대기 중 - 원문 링크를 확인하세요."];
    summaryLines.forEach((line) => {
      const li = document.createElement("li");
      li.textContent = String(line);
      ul.appendChild(li);
    });

    // Footer with DART / IR original link
    const footer = document.createElement("div");
    footer.className = "card-footer";

    if (isSafeHttpUrl(item.url)) {
      const link = document.createElement("a");
      link.className = "dart-link";
      link.href = item.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      const isDart = item.url.includes("dart.fss.or.kr");
      const isReport =
        String(item.rcept_no || "").startsWith("RPT-") ||
        item.url.includes("stock.pstatic.net") ||
        item.url.includes("m.stock.naver.com");
      link.textContent = isDart
        ? "DART 원문 보기 ↗"
        : isReport
          ? "증권사 리포트 보기 ↗"
          : "IR 원문 보기 ↗";
      footer.appendChild(link);
    } else {
      const noLink = document.createElement("span");
      noLink.className = "no-link-label";
      noLink.textContent = "공개 원문 링크 없음";
      footer.appendChild(noLink);
    }

    article.append(meta, badgeRow, titleEl, ul, footer);
    return article;
  }

  function renderCards() {
    els.cardList.replaceChildren();
    els.resetFiltersBtn.hidden = !hasActiveFilter();

    if (state.loadError) {
      els.resultCount.textContent = "불러오기 실패";
      els.cardList.appendChild(
        createStateBox("데이터를 불러오지 못했습니다", state.loadError)
      );
      return;
    }

    const filtered = getFilteredItems();
    els.resultCount.textContent = `표시 ${filtered.length}건 / 전체 ${state.items.length}건`;

    if (state.items.length === 0) {
      els.cardList.appendChild(
        createStateBox(
          "아직 수집된 공시·IR 데이터가 없습니다",
          "GitHub Actions 수집 또는 Colab 번들 요약 실행 후 자동으로 표시됩니다."
        )
      );
      return;
    }

    if (filtered.length === 0) {
      els.cardList.appendChild(
        createStateBox(
          "조건에 맞는 공시가 없습니다",
          "종목·카테고리 필터 또는 검색어를 변경해 보세요."
        )
      );
      return;
    }

    const frag = document.createDocumentFragment();
    filtered.forEach((item) => frag.appendChild(createCard(item)));
    els.cardList.appendChild(frag);
  }

  function bindEvents() {
    els.themeToggle.addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-theme") || "light";
      applyTheme(current === "dark" ? "light" : "dark", true);
    });

    els.searchInput.addEventListener("input", (e) => {
      state.query = e.target.value;
      els.clearSearchBtn.hidden = state.query.length === 0;
      renderCards();
    });

    els.clearSearchBtn.addEventListener("click", () => {
      state.query = "";
      els.searchInput.value = "";
      els.clearSearchBtn.hidden = true;
      els.searchInput.focus();
      renderCards();
    });

    els.bookmarkOnlyToggle.addEventListener("click", () => {
      state.bookmarkOnly = !state.bookmarkOnly;
      els.bookmarkOnlyToggle.setAttribute("aria-pressed", String(state.bookmarkOnly));
      renderCards();
    });

    els.resetFiltersBtn.addEventListener("click", () => {
      state.selectedStock = "전체";
      state.selectedCategory = "전체";
      state.bookmarkOnly = false;
      state.query = "";
      els.searchInput.value = "";
      els.clearSearchBtn.hidden = true;
      els.bookmarkOnlyToggle.setAttribute("aria-pressed", "false");
      renderStockChips();
      renderCategoryChips();
      renderCards();
    });
  }

  async function loadData() {
    try {
      const [watchRes, researchRes] = await Promise.all([
        fetch(WATCHLIST_URL, { cache: "no-store" }),
        fetch(RESEARCH_URL, { cache: "no-store" }),
      ]);

      if (watchRes.ok) {
        const wData = await watchRes.json();
        state.watchlist = Array.isArray(wData) ? wData : [];
      }

      if (!researchRes.ok) {
        throw new Error(`research.json 응답 오류 (HTTP ${researchRes.status})`);
      }

      const rData = await researchRes.json();
      state.updatedAt = typeof rData.updated_at === "string" ? rData.updated_at : "";
      state.items = Array.isArray(rData.items) ? rData.items : [];
      state.loadError = "";
    } catch (err) {
      state.loadError =
        err instanceof Error
          ? `${err.message} — 로컬 파일(file://)이 아닌 GitHub Pages 또는 HTTP 서버에서 열어주세요.`
          : "네트워크 오류가 발생했습니다.";
    }

    els.updatedAt.textContent = state.loadError
      ? "데이터 로딩 실패"
      : formatUpdatedAt(state.updatedAt);

    renderStockChips();
    renderCategoryChips();
    renderCards();
  }

  initTheme();
  bindEvents();
  loadData();
})();
