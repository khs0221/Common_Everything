#!/usr/bin/env python3
"""Consolidate scattered HTML reports into two self-contained tabbed master dashboards.

Outputs:
  1. 01_실전_통합_대시보드.html (daily/monthly decision dashboard)
  2. 02_백테스트_검증_아카이브.html (annual strategy backtest & stress-test archive)

Each sub-report is embedded lazily via isolated ``<iframe srcdoc>`` so original
CSS, SVG charts, and interactive JavaScript never collide across reports.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

KST = timezone(timedelta(hours=9))

TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
DATE_RE = re.compile(r"(20\d{2}-\d{2}-\d{2})")


@dataclass(frozen=True)
class ReportSpec:
    tab_id: str
    group: str
    short_label: str
    description: str
    filenames: tuple[str, ...]


OPERATIONAL_SPECS: tuple[ReportSpec, ...] = (
    ReportSpec(
        tab_id="playbook",
        group="의사결정 · 후보",
        short_label="플레이북 (If→Then)",
        description="매수·매도·폭락장 감정 차단 10초 의사결정 체크리스트",
        filenames=("00_투자_의사결정_플레이북.html", "playbook.html"),
    ),
    ReportSpec(
        tab_id="screener",
        group="의사결정 · 후보",
        short_label="04번 스크리너",
        description="생존 DNA·밸류할인·환원수익률 기반 금융/비금융 핵심 후보",
        filenames=("screener_mobile_latest.html",),
    ),
    ReportSpec(
        tab_id="spc",
        group="위험 · 피크아웃",
        short_label="SPC 공정능력·피크아웃",
        description="ROE·배당커버리지 Ppl, 업종 잔차 분리, I-MR 관리도 이탈 경보",
        filenames=("spc_report_latest.html", "spc_report.html"),
    ),
    ReportSpec(
        tab_id="even_if_not",
        group="위험 · 피크아웃",
        short_label="21번 본업바닥 필터",
        description="본업 EPV 바닥 가치 대비 기대감 선반영 여부 2차 점검",
        filenames=("even_if_not_report_latest.html",),
    ),
    ReportSpec(
        tab_id="first_cut",
        group="위험 · 피크아웃",
        short_label="18번 배당삭감 전조",
        description="생애 첫 배당삭감 D-12개월 조기경보 패턴 점검",
        filenames=("first_cut_warning_latest.html",),
    ),
    ReportSpec(
        tab_id="tone_drift",
        group="위험 · 피크아웃",
        short_label="16번 말투변화 스캔",
        description="사업보고서 텍스트 톤 변화 및 리스크 시그널 순위",
        filenames=("tone_drift_ranking_latest.html",),
    ),
    ReportSpec(
        tab_id="qualitative",
        group="공시 · 신뢰도",
        short_label="05번 정성 공시·IR",
        description="OpenDART 공시 원문 및 IR 정성 리스크 AI 요약",
        filenames=("qualitative_ai_report_latest.html", "qualitative_ai_mobile_latest.html"),
    ),
    ReportSpec(
        tab_id="promise_action",
        group="공시 · 신뢰도",
        short_label="22번 말과 행동 추적",
        description="10년 기사·공시·IR 주주환원 약속 이행 추적관찰",
        filenames=("promise_vs_action_report_latest.html",),
    ),
    ReportSpec(
        tab_id="broker_bias",
        group="공시 · 신뢰도",
        short_label="15번 목표가 편향",
        description="증권사 목표주가 낙관 편향 및 적중률 채점",
        filenames=("broker_bias_latest.html",),
    ),
    ReportSpec(
        tab_id="ir_deep",
        group="공시 · 신뢰도",
        short_label="13번 IR·뉴스 심층",
        description="IR PDF 및 주요 실적 뉴스 심층 발췌",
        filenames=("ir_deep_report_latest.html",),
    ),
    ReportSpec(
        tab_id="tax_location",
        group="계좌 · 우선주",
        short_label="20번 4계좌 절세",
        description="연금·IRP·ISA·위탁 4계좌 배치 및 세금절벽 이체 로드맵",
        filenames=("asset_location_tax_latest.html",),
    ),
    ReportSpec(
        tab_id="preferred",
        group="계좌 · 우선주",
        short_label="우선주 괴리율",
        description="우량 우선주 vs 보통주 10년 수익률·괴리율 판독",
        filenames=("preferred_tracker_mobile_latest.html", "preferred_tracker_report_latest.html"),
    ),
)

ARCHIVE_SPECS: tuple[ReportSpec, ...] = (
    ReportSpec(
        tab_id="backtest_summary",
        group="전략 백테스트",
        short_label="06~11번 백테스트 총괄",
        description="한국·미국 배당성장주 장기 백테스트 및 원칙 검증 종합",
        filenames=("backtest_final_summary_mobile_latest.html",),
    ),
    ReportSpec(
        tab_id="stress_test",
        group="전략 백테스트",
        short_label="6대 위기 스트레스",
        description="역대 6대 금융위기·폭락장 낙폭 및 회복 기간 시뮬레이션",
        filenames=("stress_test_report_latest.html",),
    ),
    ReportSpec(
        tab_id="promise_10y",
        group="전략 백테스트",
        short_label="17번 10년 약속이행",
        description="사업보고서 주주환원 약속 vs 이듬해 실제 배당·소각 실증",
        filenames=("promise_10y_backtest_latest.html",),
    ),
    ReportSpec(
        tab_id="domino",
        group="구조 · 시뮬레이션",
        short_label="14번 도미노 네트워크",
        description="밸류체인·지배구조·매크로 연쇄 리스크 네트워크 맵",
        filenames=("domino_network_latest.html",),
    ),
    ReportSpec(
        tab_id="cashflow",
        group="구조 · 시뮬레이션",
        short_label="10년 현금흐름 시뮬",
        description="10년 배당 현금흐름 및 절세 복리 시뮬레이션",
        filenames=("cashflow_sim_report_latest.html",),
    ),
    ReportSpec(
        tab_id="crash_game",
        group="구조 · 시뮬레이션",
        short_label="19번 폭락장 심리게임",
        description="21년 중 무작위 10년 폭락장 생존 의사결정 시뮬레이터",
        filenames=("crash_survival_game.html",),
    ),
)


def extract_html_metadata(raw_html: str, fallback_title: str) -> tuple[str, str]:
    """Extract clean <title> and latest YYYY-MM-DD date tag from an HTML string."""
    m_title = TITLE_RE.search(raw_html)
    title = html.unescape(re.sub(r"\s+", " ", m_title.group(1)).strip()) if m_title else fallback_title
    dates = DATE_RE.findall(raw_html[:12000])
    latest_date = max(dates) if dates else ""
    return title, latest_date


def resolve_spec_file(search_dirs: list[Path], spec: ReportSpec) -> Path | None:
    """Return the first matching file across search_dirs for a ReportSpec."""
    for base in search_dirs:
        if not base.is_dir():
            continue
        for fname in spec.filenames:
            cand = base / fname
            if cand.is_file():
                return cand
    return None


def _safe_json_for_script_tag(obj: Any) -> str:
    """Serialize JSON safely for embedding inside an HTML <script> tag."""
    raw = json.dumps(obj, ensure_ascii=False)
    return raw.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def build_master_html(
    *,
    page_title: str,
    kicker: str,
    subtitle: str,
    accent_hex: str,
    usage_tip: str,
    specs: tuple[ReportSpec, ...],
    search_dirs: list[Path],
    built_at: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Build one self-contained tabbed master HTML document from matching source reports."""
    timestamp = built_at or datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")

    entries: list[dict[str, Any]] = []
    payloads: dict[str, str] = {}
    missing: list[str] = []

    for spec in specs:
        found = resolve_spec_file(search_dirs, spec)
        if found is None:
            missing.append(spec.short_label)
            entries.append(
                {
                    "tab_id": spec.tab_id,
                    "group": spec.group,
                    "short_label": spec.short_label,
                    "description": spec.description,
                    "available": False,
                    "source_name": spec.filenames[0],
                    "doc_title": spec.short_label,
                    "doc_date": "",
                    "size_kb": 0.0,
                }
            )
            continue

        raw_html = found.read_text(encoding="utf-8", errors="replace")
        doc_title, doc_date = extract_html_metadata(raw_html, spec.short_label)
        payloads[spec.tab_id] = raw_html
        entries.append(
            {
                "tab_id": spec.tab_id,
                "group": spec.group,
                "short_label": spec.short_label,
                "description": spec.description,
                "available": True,
                "source_name": found.name,
                "doc_title": doc_title,
                "doc_date": doc_date,
                "size_kb": round(len(raw_html.encode("utf-8")) / 1024.0, 1),
            }
        )

    groups_order: list[str] = []
    for e in entries:
        if e["group"] not in groups_order:
            groups_order.append(e["group"])

    # Build top tab buttons
    nav_buttons_html: list[str] = [
        '<button class="tab-btn active" data-tab="home" type="button">🏠 요약 홈</button>'
    ]
    for e in entries:
        disabled_attr = "" if e["available"] else " disabled"
        cls = "tab-btn" if e["available"] else "tab-btn disabled"
        nav_buttons_html.append(
            f'<button class="{cls}" data-tab="{html.escape(e["tab_id"], quote=True)}"'
            f' type="button"{disabled_attr}>{html.escape(e["short_label"])}</button>'
        )

    # Build Home overview cards grouped by section
    home_sections_html: list[str] = []
    for grp in groups_order:
        grp_cards: list[str] = []
        for e in entries:
            if e["group"] != grp:
                continue
            badge = (
                f'<span class="badge ok">{html.escape(e["doc_date"] or "최신")} · {e["size_kb"]:.0f}KB</span>'
                if e["available"]
                else '<span class="badge miss">미생성</span>'
            )
            btn_html = (
                f'<button class="open-btn" data-open="{html.escape(e["tab_id"], quote=True)}" type="button">바로 열기 →</button>'
                if e["available"]
                else '<span class="miss-note">원천 HTML 없음</span>'
            )
            grp_cards.append(
                f"""
                <article class="card {'available' if e['available'] else 'unavailable'}">
                  <div class="card-top">
                    <h3 class="card-title">{html.escape(e['short_label'])}</h3>
                    {badge}
                  </div>
                  <p class="card-desc">{html.escape(e['description'])}</p>
                  <div class="card-meta">원천: <code>{html.escape(e['source_name'])}</code></div>
                  <div class="card-actions">{btn_html}</div>
                </article>
                """
            )
        home_sections_html.append(
            f"""
            <section class="group-section">
              <h2 class="group-title">{html.escape(grp)}</h2>
              <div class="card-grid">{"".join(grp_cards)}</div>
            </section>
            """
        )

    loaded_count = sum(1 for e in entries if e["available"])
    total_count = len(entries)
    payload_json = _safe_json_for_script_tag(payloads)
    meta_json = _safe_json_for_script_tag(
        {e["tab_id"]: {"title": e["short_label"], "doc_title": e["doc_title"], "date": e["doc_date"]} for e in entries}
    )

    doc = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
  <title>{html.escape(page_title)}</title>
  <style>
    :root {{
      --accent: {html.escape(accent_hex)};
      --bg: #f6f7f9;
      --surface: #ffffff;
      --text: #111827;
      --muted: #6b7280;
      --border: #e5e7eb;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{ height: 100%; background: var(--bg); color: var(--text); font-family: -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Noto Sans KR", sans-serif; }}
    .shell {{ display: flex; flex-direction: column; height: 100vh; }}
    .topbar {{ background: var(--surface); border-bottom: 1px solid var(--border); padding: 10px 14px 8px; flex-shrink: 0; z-index: 20; }}
    .top-row {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }}
    .brand {{ display: flex; flex-direction: column; gap: 2px; }}
    .kicker {{ font-size: 11px; font-weight: 800; color: var(--accent); letter-spacing: 0.04em; }}
    .brand h1 {{ font-size: 17px; font-weight: 800; line-height: 1.25; }}
    .top-meta {{ display: flex; align-items: center; gap: 8px; font-size: 11.5px; color: var(--muted); }}
    .pill {{ padding: 3px 9px; border-radius: 999px; background: #f3f4f6; font-weight: 700; color: #374151; }}
    .popout-btn {{ display: none; padding: 5px 10px; border-radius: 8px; border: 1px solid var(--border); background: var(--surface); color: var(--text); font-size: 12px; font-weight: 700; cursor: pointer; }}
    .popout-btn.visible {{ display: inline-flex; align-items: center; gap: 4px; }}
    .popout-btn:hover {{ background: #f3f4f6; }}
    .tab-bar {{ display: flex; gap: 6px; overflow-x: auto; padding: 9px 0 2px; scrollbar-width: thin; -webkit-overflow-scrolling: touch; }}
    .tab-btn {{ flex: 0 0 auto; padding: 6px 11px; border-radius: 999px; border: 1px solid var(--border); background: var(--surface); color: #374151; font-size: 12.5px; font-weight: 700; cursor: pointer; white-space: nowrap; transition: background .15s, color .15s, border-color .15s; }}
    .tab-btn:hover:not(.disabled) {{ border-color: var(--accent); color: var(--accent); }}
    .tab-btn.active {{ background: var(--accent); color: #ffffff; border-color: var(--accent); }}
    .tab-btn.disabled {{ opacity: 0.42; cursor: not-allowed; }}
    .workspace {{ flex: 1 1 auto; min-height: 0; position: relative; overflow: hidden; }}
    .home-pane {{ height: 100%; overflow-y: auto; padding: 18px 16px 40px; }}
    .home-inner {{ max-width: 1120px; margin: 0 auto; }}
    .hero {{ background: var(--surface); border: 1px solid var(--border); border-left: 5px solid var(--accent); border-radius: 14px; padding: 16px 18px; margin-bottom: 18px; }}
    .hero p {{ font-size: 13.5px; color: #374151; line-height: 1.55; margin-top: 6px; }}
    .hero .tip {{ font-size: 12.5px; color: var(--accent); font-weight: 700; margin-top: 8px; }}
    .group-section {{ margin-bottom: 22px; }}
    .group-title {{ font-size: 14px; font-weight: 800; color: var(--accent); margin-bottom: 10px; letter-spacing: 0.02em; }}
    .card-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(265px, 1fr)); gap: 12px; }}
    .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px; display: flex; flex-direction: column; gap: 8px; }}
    .card.unavailable {{ opacity: 0.58; }}
    .card-top {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }}
    .card-title {{ font-size: 14px; font-weight: 800; }}
    .badge {{ font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 999px; white-space: nowrap; }}
    .badge.ok {{ background: #ecfdf5; color: #065f46; border: 1px solid #a7f3d0; }}
    .badge.miss {{ background: #f3f4f6; color: #6b7280; }}
    .card-desc {{ font-size: 12.5px; color: #4b5563; line-height: 1.48; }}
    .card-meta {{ font-size: 11px; color: var(--muted); }}
    .card-meta code {{ background: #f3f4f6; padding: 1px 5px; border-radius: 4px; font-size: 10.5px; }}
    .card-actions {{ margin-top: auto; padding-top: 4px; }}
    .open-btn {{ padding: 6px 12px; border-radius: 8px; border: 1px solid var(--accent); background: var(--surface); color: var(--accent); font-size: 12px; font-weight: 700; cursor: pointer; }}
    .open-btn:hover {{ background: var(--accent); color: #ffffff; }}
    .miss-note {{ font-size: 11.5px; color: var(--muted); }}
    .frame-host {{ display: none; width: 100%; height: 100%; background: #ffffff; }}
    .frame-host.active {{ display: block; }}
    .report-frame {{ width: 100%; height: 100%; border: 0; display: none; background: #ffffff; }}
    .report-frame.active {{ display: block; }}
    @media (max-width: 640px) {{
      .brand h1 {{ font-size: 15px; }}
      .home-pane {{ padding: 12px 10px 28px; }}
    }}
  </style>
</head>
<body>
  <div class="shell">
    <header class="topbar">
      <div class="top-row">
        <div class="brand">
          <span class="kicker">{html.escape(kicker)}</span>
          <h1>{html.escape(page_title)}</h1>
        </div>
        <div class="top-meta">
          <span class="pill">통합 {loaded_count}/{total_count}종</span>
          <span>생성: {html.escape(timestamp)}</span>
          <button id="popoutBtn" class="popout-btn" type="button" title="현재 탭을 새 창에서 크게 보기">↗ 새 탭</button>
        </div>
      </div>
      <nav class="tab-bar" role="tablist" aria-label="리포트 탭">
        {"".join(nav_buttons_html)}
      </nav>
    </header>

    <main class="workspace">
      <div id="homePane" class="home-pane">
        <div class="home-inner">
          <div class="hero">
            <strong>{html.escape(subtitle)}</strong>
            <p class="tip">{html.escape(usage_tip)}</p>
          </div>
          {"".join(home_sections_html)}
        </div>
      </div>
      <div id="frameHost" class="frame-host" aria-live="polite"></div>
    </main>
  </div>

  <script id="REPORT_PAYLOADS" type="application/json">{payload_json}</script>
  <script id="REPORT_META" type="application/json">{meta_json}</script>
  <script>
    (function () {{
      const payloads = JSON.parse(document.getElementById("REPORT_PAYLOADS").textContent || "{{}}");
      const meta = JSON.parse(document.getElementById("REPORT_META").textContent || "{{}}");
      const homePane = document.getElementById("homePane");
      const frameHost = document.getElementById("frameHost");
      const popoutBtn = document.getElementById("popoutBtn");
      const tabBtns = Array.from(document.querySelectorAll(".tab-btn"));
      const frames = new Map();
      let currentTab = "home";

      function activateTab(tabId) {{
        if (tabId !== "home" && !Object.prototype.hasOwnProperty.call(payloads, tabId)) {{
          return;
        }}
        currentTab = tabId;
        tabBtns.forEach((btn) => {{
          btn.classList.toggle("active", btn.dataset.tab === tabId);
        }});

        if (tabId === "home") {{
          homePane.style.display = "block";
          frameHost.classList.remove("active");
          popoutBtn.classList.remove("visible");
          return;
        }}

        homePane.style.display = "none";
        frameHost.classList.add("active");
        popoutBtn.classList.add("visible");

        frames.forEach((el, key) => {{
          el.classList.toggle("active", key === tabId);
        }});

        if (!frames.has(tabId)) {{
          const iframe = document.createElement("iframe");
          iframe.className = "report-frame active";
          iframe.setAttribute("sandbox", "allow-scripts allow-same-origin allow-downloads allow-popups allow-forms");
          iframe.title = (meta[tabId] && meta[tabId].title) || tabId;
          iframe.srcdoc = payloads[tabId];
          frameHost.appendChild(iframe);
          frames.set(tabId, iframe);
        }}
      }}

      tabBtns.forEach((btn) => {{
        btn.addEventListener("click", () => {{
          if (!btn.disabled) activateTab(btn.dataset.tab);
        }});
      }});

      document.querySelectorAll("[data-open]").forEach((btn) => {{
        btn.addEventListener("click", () => activateTab(btn.dataset.open));
      }});

      popoutBtn.addEventListener("click", () => {{
        if (currentTab === "home" || !payloads[currentTab]) return;
        const blob = new Blob([payloads[currentTab]], {{ type: "text/html;charset=utf-8" }});
        const url = URL.createObjectURL(blob);
        window.open(url, "_blank", "noopener");
      }});
    }})();
  </script>
</body>
</html>
"""
    summary = {
        "loaded_count": loaded_count,
        "total_count": total_count,
        "missing": missing,
        "size_bytes": len(doc.encode("utf-8")),
    }
    return doc, summary


def build_both_master_reports(
    search_dirs: list[Path],
    output_dir: Path,
    built_at: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Build both consolidated master HTML reports into output_dir."""
    output_dir.mkdir(parents=True, exist_ok=True)

    op_html, op_summary = build_master_html(
        page_title="01. 배당성장주 실전 통합 대시보드",
        kicker="DIVIDEND SURVIVAL SYSTEM · MASTER DASHBOARD (01/02)",
        subtitle="일상·월간·매매 직전에 이 파일 하나만 열면 핵심 판단(플레이북·04번 스크리너·SPC 피크아웃·공시/IR·절세)을 모두 확인할 수 있습니다.",
        accent_hex="#0f766e",
        usage_tip="사용 순서: ① 플레이북 → ② 04번 스크리너 → ③ SPC·21번·18번 위험 점검 → ④ 05번·22번 공시/신뢰도 → ⑤ 20번 계좌 배치",
        specs=OPERATIONAL_SPECS,
        search_dirs=search_dirs,
        built_at=built_at,
    )
    op_path = output_dir / "01_실전_통합_대시보드.html"
    op_path.write_text(op_html, encoding="utf-8")
    op_summary["output_path"] = str(op_path)

    ar_html, ar_summary = build_master_html(
        page_title="02. 배당성장주 백테스트 · 검증 아카이브",
        kicker="DIVIDEND SURVIVAL SYSTEM · BACKTEST ARCHIVE (02/02)",
        subtitle="전략이 흔들리거나 연 1회 정기 점검 시 백테스트·6대 위기 스트레스 테스트·10년 실증 연구를 한곳에서 확인하는 검증 아카이브입니다.",
        accent_hex="#1d4ed8",
        usage_tip="일상 매매 시에는 열지 않아도 되며, 폭락장 멘탈 점검·연 1회 전략 검증 시에만 참고하세요.",
        specs=ARCHIVE_SPECS,
        search_dirs=search_dirs,
        built_at=built_at,
    )
    ar_path = output_dir / "02_백테스트_검증_아카이브.html"
    ar_path.write_text(ar_html, encoding="utf-8")
    ar_summary["output_path"] = str(ar_path)

    return {"operational": op_summary, "archive": ar_summary}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build 2 consolidated tabbed HTML master reports from individual HTML reports."
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        action="append",
        required=True,
        help="Directory containing source HTML reports (can be specified multiple times).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Directory where the 2 consolidated HTML master reports will be written.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    results = build_both_master_reports(search_dirs=args.input_dir, output_dir=args.output_dir)
    for key, info in results.items():
        print(
            f"[OK] {key}: {info['loaded_count']}/{info['total_count']} reports -> "
            f"{info['output_path']} ({info['size_bytes'] / 1024.0:.1f} KB)"
        )
        if info["missing"]:
            print(f"     missing: {', '.join(info['missing'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
