#!/usr/bin/env python3
"""Consolidate scattered HTML reports into two self-contained tabbed master dashboards.

Outputs:
  1. 01_실전_통합_대시보드.html (daily/monthly decision dashboard)
  2. 02_백테스트_검증_아카이브.html (annual strategy backtest & stress-test archive)

Each sub-report is embedded lazily via isolated ``<iframe srcdoc>`` so original
CSS, SVG charts, and interactive JavaScript never collide across reports.
Every tab includes plain-Korean beginner explanations and key watch points.
"""

from __future__ import annotations

import argparse
import html
import json
import re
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
    watch_for: str
    filenames: tuple[str, ...]


OPERATIONAL_SPECS: tuple[ReportSpec, ...] = (
    ReportSpec(
        tab_id="playbook",
        group="1단계 · 의사결정 & 후보 고르기",
        short_label="플레이북 (If→Then)",
        description="시장 급락·배당 삭감·매수 고민이 생겼을 때 감정을 차단하고 '이 상황이면 이렇게 행동한다'를 10초 만에 확인하는 행동 매뉴얼입니다.",
        watch_for="매수·매도 주문 직전 하단 30초 체크리스트와 72시간 쿨다운 원칙을 먼저 확인하세요.",
        filenames=("00_투자_의사결정_플레이북.html", "playbook.html"),
    ),
    ReportSpec(
        tab_id="screener",
        group="1단계 · 의사결정 & 후보 고르기",
        short_label="04번 스크리너",
        description="전체 상장사 중 재무 안전성(생존 DNA)·저평가(밸류할인)·배당/자사주 환원력이 모두 우수한 금융/비금융 핵심 후보를 추려놓은 표입니다.",
        watch_for="'원칙 부합' + '생존DNA 통과' + '유동성 양호' 종목을 우선 보되, 피크아웃 경고가 붙은 종목은 추격 매수를 피하세요.",
        filenames=("screener_mobile_latest.html",),
    ),
    ReportSpec(
        tab_id="spc",
        group="2단계 · 위험 & 피크아웃(고점 함정) 거르기",
        short_label="SPC 공정능력·피크아웃",
        description="품질관리(SPC) 통계로 기업의 이익(ROE)·배당 여력(커버리지)이 평소 범위에서 안정적인지, 실적 정점(피크아웃) 함정은 아닌지 신호등으로 진단합니다.",
        watch_for="P_pl 1.0 이상이면 안정적이며, '피크아웃 경보'나 '하한 이탈(LCL)' 종목은 업종 잔차(업황 탓 vs 회사 자체 약세)를 함께 확인하세요.",
        filenames=("spc_report_latest.html", "spc_report.html"),
    ),
    ReportSpec(
        tab_id="even_if_not",
        group="2단계 · 위험 & 피크아웃(고점 함정) 거르기",
        short_label="21번 본업바닥 필터",
        description="'앞으로 성장 스토리(신사업 등)가 안 터져도 현재 본업 가치만으로 주가가 받쳐지는가?'를 계산해 거품·기대감 과열 종목을 걸러냅니다.",
        watch_for="초록/파랑(본업 바닥 탄탄) 종목은 안전마진이 크고, 빨강(기대감 과열) 종목은 실적 실망 시 급락 위험이 큽니다.",
        filenames=("even_if_not_report_latest.html",),
    ),
    ReportSpec(
        tab_id="first_cut",
        group="2단계 · 위험 & 피크아웃(고점 함정) 거르기",
        short_label="18번 배당삭감 전조",
        description="과거 26년간 배당을 처음 깎은 기업들이 12개월 전에 보였던 공통 적신호(현금흐름 적자·이익 급감·부채 급증)를 현재 종목과 대조합니다.",
        watch_for="전조 점수가 높거나 경보가 뜬 보유 종목은 72시간 쿨다운 후 05번 공시·IR 탭에서 일시적 부진인지 구조적 훼손인지 확인하세요.",
        filenames=("first_cut_warning_latest.html",),
    ),
    ReportSpec(
        tab_id="tone_drift",
        group="2단계 · 위험 & 피크아웃(고점 함정) 거르기",
        short_label="16번 말투변화 스캔",
        description="매년 나오는 사업보고서 문장의 분위기(자신감 vs 방어·변명·리스크 언급 증가) 변화를 분석해 숫자에 아직 안 잡힌 위험을 미리 포착합니다.",
        watch_for="전년 대비 부정·주의 톤이 급격히 늘어난 상위 종목은 향후 실적 둔화나 배당 축소 가능성을 미리 점검하세요.",
        filenames=("tone_drift_ranking_latest.html",),
    ),
    ReportSpec(
        tab_id="qualitative",
        group="3단계 · 공시·IR & 경영진 신뢰도 점검",
        short_label="05번 정성 공시·IR",
        description="금감원 OpenDART 공시 원문과 기업 IR 자료를 AI로 핵심 요약해 배당·자사주·실적·지배구조 리스크를 빠르게 훑어보는 리포트입니다.",
        watch_for="유상증자·전환사채(CB)·자사주 신탁 해지 등 '주의' 표시 공시가 떴다면 주주가치 희석 여부를 원문으로 꼭 확인하세요.",
        filenames=("qualitative_ai_report_latest.html", "qualitative_ai_mobile_latest.html"),
    ),
    ReportSpec(
        tab_id="promise_action",
        group="3단계 · 공시·IR & 경영진 신뢰도 점검",
        short_label="22번 말과 행동 추적",
        description="기업 경영진이 지난 10년간 '배당 확대·자사주 소각'을 약속한 뒤 실제로 지켰는지(말과 행동 일치도)를 추적한 성적표입니다.",
        watch_for="말만 화려하고 실제 배당·소각을 반복해서 미룬 기업은 저평가처럼 보여도 '밸류 트랩(가치 함정)'일 가능성이 높습니다.",
        filenames=("promise_vs_action_report_latest.html",),
    ),
    ReportSpec(
        tab_id="broker_bias",
        group="3단계 · 공시·IR & 경영진 신뢰도 점검",
        short_label="15번 목표가 편향",
        description="증권사 애널리스트의 목표주가가 실제 주가 대비 얼마나 과도하게 높았는지(낙관 편향)와 적중률을 종목·증권사별로 채점합니다.",
        watch_for="증권사 '매수/목표가 상향' 리포트만 보고 추격 매수하지 말고, 과거 목표가 괴리가 지나치게 컸던 종목은 보수적으로 할인해 보세요.",
        filenames=("broker_bias_latest.html",),
    ),
    ReportSpec(
        tab_id="ir_deep",
        group="3단계 · 공시·IR & 경영진 신뢰도 점검",
        short_label="13번 IR·뉴스 심층",
        description="기업 IR PDF 발표 자료와 주요 실적 뉴스에서 핵심 수치·사업 방향·주주환원 코멘트를 모아 정리한 심층 브리핑입니다.",
        watch_for="실적 발표 직후 경영진이 제시한 연간 가이던스(목표치)와 주주환원율(TSR) 정책 변화가 핵심 포인트입니다.",
        filenames=("ir_deep_report_latest.html",),
    ),
    ReportSpec(
        tab_id="tax_location",
        group="4단계 · 계좌 배치 · 세금 & 우선주 최적화",
        short_label="20번 4계좌 절세",
        description="연금저축·IRP·ISA·일반 위탁계좌 4곳에 어떤 자산을 넣어야 배당소득세·건보료·금융소득종합과세(세금절벽)를 최소화할지 계산합니다.",
        watch_for="매년 1월 위탁계좌에서 ISA·연금계좌로 이체할 금액과 세금절벽(금융소득 연 2,000만 원) 여유분을 점검하세요.",
        filenames=("asset_location_tax_latest.html",),
    ),
    ReportSpec(
        tab_id="preferred",
        group="4단계 · 계좌 · 세금 & 우선주 최적화",
        short_label="우선주 괴리율",
        description="의결권이 없는 대신 배당수익률이 높은 우량 우선주와 보통주의 10년 주가·배당 격차(괴리율)를 비교해 더 유리한 매수 시점을 판독합니다.",
        watch_for="우선주가 보통주보다 역사적 평균 대비 훨씬 싸게(괴리율 확대) 거래될 때가 배당수익률 확보에 유리합니다.",
        filenames=("preferred_tracker_mobile_latest.html", "preferred_tracker_report_latest.html"),
    ),
)

ARCHIVE_SPECS: tuple[ReportSpec, ...] = (
    ReportSpec(
        tab_id="backtest_summary",
        group="1부 · 장기 전략 백테스트 검증",
        short_label="06~11번 백테스트 총괄",
        description="현재 사용 중인 배당성장주 선별 원칙을 과거 한국·미국 시장 데이터에 적용했을 때 장기 수익률과 방어력이 어땠는지 종합 정리한 근거 보고서입니다.",
        watch_for="전략이 단기적으로 부진해 흔들릴 때 '왜 이 원칙(저PER·생존DNA·분산상한)을 지키는지' 데이터 근거를 재확인하세요.",
        filenames=("backtest_final_summary_mobile_latest.html",),
    ),
    ReportSpec(
        tab_id="stress_test",
        group="1부 · 장기 전략 백테스트 검증",
        short_label="6대 위기 스트레스",
        description="IMF·금융위기·코로나 등 역대 6대 폭락장에서 배당 포트폴리오가 최대 얼마나 빠졌고, 배당금 재투자로 회복하는 데 몇 년 걸렸는지 검증합니다.",
        watch_for="폭락장에서도 주가보다 배당 현금흐름이 훨씬 덜 줄어든다는 점과 최대 낙폭(MDD) 감내 범위를 미리 숙지해 두세요.",
        filenames=("stress_test_report_latest.html",),
    ),
    ReportSpec(
        tab_id="promise_10y",
        group="1부 · 장기 전략 백테스트 검증",
        short_label="17번 10년 약속이행",
        description="100개 상장사의 10년치 사업보고서 주주환원 약속(949건)이 실제로 이듬해 배당 증가·자사주 소각으로 이어졌는지 실증 분석한 연구입니다.",
        watch_for="약속을 꾸준히 지킨 기업군과 지키지 않은 기업군의 장기 주가·배당 격차를 확인해 종목 선별의 신뢰도를 높이세요.",
        filenames=("promise_10y_backtest_latest.html",),
    ),
    ReportSpec(
        tab_id="domino",
        group="2부 · 구조 리스크 & 현금흐름 · 심리 시뮬레이션",
        short_label="14번 도미노 네트워크",
        description="종목 간 공급망·지배구조·금리/환율 연결고리를 지도로 그려, 한 업종이나 거시 변수가 흔들릴 때 연쇄 타격을 입는 종목을 미리 파악합니다.",
        watch_for="내 보유 종목들이 겉보기엔 다른 업종 같아도 같은 리스크(금리·수출·원자재)에 쏠려 있지 않은지 편입 전 점검하세요.",
        filenames=("domino_network_latest.html",),
    ),
    ReportSpec(
        tab_id="cashflow",
        group="2부 · 구조 리스크 & 현금흐름 · 심리 시뮬레이션",
        short_label="10년 현금흐름 시뮬",
        description="매년 배당금을 재투자하고 절세 계좌를 활용했을 때 10년 뒤 세후 월 배당 현금흐름이 어떻게 불어나는지 복리 경로를 시뮬레이션합니다.",
        watch_for="주가 등락보다 '매년 늘어나는 세후 배당금 곡선'에 집중하면 장기 투자를 흔들리지 않고 유지하는 데 큰 도움이 됩니다.",
        filenames=("cashflow_sim_report_latest.html",),
    ),
    ReportSpec(
        tab_id="crash_game",
        group="2부 · 구조 리스크 & 현금흐름 · 심리 시뮬레이션",
        short_label="19번 폭락장 심리게임",
        description="과거 21년 시장 데이터 중 무작위 10년을 뽑아 폭락·횡보·반등 상황에서 직접 매수/보유/매도를 선택해 보는 실전 멘탈 훈련 게임입니다.",
        watch_for="공포에 팔았을 때와 원칙대로 버텼을 때의 최종 자산 차이를 직접 체험해 폭락장 패닉 매도를 예방하세요.",
        filenames=("crash_survival_game.html",),
    ),
)

OPERATIONAL_GLOSSARY: tuple[tuple[str, str], ...] = (
    ("생존 DNA (04번)", "이익·현금흐름·부채·배당 지속성을 통과해 위기에도 살아남을 체력이 검증된 기업 조건"),
    ("밸류할인", "기업의 내재가치·역사적 평균 대비 현재 주가가 얼마나 싸게 거래되는지 보여주는 저평가 여유분"),
    ("SPC · 피크아웃", "품질관리 통계로 실적 안정성을 재고, 경기민감주가 실적 꼭지(고점)에서 꺾이는 함정을 미리 경고하는 진단"),
    ("본업바닥 EPV (21번)", "미래 성장 기대감을 빼고 현재 본업 이익만으로 계산한 보수적 기업 가치(안전마진 바닥)"),
    ("배당삭감 전조 (18번)", "과거 배당을 처음 깎은 기업들이 1년 전 공통으로 보였던 재무 적신호(현금흐름 악화·이익 급감 등)"),
    ("세금절벽 (20번)", "이자·배당 금융소득이 연 2,000만 원을 넘어 종합과세·건강보험료 부담이 급증하는 구간"),
)

ARCHIVE_GLOSSARY: tuple[tuple[str, str], ...] = (
    ("백테스트", "투자 원칙을 과거 수십 년 실제 주가·재무 데이터에 대입해 수익률과 위험을 미리 검증하는 작업"),
    ("MDD (최대 낙폭)", "고점 대비 저점까지 가장 크게 빠졌던 하락률 — 내가 버틸 수 있는 심리적 한계를 가늠하는 지표"),
    ("스트레스 테스트", "IMF·금융위기·코로나 같은 극단적 폭락 시나리오에서 포트폴리오가 얼마나 버티는지 점검"),
    ("도미노 리스크", "금리·환율·공급망으로 연결된 종목들이 위기 때 동시에 무너지는 연쇄 하락 위험"),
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
    beginner_steps: tuple[str, ...],
    glossary: tuple[tuple[str, str], ...],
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
                    "watch_for": spec.watch_for,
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
                "watch_for": spec.watch_for,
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

    steps_html = "".join(f"<li>{html.escape(step)}</li>" for step in beginner_steps)
    glossary_html = "".join(
        f'<div class="gloss-item"><strong>{html.escape(term)}</strong><span>{html.escape(meaning)}</span></div>'
        for term, meaning in glossary
    )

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
                  <p class="card-watch"><strong>핵심 포인트:</strong> {html.escape(e['watch_for'])}</p>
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
        {
            e["tab_id"]: {
                "title": e["short_label"],
                "doc_title": e["doc_title"],
                "date": e["doc_date"],
                "description": e["description"],
                "watch_for": e["watch_for"],
            }
            for e in entries
        }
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
    .tab-guide {{ display: none; background: #f8fafc; border-bottom: 1px solid var(--border); padding: 9px 14px; font-size: 12.5px; color: #334155; flex-shrink: 0; }}
    .tab-guide.visible {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }}
    .tab-guide-text {{ line-height: 1.5; }}
    .tab-guide-text strong {{ color: var(--accent); }}
    .tab-guide-watch {{ display: block; margin-top: 2px; color: #475569; font-size: 12px; }}
    .guide-toggle-btn {{ flex-shrink: 0; padding: 4px 9px; border-radius: 6px; border: 1px solid var(--border); background: #ffffff; color: #475569; font-size: 11.5px; font-weight: 700; cursor: pointer; }}
    .workspace {{ flex: 1 1 auto; min-height: 0; position: relative; overflow: hidden; }}
    .home-pane {{ height: 100%; overflow-y: auto; padding: 18px 16px 40px; }}
    .home-inner {{ max-width: 1120px; margin: 0 auto; }}
    .hero {{ background: var(--surface); border: 1px solid var(--border); border-left: 5px solid var(--accent); border-radius: 14px; padding: 16px 18px; margin-bottom: 16px; }}
    .hero p {{ font-size: 13.5px; color: #374151; line-height: 1.55; margin-top: 6px; }}
    .hero .tip {{ font-size: 12.5px; color: var(--accent); font-weight: 700; margin-top: 8px; }}
    .guide-box {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 14px 18px; margin-bottom: 20px; }}
    .guide-box summary {{ cursor: pointer; font-weight: 800; font-size: 14px; color: var(--accent); list-style: none; display: flex; align-items: center; justify-content: space-between; }}
    .guide-box summary::-webkit-details-marker {{ display: none; }}
    .guide-box summary::after {{ content: "접기 ▲"; font-size: 12px; font-weight: 600; color: var(--muted); }}
    .guide-box:not([open]) summary::after {{ content: "펼치기 ▼"; }}
    .guide-cols {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 14px; margin-top: 12px; }}
    .guide-col {{ background: #f8fafc; border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; }}
    .guide-col h3 {{ font-size: 13px; font-weight: 800; color: #0f172a; margin-bottom: 8px; }}
    .guide-col ol {{ padding-left: 18px; font-size: 12.5px; color: #334155; line-height: 1.6; }}
    .guide-col ol li {{ margin-bottom: 4px; }}
    .gloss-list {{ display: flex; flex-direction: column; gap: 6px; }}
    .gloss-item {{ font-size: 12px; color: #334155; line-height: 1.48; }}
    .gloss-item strong {{ color: #0f172a; margin-right: 6px; }}
    .group-section {{ margin-bottom: 22px; }}
    .group-title {{ font-size: 14px; font-weight: 800; color: var(--accent); margin-bottom: 10px; letter-spacing: 0.02em; }}
    .card-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(275px, 1fr)); gap: 12px; }}
    .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px; display: flex; flex-direction: column; gap: 8px; }}
    .card.unavailable {{ opacity: 0.58; }}
    .card-top {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }}
    .card-title {{ font-size: 14px; font-weight: 800; }}
    .badge {{ font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 999px; white-space: nowrap; }}
    .badge.ok {{ background: #ecfdf5; color: #065f46; border: 1px solid #a7f3d0; }}
    .badge.miss {{ background: #f3f4f6; color: #6b7280; }}
    .card-desc {{ font-size: 12.5px; color: #374151; line-height: 1.5; }}
    .card-watch {{ font-size: 12px; color: #475569; background: #f8fafc; border-left: 3px solid var(--accent); padding: 6px 8px; border-radius: 6px; line-height: 1.45; }}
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
      .tab-guide {{ padding: 8px 10px; font-size: 12px; }}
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
          <button id="guideShowBtn" class="popout-btn" type="button" title="현재 탭 설명 배너 다시 보기">? 설명</button>
          <button id="popoutBtn" class="popout-btn" type="button" title="현재 탭을 새 창에서 크게 보기">↗ 새 탭</button>
        </div>
      </div>
      <nav class="tab-bar" role="tablist" aria-label="리포트 탭">
        {"".join(nav_buttons_html)}
      </nav>
    </header>

    <div id="tabGuide" class="tab-guide" aria-live="polite">
      <div class="tab-guide-text">
        <strong id="tabGuideTitle"></strong> — <span id="tabGuideDesc"></span>
        <span id="tabGuideWatch" class="tab-guide-watch"></span>
      </div>
      <button id="guideHideBtn" class="guide-toggle-btn" type="button">설명 숨기기</button>
    </div>

    <main class="workspace">
      <div id="homePane" class="home-pane">
        <div class="home-inner">
          <div class="hero">
            <strong>{html.escape(subtitle)}</strong>
            <p class="tip">{html.escape(usage_tip)}</p>
          </div>

          <details class="guide-box" open>
            <summary>처음 보는 사람을 위한 1분 사용 설명서 &amp; 핵심 용어 사전</summary>
            <div class="guide-cols">
              <div class="guide-col">
                <h3>어떻게 읽으면 되나요? (순서 안내)</h3>
                <ol>{steps_html}</ol>
              </div>
              <div class="guide-col">
                <h3>자주 나오는 핵심 용어 (쉬운 뜻)</h3>
                <div class="gloss-list">{glossary_html}</div>
              </div>
            </div>
          </details>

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
      const guideShowBtn = document.getElementById("guideShowBtn");
      const guideHideBtn = document.getElementById("guideHideBtn");
      const tabGuide = document.getElementById("tabGuide");
      const tabGuideTitle = document.getElementById("tabGuideTitle");
      const tabGuideDesc = document.getElementById("tabGuideDesc");
      const tabGuideWatch = document.getElementById("tabGuideWatch");
      const tabBtns = Array.from(document.querySelectorAll(".tab-btn"));
      const frames = new Map();
      let currentTab = "home";
      let guideDismissed = false;

      function syncGuideBanner() {{
        if (currentTab === "home" || !meta[currentTab]) {{
          tabGuide.classList.remove("visible");
          guideShowBtn.classList.remove("visible");
          return;
        }}
        const info = meta[currentTab];
        tabGuideTitle.textContent = info.title || currentTab;
        tabGuideDesc.textContent = info.description || "";
        tabGuideWatch.textContent = info.watch_for ? "핵심 포인트: " + info.watch_for : "";
        if (guideDismissed) {{
          tabGuide.classList.remove("visible");
          guideShowBtn.classList.add("visible");
        }} else {{
          tabGuide.classList.add("visible");
          guideShowBtn.classList.remove("visible");
        }}
      }}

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
          syncGuideBanner();
          return;
        }}

        homePane.style.display = "none";
        frameHost.classList.add("active");
        popoutBtn.classList.add("visible");
        syncGuideBanner();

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

      guideHideBtn.addEventListener("click", () => {{
        guideDismissed = true;
        syncGuideBanner();
      }});

      guideShowBtn.addEventListener("click", () => {{
        guideDismissed = false;
        syncGuideBanner();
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
        subtitle="배당성장주 투자에서 '무엇을 살지 · 언제 조심할지 · 어느 계좌에 넣을지'를 이 파일 하나로 순서대로 확인할 수 있는 실전 대시보드입니다.",
        accent_hex="#0f766e",
        usage_tip="처음 보셔도 걱정하지 마세요. 상단 탭을 왼쪽에서 오른쪽 순서대로 눌러 보시거나, 아래 카드의 '바로 열기'를 누르면 각 화면 맨 위에 쉬운 설명 배너가 함께 뜹니다.",
        beginner_steps=(
            "1단계(의사결정·후보): 플레이북으로 기본 원칙을 확인하고, '04번 스크리너'에서 조건을 통과한 후보 종목을 고릅니다.",
            "2단계(위험·피크아웃): 고른 종목이 고점 함정은 아닌지(SPC), 본업 가치 대비 비싸지 않은지(21번), 배당 삭감 조짐은 없는지(18·16번) 거릅니다.",
            "3단계(공시·신뢰도): 최근 공시(05번)와 지난 10년간 경영진이 약속을 지켰는지(22번) 확인해 나쁜 회사를 배제합니다.",
            "4단계(계좌·우선주): 최종 후보를 어느 계좌(연금·IRP·ISA·위탁)에 넣어야 세금이 가장 적은지(20번)와 우선주 유리 여부를 확인합니다.",
        ),
        glossary=OPERATIONAL_GLOSSARY,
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
        subtitle="이 투자 원칙이 과거 수십 년 실제 시장과 폭락장에서도 정말 통했는지 데이터로 증명해 둔 검증 보관함입니다.",
        accent_hex="#1d4ed8",
        usage_tip="평소 매매할 때는 '01_실전_통합_대시보드'만 보셔도 됩니다. 이 파일은 연 1회 점검하거나 폭락장에서 마음이 흔들릴 때 열어보세요.",
        beginner_steps=(
            "1부(장기 전략 검증): '06~11번 백테스트 총괄'에서 장기 성과를 보고, '6대 위기 스트레스'로 폭락장 최대 낙폭을 확인합니다.",
            "약속이행 실증(17번): 주주환원 약속을 지키는 기업에 투자하는 것이 왜 통계적으로 유리한지 근거를 확인합니다.",
            "2부(구조·현금흐름·심리): '14번 도미노'로 연쇄 위험을, '현금흐름 시뮬'로 10년 뒤 배당 성장을, '19번 게임'으로 폭락장 멘탈을 점검합니다.",
        ),
        glossary=ARCHIVE_GLOSSARY,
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
