#!/usr/bin/env python3
"""관심종목 공시·IR 자동 수집 및 Gemini 3줄 요약 파이프라인.

지원 모드:
1. 기본(OpenDART 자동 수집): DART_API_KEY + GEMINI_API_KEY 환경변수로 최근 90일 공시 수집·요약
2. Colab/Drive 번들 연동(--bundle): 기존 qualitative_raw_bundle_latest.json(.gz)의
   DART 원문 및 IR 발췌 데이터를 재사용해 중복 없이 신규 항목만 3줄 요약·병합
3. Mock 검증(--mock): API 키 없이 샘플 3건으로 docs/data/research.json 생성·검증
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import html
import io
import json
import os
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    import requests
except ImportError:  # pragma: no cover - allows --mock/unit tests without requests
    requests = None  # type: ignore[assignment]

KST = timezone(timedelta(hours=9))
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WATCHLIST_PATH = REPO_ROOT / "docs" / "data" / "watchlist.json"
DEFAULT_RESEARCH_PATH = REPO_ROOT / "docs" / "data" / "research.json"

DART_CORP_CODE_URL = "https://opendart.fss.or.kr/api/corpCode.xml"
DART_LIST_URL = "https://opendart.fss.or.kr/api/list.json"
DART_DOCUMENT_URL = "https://opendart.fss.or.kr/api/document.xml"
DART_VIEWER_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"

LOOKBACK_DAYS = 90
MAX_ITEMS = 300
MAX_DOC_CHARS = 4500
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
FALLBACK_SUMMARY = ["AI 요약 대기 중 - 원문 링크를 확인하세요."]

ALLOWED_CATEGORIES = ("배당", "자사주", "실적", "IR", "지배구조", "기타")
ALLOWED_SENTIMENTS = ("호재", "중립", "주의")

INCLUDE_KEYWORDS = (
    "배당",
    "자기주식",
    "소각",
    "영업(잠정)실적",
    "매출액또는손익구조",
    "기업설명회",
    "IR",
    "사업보고서",
    "반기보고서",
    "분기보고서",
    "기업가치 제고",
    "밸류업",
    "주요사항보고서",
    "공정공시",
)

EXCLUDE_KEYWORDS = (
    "임원ㆍ주요주주특정증권등소유상황보고서",
    "주식등의대량보유상황보고서",
    "의결권대리행사",
    "기업설명회(IR)개최",
    "자회사의주요경영사항",
    "주주명부폐쇄",
    "조건부자본증권",
    "자기주식취득결과보고서",
    "수시공시의무관련사항",
)

# Public 저장소 보호: 개인 자산·포지션 필드가 결과에 포함되지 않도록 명시적 차단
FORBIDDEN_PERSONAL_KEYS = frozenset(
    {
        "role",
        "quantity",
        "shares",
        "qty",
        "avg_price",
        "purchase_price",
        "buy_price",
        "weight",
        "valuation",
        "amount",
        "보유수량",
        "매수가",
        "평단가",
        "비중",
        "평가금액",
    }
)


def _normalize_title(text: str) -> str:
    """공백·가운뎃점 변형을 정규화해 키워드 매칭 안정성을 높인다."""
    s = (text or "").replace("·", "ㆍ").replace("•", "ㆍ")
    return re.sub(r"\s+", "", s).lower()


def is_target_disclosure(report_nm: str) -> bool:
    """배당성장주 관점 핵심 공시 여부를 판별한다. 제외 키워드가 항상 우선한다."""
    if not report_nm or not report_nm.strip():
        return False

    norm_title = _normalize_title(report_nm)
    for kw in EXCLUDE_KEYWORDS:
        if kw in report_nm or _normalize_title(kw) in norm_title:
            return False

    for kw in INCLUDE_KEYWORDS:
        if kw.lower() == "ir":
            # 'IR'은 영문 단어 경계 또는 한글 인접('실적발표IR', 'IR자료')을 허용하되
            # 무관한 영단어 내부(예: 'first', 'third') 오탐을 방지한다.
            if re.search(r"(?<![A-Za-z])IR(?![A-Za-z])", report_nm, re.IGNORECASE):
                return True
        elif kw in report_nm or _normalize_title(kw) in norm_title:
            return True

    return False


def infer_category(report_nm: str, source_hint: str = "") -> str:
    """제목·출처 기반으로 허용된 6개 카테고리 중 하나를 추론한다."""
    text = f"{report_nm} {source_hint}"
    norm = _normalize_title(text)
    if "배당" in norm:
        return "배당"
    if "자기주식" in norm or "자사주" in norm or "소각" in norm:
        return "자사주"
    if any(k in norm for k in ("실적", "매출액또는손익구조", "사업보고서", "반기보고서", "분기보고서")):
        return "실적"
    if "기업설명회" in norm or "밸류업" in norm or "기업가치제고" in norm or re.search(
        r"(?<![A-Za-z])IR(?![A-Za-z])", text, re.IGNORECASE
    ):
        return "IR"
    if any(k in norm for k in ("지배구조", "합병", "분할", "최대주주", "주주총회", "유상증자", "전환사채")):
        return "지배구조"
    return "기타"


def format_rcept_dt(raw_dt: str) -> str:
    """YYYYMMDD 또는 YYYY-MM-DD 문자열을 YYYY-MM-DD로 정규화한다."""
    digits = re.sub(r"[^0-9]", "", raw_dt or "")
    if len(digits) >= 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return (raw_dt or "").strip()


def sanitize_url(url: str) -> str:
    """http/https 공개 URL만 허용하고 로컬/비공개 경로는 제거한다."""
    u = (url or "").strip()
    if u.startswith("https://") or u.startswith("http://"):
        return u
    return ""


def parse_corp_code_zip(zip_bytes: bytes) -> dict[str, str]:
    """OpenDART corpCode.xml ZIP 바이트를 메모리에서 바로 파싱해 stock_code -> corp_code 매핑을 반환한다."""
    mapping: dict[str, str] = {}
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        xml_names = [n for n in zf.namelist() if n.lower().endswith(".xml")]
        if not xml_names:
            return mapping
        with zf.open(xml_names[0]) as xml_file:
            root = ET.parse(xml_file).getroot()
            for item in root.findall("list"):
                stock_code = (item.findtext("stock_code") or "").strip()
                corp_code = (item.findtext("corp_code") or "").strip()
                if stock_code and corp_code:
                    mapping[stock_code] = corp_code
    return mapping


def fetch_corp_code_map(api_key: str, timeout: int = 60) -> dict[str, str]:
    """OpenDART corpCode.xml ZIP을 메모리로 내려받아 매핑 테이블을 생성한다."""
    if requests is None:
        raise RuntimeError("requests 패키지가 설치되어 있지 않습니다.")
    resp = requests.get(DART_CORP_CODE_URL, params={"crtfc_key": api_key}, timeout=timeout)
    resp.raise_for_status()
    return parse_corp_code_zip(resp.content)


def fetch_dart_disclosures(
    api_key: str,
    corp_code: str,
    bgn_de: str,
    end_de: str,
    timeout: int = 30,
) -> list[dict[str, Any]]:
    """OpenDART list.json에서 특정 종목의 공시 목록을 페이지네이션으로 조회한다.

    status == '013'(조회된 데이터 없음)은 에러가 아니라 정상 빈 결과로 처리한다.
    """
    if requests is None:
        raise RuntimeError("requests 패키지가 설치되어 있지 않습니다.")

    all_rows: list[dict[str, Any]] = []
    page_no = 1
    while True:
        params = {
            "crtfc_key": api_key,
            "corp_code": corp_code,
            "bgn_de": bgn_de,
            "end_de": end_de,
            "page_no": page_no,
            "page_count": 100,
        }
        resp = requests.get(DART_LIST_URL, params=params, timeout=timeout)
        resp.raise_for_status()
        payload = resp.json()
        status = str(payload.get("status", ""))

        if status == "013":
            return []
        if status != "000":
            print(
                f"[WARN] DART list.json 오류 (corp_code={corp_code}, status={status}): "
                f"{payload.get('message', '')}",
                file=sys.stderr,
            )
            return all_rows

        rows = payload.get("list") or []
        all_rows.extend(rows)

        total_page = int(payload.get("total_page") or 1)
        if page_no >= total_page or not rows:
            break
        page_no += 1

    return all_rows


def extract_text_from_document_zip(zip_bytes: bytes, max_chars: int = MAX_DOC_CHARS) -> str:
    """OpenDART document.xml ZIP 바이트에서 디스크 저장 없이 텍스트만 발췌한다."""
    chunks: list[str] = []
    total_len = 0
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            xml_files = sorted(
                (n for n in zf.namelist() if n.lower().endswith((".xml", ".html", ".htm"))),
                key=lambda n: len(n),
            )
            for name in xml_files:
                raw = zf.read(name)
                decoded = ""
                for enc in ("utf-8", "euc-kr", "cp949"):
                    try:
                        decoded = raw.decode(enc)
                        break
                    except UnicodeDecodeError:
                        continue
                if not decoded:
                    decoded = raw.decode("utf-8", errors="ignore")
                # 스타일/스크립트 제거 후 태그 스트립
                cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", decoded, flags=re.I | re.S)
                cleaned = re.sub(r"<[^>]+>", " ", cleaned)
                cleaned = html.unescape(cleaned)
                cleaned = re.sub(r"\s+", " ", cleaned).strip()
                if cleaned:
                    chunks.append(cleaned)
                    total_len += len(cleaned)
                if total_len >= max_chars:
                    break
    except zipfile.BadZipFile:
        return ""
    return "\n".join(chunks)[:max_chars].strip()


def fetch_dart_document_text(api_key: str, rcept_no: str, timeout: int = 30) -> str:
    """공시 원문 ZIP을 메모리에서 읽어 텍스트만 추출한다. 실패 시 빈 문자열 반환."""
    if requests is None or not api_key or not rcept_no:
        return ""
    try:
        resp = requests.get(
            DART_DOCUMENT_URL,
            params={"crtfc_key": api_key, "rcept_no": rcept_no},
            timeout=timeout,
        )
        if resp.status_code != 200 or not resp.content.startswith(b"PK"):
            return ""
        return extract_text_from_document_zip(resp.content)
    except Exception:
        return ""


def normalize_llm_result(raw: dict[str, Any], report_nm: str, source_hint: str = "") -> dict[str, Any]:
    """LLM 응답을 고정 스키마(category, sentiment, summary 3줄 배열)로 정규화한다."""
    category = str(raw.get("category") or "").strip()
    if category not in ALLOWED_CATEGORIES:
        category = infer_category(report_nm, source_hint)

    sentiment = str(raw.get("sentiment") or "").strip()
    if sentiment not in ALLOWED_SENTIMENTS:
        sentiment = "중립"

    raw_summary = raw.get("summary")
    lines: list[str] = []
    if isinstance(raw_summary, list):
        lines = [str(x).strip() for x in raw_summary if str(x).strip()]
    elif isinstance(raw_summary, str) and raw_summary.strip():
        lines = [ln.strip(" -•·") for ln in raw_summary.splitlines() if ln.strip()]

    if not lines:
        lines = list(FALLBACK_SUMMARY)
    else:
        lines = lines[:3]

    return {
        "category": category,
        "sentiment": sentiment,
        "summary": lines,
    }


def _format_krw_amount(raw_num: str) -> str:
    """원 단위 숫자 문자열을 조/억원 단위로 읽기 쉽게 변환한다."""
    digits = re.sub(r"[^0-9]", "", raw_num or "")
    if not digits:
        return raw_num.strip()
    val = int(digits)
    if val >= 10**12:
        return f"{val / 10**12:,.2f}조원"
    if val >= 10**8:
        return f"{val / 10**8:,.1f}억원"
    if val >= 10**4:
        return f"{val / 10**4:,.0f}만원"
    return f"{val:,}원"


def _compact_spaces(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _extract_field(text: str, pattern: str) -> str:
    m = re.search(pattern, text, re.IGNORECASE)
    if not m:
        return ""
    val = _compact_spaces(m.group(1))
    return "" if val in ("-", "—", "해당없음", "미해당") else val


def _extract_meaningful_sentences(text: str, limit: int = 3) -> list[str]:
    """보일러플레이트·면책조항·주소/전화 등을 제외하고 핵심 문장을 최대 limit개 발췌한다."""
    skip_markers = (
        "금융감독원장",
        "작성책임자",
        "본점소재지",
        "대표이사",
        "배경 사진",
        "외부감사인의 회계",
        "예측정보",
        "양지하시기 바랍니다",
        "한국채택국제회계기준",
        "유의사항",
        "목차",
        "전 화",
        "전화",
        "홈페이지",
        "공정거래위원회 신고대상",
        "사외이사 참석여부",
        "독립(사외)이사",
        "신고의무 사항",
        "과거가 아닌 미래",
        "불확실성에는",
        "달라질 수 있",
        "향후 변경될 수",
        "표현상으로는",
        "중대한 차이가",
        "수원시",
        "특별시",
        "광역시",
        "경기도",
        "도로명",
        "우편번호",
        "기재정정",
        "적자전환 시",
    )
    cleaned = re.sub(r"\[p\.\d+\]", "\n", text or "")
    raw_lines = [ln.strip(" -•·※\t") for ln in re.split(r"[\n\r]+|(?<=\.)\s+", cleaned)]
    picked: list[str] = []
    seen: set[str] = set()
    for ln in raw_lines:
        ln = _compact_spaces(ln)
        if len(ln) < 18:
            continue
        if any(m in ln for m in skip_markers):
            continue
        # DART 상단 반복 헤더(예: '삼성전자/공시명/(2026.10.29)...') 및 전화번호 패턴 제외
        if re.search(r"/\(\d{4}\.\d{2}\.\d{2}\)", ln) or re.search(r"\d{2,3}-\d{3,4}-\d{4}", ln):
            continue
        if re.fullmatch(r"[\d\s.,:%\-+/()]+", ln):
            continue
        short = ln[:115] + ("…" if len(ln) > 115 else "")
        if short not in seen:
            seen.add(short)
            picked.append(short)
        if len(picked) >= limit:
            break
    return picked


def summarize_rule_based(
    report_nm: str,
    body_text: str = "",
    source_hint: str = "",
) -> dict[str, Any]:
    """Gemini API 없이 DART 공시·IR 원문 텍스트에서 규칙 기반으로 핵심 3줄 요약을 생성한다."""
    category = infer_category(report_nm, source_hint)
    sentiment = "중립"
    raw = (body_text or "").strip()
    if not raw:
        return {
            "category": category,
            "sentiment": sentiment,
            "summary": list(FALLBACK_SUMMARY),
        }

    flat = _compact_spaces(raw)
    norm_title = _normalize_title(report_nm)
    lines: list[str] = []

    # 1) 현금·현물배당 결정
    if category == "배당" and "배당" in norm_title:
        div_type = _extract_field(flat, r"1\.\s*배당구분\s+([가-힣A-Za-z]+배당)")
        dps_common = _extract_field(flat, r"1주당\s*배당금\s*\(원\)\s*보통주식\s*([\d,]+)")
        dps_pref = _extract_field(flat, r"1주당\s*배당금\s*\(원\).*?종류주식\s*([\d,]+)")
        yld_common = _extract_field(flat, r"시가배당률\s*\(%\)\s*보통주식\s*([\d.]+)")
        yld_pref = _extract_field(flat, r"시가배당률\s*\(%\).*?종류주식\s*([\d.]+)")
        total_amt = _extract_field(flat, r"배당금총액\s*\(원\)\s*([\d,]+)")
        record_dt = _extract_field(flat, r"배당기준일\s*(\d{4}-\d{2}-\d{2})")
        pay_dt = _extract_field(flat, r"배당금지급\s*예정일자\s*(\d{4}-\d{2}-\d{2})")

        if dps_common or dps_pref:
            parts = []
            if dps_common:
                parts.append(f"보통주 {dps_common}원" + (f"(시가배당률 {yld_common}%)" if yld_common else ""))
            if dps_pref:
                parts.append(f"우선주 {dps_pref}원" + (f"(시가배당률 {yld_pref}%)" if yld_pref else ""))
            prefix = f"{div_type} " if div_type else ""
            lines.append(f"{prefix}1주당 배당금 " + " · ".join(parts) + " 결정")
            dps_num = _parse_float(dps_common or dps_pref) or 0.0
            sentiment = "호재" if dps_num > 0 else "주의"
        if total_amt:
            lines.append(f"배당금 총액 {_format_krw_amount(total_amt)} 규모")
        date_parts = []
        if record_dt:
            date_parts.append(f"배당기준일 {record_dt}")
        if pay_dt:
            date_parts.append(f"지급예정일 {pay_dt}")
        if date_parts:
            lines.append(" · ".join(date_parts))

    # 2) 주식소각 결정
    elif "소각" in norm_title:
        cnt_common = _extract_field(flat, r"소각할\s*주식의\s*종류와\s*수\s*보통주식\s*\(?주\)?\s*([\d,]+)")
        cnt_pref = _extract_field(flat, r"소각할\s*주식의\s*종류와\s*수.*?종류주식\s*\(?주\)?\s*([\d,]+)")
        burn_amt = _extract_field(flat, r"소각예정금액\s*\(원\)\s*([\d,]+)")
        burn_dt = _extract_field(flat, r"소각\s*예정일\s*(\d{4}-\d{2}-\d{2})")
        method = _extract_field(flat, r"소각할\s*주식의\s*취득방법\s*([가-힣A-Za-z0-9\s]+?)\s*(?:7\.|소각)")

        cnt_parts = []
        if cnt_common and cnt_common != "0":
            cnt_parts.append(f"보통주 {cnt_common}주")
        if cnt_pref and cnt_pref != "0":
            cnt_parts.append(f"종류주 {cnt_pref}주")
        if cnt_parts:
            lines.append("자사주 소각 규모: " + " · ".join(cnt_parts))
        if burn_amt:
            lines.append(f"소각 예정금액 {_format_krw_amount(burn_amt)}" + (f" ({method})" if method else ""))
        if burn_dt:
            lines.append(f"소각 예정일 {burn_dt} — 발행주식수 축소로 주당가치 제고")
        if lines:
            sentiment = "호재"

    # 3) 자기주식 취득/신탁계약/취득결과
    elif category == "자사주":
        amt = _extract_field(
            flat,
            r"(?:취득예정금액|계약금액|취득가액\s*총액)\s*\(?원\)?\s*(?:보통주식\s*)?([\d,]{6,})",
        )
        shares = _extract_field(
            flat,
            r"(?:취득예정주식|취득예정수량|취득수량).*?보통주식\s*\(?주\)?\s*([\d,]+)",
        )
        period_m = re.search(
            r"(\d{4}[-년.\s]+\d{1,2}[-월.\s]+\d{1,2}일?)\s*(?:부터|~|-)\s*(\d{4}[-년.\s]+\d{1,2}[-월.\s]+\d{1,2}일?)",
            flat,
        )
        purpose = _extract_field(flat, r"(?:취득목적|계약체결\s*목적)\s*([가-힣A-Za-z0-9,\s·ㆍ()]+?)(?:\s*\d+\.|$)")

        if amt:
            lines.append(f"자기주식 관련 금액 {_format_krw_amount(amt)} 규모")
        if shares:
            lines.append(f"대상 주식수 보통주 {shares}주")
        if period_m:
            lines.append(f"진행 기간: {_compact_spaces(period_m.group(1))} ~ {_compact_spaces(period_m.group(2))}")
        if purpose and len(lines) < 3:
            lines.append(f"목적: {purpose[:80]}")
        if ("취득" in norm_title or "신탁" in norm_title) and "임직원" not in (purpose or ""):
            sentiment = "호재" if ("소각" in flat or "주주가치" in flat or "이익소각" in flat) else "중립"

    # 4) 기업가치 제고 계획 / 밸류업
    elif "기업가치제고" in norm_title or "밸류업" in norm_title:
        plan_nm = _extract_field(flat, r"1\.\s*계획서\s*명칭\s*(.+?)\s*2\.\s*주요\s*내용")
        main_body = _extract_field(flat, r"2\.\s*주요\s*내용\s*(.+?)\s*(?:3\.\s*조세특례|3\.\s*기타|$)")
        high_div = _extract_field(flat, r"고배당기업\s*여부\s*([가-힣A-Za-z]+)")
        if plan_nm:
            lines.append(f"계획서: {plan_nm[:95]}")
        if main_body:
            for sent in _extract_meaningful_sentences(main_body, limit=2):
                lines.append(sent)
        if high_div and len(lines) < 3:
            lines.append(f"조특법 고배당기업 해당 여부: {high_div}")
        if any(k in flat for k in ("50%", "상향", "확대", "소각", "TSR")):
            sentiment = "호재"

    # 5) 기업설명회(IR) 개최
    elif "기업설명회" in norm_title or (category == "IR" and "1. 일시 및 장소" in flat):
        ir_dt = _extract_field(flat, r"1\.\s*일시\s*및\s*장소\s*일시\s*(\d{4}-\d{2}-\d{2}(?:\s*\d{2}:\d{2})?)")
        ir_place = _extract_field(flat, r"1\.\s*일시\s*및\s*장소.*?장소\s+(.+?)\s*2\.\s*참가")
        ir_target = _extract_field(flat, r"2\.\s*참가\s*대상자\s*(.+?)\s*3\.\s*개최목적")
        ir_purpose = _extract_field(flat, r"3\.\s*개최목적\s*(.+?)\s*4\.\s*개최방법")
        ir_content = _extract_field(flat, r"6\.\s*주요\s*설명회내용\(요약\)\s*(.+?)\s*7\.\s*결정일자")

        if ir_dt or ir_place:
            lines.append(f"일시·장소: {ir_dt}" + (f" / {ir_place[:55]}" if ir_place else ""))
        if ir_target or ir_purpose:
            desc = (f"대상: {ir_target[:35]} · " if ir_target else "") + (ir_purpose[:75] if ir_purpose else "")
            lines.append(desc.strip(" ·"))
        if ir_content:
            lines.append(f"주요 내용: {ir_content[:105]}" + ("…" if len(ir_content) > 105 else ""))

    # 6) 영업(잠정)실적 / 매출액또는손익구조
    elif category == "실적":
        revise_reason = _extract_field(flat, r"3\.\s*정정사유\s*(.+?)\s*4\.\s*정정사항")
        if revise_reason:
            lines.append(f"정정 사유: {revise_reason[:100]}")

        # 정정 전/후 표 패턴 우선 탐색
        m_rev_yoy = re.search(
            r"전년동기대비증감율\s*\(%\)\s*-\s*매출액\(당해실적\).*?-\s*영업이익\(당해실적\).*?"
            r"([\-+]?\d+\.\d+)\s+[\-+]?\d+\.\d+\s+([\-+]?\d+\.\d+)\s+[\-+]?\d+\.\d+\s+"
            r"([\-+]?\d+\.\d+)\s+[\-+]?\d+\.\d+\s+([\-+]?\d+\.\d+)",
            flat,
        )
        yoy_sales = ""
        yoy_op = ""
        if m_rev_yoy:
            yoy_sales, yoy_op = m_rev_yoy.group(3), m_rev_yoy.group(4)
        else:
            # 일반 잠정실적·손익구조 표: 매출액/영업이익 뒤의 증감율(%) 추출 ('26.3Q 같은 분기 표기 제외)
            m_s = re.search(r"매출액[^\n]{0,60}?증감비율[^\d\-+]{0,20}([\-+]?\d+(?:\.\d+)?)", flat)
            m_o = re.search(r"영업이익[^\n]{0,60}?증감비율[^\d\-+]{0,20}([\-+]?\d+(?:\.\d+)?)", flat)
            if m_s:
                yoy_sales = m_s.group(1)
            if m_o:
                yoy_op = m_o.group(1)

        if yoy_sales or yoy_op:
            p = []
            if yoy_sales:
                p.append(f"매출액 YoY {yoy_sales}%")
            if yoy_op:
                p.append(f"영업이익 YoY {yoy_op}%")
            lines.append("전년동기 대비 실적 변동: " + " · ".join(p))
            op_val = _parse_float(yoy_op)
            if op_val is not None:
                if op_val >= 10.0:
                    sentiment = "호재"
                elif op_val <= -20.0:
                    sentiment = "주의"

        # 각주 설명('적자전환 시' 등)은 제외하고 실제 손익 변동 문구만 감지
        if re.search(r"(?:영업이익|당기순이익).{0,25}적자전환(?!\s*시)", flat):
            sentiment = "주의"
            lines.append("실적 적자전환 언급 포함 — 세부 손익 원문 확인 필요")
        elif re.search(r"(?:영업이익|당기순이익).{0,25}흑자전환(?!\s*시)", flat):
            sentiment = "호재"
            lines.append("실적 흑자전환 언급 포함 — 세부 손익 원문 확인 필요")

    # 부족한 줄은 원문 핵심 문장 발췌로 3줄까지 보강
    if len(lines) < 3:
        for sent in _extract_meaningful_sentences(raw, limit=3 - len(lines)):
            if sent not in lines:
                lines.append(sent)

    if not lines:
        lines = [f"{report_nm} 공시가 접수되었습니다. 세부 수치 및 원문은 아래 링크에서 확인하세요."]

    return {
        "category": category,
        "sentiment": sentiment,
        "summary": lines[:3],
    }


def summarize_with_gemini(
    stock_name: str,
    report_nm: str,
    rcept_dt: str,
    body_text: str = "",
    source_hint: str = "",
    api_key: str | None = None,
    model_name: str | None = None,
) -> dict[str, Any]:
    """google-genai SDK로 공시·IR을 JSON 스키마(category, sentiment, summary)로 요약한다.

    GEMINI_API_KEY가 없거나 API 호출이 실패해도 중단되지 않고,
    원문이 있으면 규칙 기반 3줄 요약을, 원문도 없으면 안내 폴백을 반환한다.
    """
    key = (api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")).strip()
    model = (model_name or os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)).strip() or DEFAULT_GEMINI_MODEL

    fallback = summarize_rule_based(report_nm=report_nm, body_text=body_text, source_hint=source_hint)

    if not key:
        return fallback

    try:
        from google import genai
        from google.genai import types
    except ImportError:
        print("[WARN] google-genai 패키지가 없어 규칙 기반 요약을 저장합니다.", file=sys.stderr)
        return fallback

    excerpt = (body_text or "").strip()[:MAX_DOC_CHARS]
    prompt = (
        "너는 한국 배당성장주 투자자를 위한 공시·IR 전문 애널리스트다.\n"
        "반드시 아래 JSON 스키마로만 응답하고, 제공된 제목과 원문 발췌에 없는 수치는 절대 지어내지 마라.\n"
        "{\n"
        '  "category": "배당" | "자사주" | "실적" | "IR" | "지배구조" | "기타",\n'
        '  "sentiment": "호재" | "중립" | "주의",\n'
        '  "summary": ["핵심 1줄", "핵심 2줄", "핵심 3줄"]\n'
        "}\n"
        "- summary는 한국어 3줄 배열로, 배당금·시가배당률·자사주 매입/소각·실적 변화·주주환원 관점을 간결히 정리하라.\n"
        "- 원문 발췌가 비어 있으면 제목 기준으로 확인 가능한 사실만 간결히 정리하고 원문 확인을 안내하라.\n\n"
        f"[종목명] {stock_name}\n"
        f"[일자] {rcept_dt}\n"
        f"[공시/자료명] {report_nm}\n"
        f"[출처 유형] {source_hint or 'DART 공시'}\n"
        f"[원문 발췌]\n{excerpt if excerpt else '(원문 발췌 없음 - 제목 기준 요약)'}"
    )

    try:
        client = genai.Client(api_key=key)
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.2,
            ),
        )
        raw_text = (getattr(response, "text", None) or "").strip()
        if not raw_text:
            return fallback
        parsed = json.loads(raw_text)
        if not isinstance(parsed, dict):
            return fallback
        return normalize_llm_result(parsed, report_nm, source_hint)
    except Exception as exc:
        print(f"[WARN] Gemini 요약 실패 ({stock_name} / {report_nm}): {exc}", file=sys.stderr)
        return fallback


def load_watchlist(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("watchlist.json은 배열 형식이어야 합니다.")
    return data


def load_existing_research(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"updated_at": "", "items": []}
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data
    except Exception as exc:
        print(f"[WARN] 기존 research.json 읽기 실패, 새로 초기화합니다: {exc}", file=sys.stderr)
    return {"updated_at": "", "items": []}


def sanitize_item(item: dict[str, Any]) -> dict[str, Any]:
    """고정 스키마 필드만 유지하고 개인 자산 관련 키가 절대 남지 않도록 정제한다."""
    summary = item.get("summary")
    if not isinstance(summary, list) or not summary:
        summary = list(FALLBACK_SUMMARY)
    else:
        summary = [str(s).strip() for s in summary if str(s).strip()][:3] or list(FALLBACK_SUMMARY)

    category = str(item.get("category") or "기타")
    if category not in ALLOWED_CATEGORIES:
        category = infer_category(str(item.get("report_nm") or ""))

    sentiment = str(item.get("sentiment") or "중립")
    if sentiment not in ALLOWED_SENTIMENTS:
        sentiment = "중립"

    cleaned = {
        "rcept_no": str(item.get("rcept_no") or "").strip(),
        "stock_name": str(item.get("stock_name") or "").strip(),
        "stock_code": str(item.get("stock_code") or "").strip(),
        "rcept_dt": format_rcept_dt(str(item.get("rcept_dt") or "")),
        "report_nm": str(item.get("report_nm") or "").strip(),
        "category": category,
        "sentiment": sentiment,
        "summary": summary,
        "url": sanitize_url(str(item.get("url") or "")),
    }
    for forbidden in FORBIDDEN_PERSONAL_KEYS:
        cleaned.pop(forbidden, None)
    return cleaned


def merge_and_trim_items(
    existing_items: list[dict[str, Any]],
    new_items: list[dict[str, Any]],
    max_items: int = MAX_ITEMS,
) -> tuple[list[dict[str, Any]], int]:
    """rcept_no 기준으로 중복을 제거하고 최신순 정렬 후 최대 max_items건만 유지한다."""
    by_id: dict[str, dict[str, Any]] = {}
    for raw in existing_items:
        item = sanitize_item(raw)
        if item["rcept_no"]:
            by_id[item["rcept_no"]] = item

    added_count = 0
    for raw in new_items:
        item = sanitize_item(raw)
        rid = item["rcept_no"]
        if not rid or rid in by_id:
            continue
        by_id[rid] = item
        added_count += 1

    sorted_items = sorted(
        by_id.values(),
        key=lambda x: (x["rcept_dt"], x["rcept_no"]),
        reverse=True,
    )
    return sorted_items[:max_items], added_count


def save_research(path: Path, items: list[dict[str, Any]], updated_at: str | None = None) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": updated_at or datetime.now(KST).isoformat(timespec="seconds"),
        "items": [sanitize_item(it) for it in items],
    }
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return payload


def make_ir_rcept_no(stock_code: str, doc_date: str, ref: str, title: str) -> str:
    """DART 접수번호가 없는 IR 자료에 대해 결정적(deterministic) 고유 ID를 생성한다."""
    dt_digits = re.sub(r"[^0-9]", "", doc_date or "")[:8] or "00000000"
    digest = hashlib.sha1(f"{stock_code}|{ref}|{title}".encode("utf-8")).hexdigest()[:8]
    return f"IR-{dt_digits}-{digest}"


def load_colab_bundle(bundle_path: Path) -> dict[str, Any]:
    """Colab/Drive의 qualitative_raw_bundle_latest.json(.gz) 파일을 읽는다."""
    if str(bundle_path).endswith(".gz"):
        with gzip.open(bundle_path, "rt", encoding="utf-8") as f:
            data = json.load(f)
    else:
        with bundle_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("번들 파일은 ticker를 키로 갖는 JSON 객체여야 합니다.")
    return data


def collect_from_bundle(
    bundle_path: Path,
    watchlist: list[dict[str, str]],
    existing_ids: set[str],
    all_bundle_stocks: bool = False,
    sleep_sec: float = 0.0,
) -> list[dict[str, Any]]:
    """기존 Colab/Drive 수집 번들에서 신규 공시·IR만 추출해 3줄 요약한다.

    주의: 번들의 `role`(보유중/관심) 등 개인 포지션 정보는 일절 사용하지 않는다.
    """
    bundle = load_colab_bundle(bundle_path)

    # dart_stock_code / stock_code -> watchlist 항목 매핑 (예: 005930 -> 삼성전자우 005935)
    watch_by_code: dict[str, dict[str, str]] = {}
    for w in watchlist:
        if w.get("dart_stock_code"):
            watch_by_code[w["dart_stock_code"]] = w
        if w.get("stock_code"):
            watch_by_code[w["stock_code"]] = w

    new_items: list[dict[str, Any]] = []
    seen_ids = set(existing_ids)

    for ticker, entry in bundle.items():
        if not isinstance(entry, dict):
            continue
        matched = watch_by_code.get(ticker)
        if not matched and not all_bundle_stocks:
            continue

        stock_name = matched["name"] if matched else str(entry.get("name") or ticker)
        stock_code = matched["stock_code"] if matched else str(entry.get("ticker") or ticker)

        for doc in entry.get("docs") or []:
            if not isinstance(doc, dict):
                continue
            source_type = str(doc.get("source_type") or "")
            title = str(doc.get("title") or "").strip()
            doc_date = format_rcept_dt(str(doc.get("date") or ""))
            ref = str(doc.get("ref") or "").strip()
            raw_url = str(doc.get("url") or "").strip()
            body_text = str(doc.get("text") or "")

            is_dart = "DART" in source_type.upper() or bool(re.fullmatch(r"\d{14}", ref))
            if is_dart:
                if not is_target_disclosure(title):
                    continue
                rcept_no = ref
                url = sanitize_url(raw_url) or (DART_VIEWER_URL.format(rcept_no=rcept_no) if rcept_no else "")
            else:
                rcept_no = make_ir_rcept_no(stock_code, doc_date, ref, title)
                url = sanitize_url(raw_url)

            if not rcept_no or rcept_no in seen_ids:
                continue

            seen_ids.add(rcept_no)
            llm = summarize_with_gemini(
                stock_name=stock_name,
                report_nm=title,
                rcept_dt=doc_date,
                body_text=body_text,
                source_hint=source_type or ("DART 공시" if is_dart else "기업 IR 자료"),
            )
            new_items.append(
                {
                    "rcept_no": rcept_no,
                    "stock_name": stock_name,
                    "stock_code": stock_code,
                    "rcept_dt": doc_date,
                    "report_nm": title,
                    "category": llm["category"],
                    "sentiment": llm["sentiment"],
                    "summary": llm["summary"],
                    "url": url,
                }
            )
            if sleep_sec > 0:
                time.sleep(sleep_sec)

    return new_items


def collect_from_dart(
    api_key: str,
    watchlist: list[dict[str, str]],
    existing_ids: set[str],
    lookback_days: int = LOOKBACK_DAYS,
    sleep_sec: float = 0.0,
) -> list[dict[str, Any]]:
    """OpenDART API에서 최근 lookback_days일 공시를 수집·필터링·요약한다."""
    now_kst = datetime.now(KST)
    end_de = now_kst.strftime("%Y%m%d")
    bgn_de = (now_kst - timedelta(days=lookback_days)).strftime("%Y%m%d")

    corp_map = fetch_corp_code_map(api_key)
    new_items: list[dict[str, Any]] = []
    seen_ids = set(existing_ids)

    for stock in watchlist:
        stock_name = stock["name"]
        stock_code = stock["stock_code"]
        dart_code = stock.get("dart_stock_code") or stock_code
        corp_code = corp_map.get(dart_code)
        if not corp_code:
            print(f"[WARN] corp_code 매핑 실패: {stock_name} ({dart_code})", file=sys.stderr)
            continue

        rows = fetch_dart_disclosures(api_key, corp_code, bgn_de=bgn_de, end_de=end_de)
        for row in rows:
            rcept_no = str(row.get("rcept_no") or "").strip()
            report_nm = str(row.get("report_nm") or "").strip()
            rcept_dt = format_rcept_dt(str(row.get("rcept_dt") or ""))

            if not rcept_no or rcept_no in seen_ids:
                continue
            if not is_target_disclosure(report_nm):
                continue

            seen_ids.add(rcept_no)
            body_text = fetch_dart_document_text(api_key, rcept_no)
            llm = summarize_with_gemini(
                stock_name=stock_name,
                report_nm=report_nm,
                rcept_dt=rcept_dt,
                body_text=body_text,
                source_hint="DART 공시",
            )
            new_items.append(
                {
                    "rcept_no": rcept_no,
                    "stock_name": stock_name,
                    "stock_code": stock_code,
                    "rcept_dt": rcept_dt,
                    "report_nm": report_nm,
                    "category": llm["category"],
                    "sentiment": llm["sentiment"],
                    "summary": llm["summary"],
                    "url": DART_VIEWER_URL.format(rcept_no=rcept_no),
                }
            )
            if sleep_sec > 0:
                time.sleep(sleep_sec)

    return new_items


def build_mock_items() -> list[dict[str, Any]]:
    """API 키 없이 UI·스키마 검증에 사용할 샘플 공시 3건을 반환한다."""
    return [
        {
            "rcept_no": "20261205000101",
            "stock_name": "삼성화재",
            "stock_code": "000810",
            "rcept_dt": "2026-12-05",
            "report_nm": "현금ㆍ현물배당 결정",
            "category": "배당",
            "sentiment": "호재",
            "summary": [
                "보통주 1주당 19,000원 결산 현금배당 결정 (전년 대비 증액 기조 유지)",
                "배당기준일은 2026-12-31이며 배당성향 확대 정책에 부합하는 규모",
                "주주환원율 중장기 상향 목표에 맞춰 안정적인 배당 성장 흐름 지속",
            ],
            "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261205000101",
        },
        {
            "rcept_no": "20261203000202",
            "stock_name": "메리츠금융지주",
            "stock_code": "138040",
            "rcept_dt": "2026-12-03",
            "report_nm": "주식소각 결정 (자기주식 소각)",
            "category": "자사주",
            "sentiment": "호재",
            "summary": [
                "기취득 자기주식 소각 결정으로 발행주식총수 축소 및 주당가치 제고",
                "연결 당기순이익 50% 이상 주주환원 원칙에 따른 자사주 매입·소각 이행",
                "배당과 자사주 소각 병행으로 총주주수익률(TSR) 방어력 강화",
            ],
            "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261203000202",
        },
        {
            "rcept_no": "20261128000303",
            "stock_name": "삼성전자우",
            "stock_code": "005935",
            "rcept_dt": "2026-11-28",
            "report_nm": "연결재무제표기준영업(잠정)실적(공정공시)",
            "category": "실적",
            "sentiment": "중립",
            "summary": [
                "잠정 매출액과 영업이익이 시장 기대치 수준에 부합하는 흐름 기록",
                "메모리 부문 수익성 개선에도 일부 사업부 비용 증가로 손익 변동성 상존",
                "정기 분기배당 재원 여력은 안정적이나 향후 설비투자·업황 추이 점검 필요",
            ],
            "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261128000303",
        },
    ]


FIN_SECTORS = frozenset({"은행", "보험", "증권", "금융지주", "여신금융"})


def _parse_float(value: Any) -> float | None:
    if value is None:
        return None
    cleaned = re.sub(r"[,%+\s]", "", str(value).strip())
    if not cleaned or cleaned in ("-", "N/A", "nan"):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _pct_rank(vals: list[float], val: float | None, higher_better: bool = True) -> float:
    valid = [v for v in vals if v is not None]
    if val is None or not valid:
        return 0.5
    better = sum(1 for v in valid if (v < val if higher_better else v > val))
    eq = sum(1 for v in valid if v == val)
    return (better + 0.5 * eq) / max(1, len(valid))


def _resolve_screener_source(source_path: Path) -> Path:
    """디렉터리가 주어지면 screener_mobile_latest.html 우선, 없으면 최신 screener_candidates_*.csv를 찾는다."""
    if source_path.is_file():
        return source_path
    if not source_path.is_dir():
        raise FileNotFoundError(f"스크리닝 결과 경로를 찾을 수 없습니다: {source_path}")

    report_dir_latest = source_path / "01_리포트_HTML" / "screener_mobile_latest.html"
    if report_dir_latest.is_file():
        return report_dir_latest

    mobile_latest = source_path / "screener_mobile_latest.html"
    if mobile_latest.is_file():
        return mobile_latest

    mobile_files = sorted(source_path.glob("screener_mobile_*.html"), reverse=True)
    if mobile_files:
        return mobile_files[0]

    csv_files = sorted(source_path.glob("screener_candidates_*.csv"), reverse=True)
    if csv_files:
        return csv_files[0]

    raise FileNotFoundError(
        f"폴더에서 screener_mobile_*.html 또는 screener_candidates_*.csv를 찾을 수 없습니다: {source_path}"
    )


def _format_sector_label(raw_sector: str, is_fin: bool) -> str:
    sec = (raw_sector or "").strip()
    prefix = "금융" if is_fin else "비금융"
    if not sec or sec == prefix:
        return prefix
    if sec.startswith(f"{prefix}/"):
        return sec
    return f"{prefix}/{sec}"


def _select_from_screener_html(html_path: Path, fin_count: int, nonfin_count: int) -> list[dict[str, str]]:
    """screener_mobile_latest.html의 DATA.candidates(공식 alphaRank)에서 금융/비금융 상위 종목을 추출한다."""
    text = html_path.read_text(encoding="utf-8")
    match = re.search(r"const\s+DATA\s*=\s*\(?(\{.*?\})\)?;\s*\n", text, re.S)
    if not match:
        raise ValueError(f"HTML에서 스크리너 DATA JSON을 찾지 못했습니다: {html_path}")

    payload = json.loads(match.group(1))
    candidates = payload.get("candidates") or []
    ranked = [
        c
        for c in candidates
        if isinstance(c, dict)
        and isinstance(c.get("alphaRank"), (int, float))
        and c["alphaRank"] < 999
        and c.get("ticker")
        and c.get("name")
    ]
    ranked.sort(key=lambda c: c["alphaRank"])

    nonfin_picks: list[dict[str, str]] = []
    fin_picks: list[dict[str, str]] = []
    seen_codes: set[str] = set()

    for c in ranked:
        code = str(c["ticker"]).strip().zfill(6)
        if code in seen_codes:
            continue
        raw_sector = str(c.get("sector") or "").strip()
        is_fin = bool(c.get("isFin")) or (raw_sector in FIN_SECTORS)
        entry = {
            "name": str(c["name"]).strip(),
            "stock_code": code,
            "dart_stock_code": code,
            "sector": _format_sector_label(raw_sector, is_fin),
        }
        if is_fin:
            if len(fin_picks) < fin_count:
                fin_picks.append(entry)
                seen_codes.add(code)
        else:
            if len(nonfin_picks) < nonfin_count:
                nonfin_picks.append(entry)
                seen_codes.add(code)
        if len(fin_picks) >= fin_count and len(nonfin_picks) >= nonfin_count:
            break

    return nonfin_picks + fin_picks


def _select_from_screener_csv(csv_path: Path, fin_count: int, nonfin_count: int) -> list[dict[str, str]]:
    """screener_candidates_*.csv에서 colab_screener v2 알파순위 기준으로 금융/비금융 상위 종목을 추출한다."""
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    pool: list[dict[str, Any]] = []
    for r in rows:
        if not str(r.get("종합") or "").startswith("원칙 부합"):
            continue
        if _parse_float(r.get("밸류할인")) is None:
            continue
        name = str(r.get("종목명") or "").strip()
        code = str(r.get("티커") or "").strip().zfill(6)
        if not name or not code.isdigit():
            continue

        raw_sector = str(r.get("업종") or "").strip()
        is_fin = raw_sector in FIN_SECTORS
        per = _parse_float(r.get("PER"))
        pbr = _parse_float(r.get("PBR"))
        vol = _parse_float(r.get("변동성"))
        shy = _parse_float(r.get("환원수익률"))
        if shy is None:
            shy = _parse_float(r.get("배당률(FY)"))

        dna_pass = str(r.get("생존DNA") or "").strip() == "통과"
        liq_ok = str(r.get("유동성") or "").strip() == "양호"
        peakout = "피크아웃" in str(r.get("체크포인트") or "") or "피크아웃" in str(r.get("분기실적") or "")

        pool.append(
            {
                "name": name,
                "ticker": code,
                "raw_sector": raw_sector,
                "is_fin": is_fin,
                "per": per if (per is not None and per > 0) else None,
                "pbr": pbr if (pbr is not None and pbr > 0) else None,
                "vol": vol,
                "shy": shy,
                "dna_pass": dna_pass,
                "liq_ok": liq_ok,
                "peakout": peakout,
            }
        )

    vols = [x["vol"] for x in pool if x["vol"] is not None]
    shys = [x["shy"] for x in pool if x["shy"] is not None]
    pers_fin = [x["per"] for x in pool if x["is_fin"] and x["per"] is not None]
    pbrs_fin = [x["pbr"] for x in pool if x["is_fin"] and x["pbr"] is not None]
    pers_nf = [x["per"] for x in pool if (not x["is_fin"]) and x["per"] is not None]
    pbrs_nf = [x["pbr"] for x in pool if (not x["is_fin"]) and x["pbr"] is not None]
    pers_all = pers_fin + pers_nf
    pbrs_all = pbrs_fin + pbrs_nf

    for x in pool:
        if x["is_fin"]:
            r_per = _pct_rank(pers_fin if len(pers_fin) >= 3 else pers_all, x["per"], higher_better=False)
            r_pbr = _pct_rank(pbrs_fin if len(pbrs_fin) >= 3 else pbrs_all, x["pbr"], higher_better=False)
        else:
            r_per = _pct_rank(pers_nf if len(pers_nf) >= 3 else pers_all, x["per"], higher_better=False)
            r_pbr = _pct_rank(pbrs_nf if len(pbrs_nf) >= 3 else pbrs_all, x["pbr"], higher_better=False)
        x["alpha_score"] = (
            0.30 * _pct_rank(vols, x["vol"], higher_better=False)
            + 0.30 * (0.5 * r_per + 0.5 * r_pbr)
            + 0.40 * _pct_rank(shys, x["shy"], higher_better=True)
        )

    pool.sort(key=lambda x: (x["peakout"], not x["dna_pass"], not x["liq_ok"], -x["alpha_score"]))

    nonfin_picks: list[dict[str, str]] = []
    fin_picks: list[dict[str, str]] = []
    seen_codes: set[str] = set()
    for x in pool:
        code = x["ticker"]
        if code in seen_codes:
            continue
        entry = {
            "name": x["name"],
            "stock_code": code,
            "dart_stock_code": code,
            "sector": _format_sector_label(x["raw_sector"], x["is_fin"]),
        }
        if x["is_fin"]:
            if len(fin_picks) < fin_count:
                fin_picks.append(entry)
                seen_codes.add(code)
        else:
            if len(nonfin_picks) < nonfin_count:
                nonfin_picks.append(entry)
                seen_codes.add(code)
        if len(fin_picks) >= fin_count and len(nonfin_picks) >= nonfin_count:
            break

    return nonfin_picks + fin_picks


def select_watchlist_from_screener(
    source_path: Path,
    fin_count: int = 5,
    nonfin_count: int = 5,
) -> list[dict[str, str]]:
    """스크리닝 결과(HTML/CSV 또는 reports 디렉터리)에서 금융·비금융 상위 종목을 자동 선정한다.

    주의: 개인 보유/관심 태그 및 계좌 정보는 일절 읽거나 저장하지 않는다.
    """
    resolved = _resolve_screener_source(source_path)
    if resolved.suffix.lower() in (".html", ".htm"):
        return _select_from_screener_html(resolved, fin_count=fin_count, nonfin_count=nonfin_count)
    if resolved.suffix.lower() == ".csv":
        return _select_from_screener_csv(resolved, fin_count=fin_count, nonfin_count=nonfin_count)
    raise ValueError(f"지원하지 않는 스크리닝 결과 형식입니다 (.html 또는 .csv 필요): {resolved}")


def save_watchlist(path: Path, watchlist: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    clean_rows = [
        {
            "name": str(w["name"]).strip(),
            "stock_code": str(w["stock_code"]).strip().zfill(6),
            "dart_stock_code": str(w.get("dart_stock_code") or w["stock_code"]).strip().zfill(6),
            "sector": str(w.get("sector") or "기타").strip(),
        }
        for w in watchlist
    ]
    with path.open("w", encoding="utf-8") as f:
        json.dump(clean_rows, f, ensure_ascii=False, indent=2)
        f.write("\n")


NAVER_INTEGRATION_URL = "https://m.stock.naver.com/api/stock/{stock_code}/integration"
NAVER_RESEARCH_DETAIL_URL = "https://m.stock.naver.com/api/research/company/{research_id}"
NAVER_RESEARCH_WEB_URL = "https://m.stock.naver.com/domestic/stock/{stock_code}/research/{research_id}"
REPORT_LOOKBACK_DAYS = 180
MAX_REPORTS_PER_STOCK = 5


def _http_get_json(url: str, timeout: int = 15) -> dict[str, Any] | None:
    headers = {"User-Agent": "Mozilla/5.0 (CommonEverything-Research/1.0)"}
    try:
        if requests is not None:
            resp = requests.get(url, headers=headers, timeout=timeout)
            if resp.status_code != 200:
                return None
            return resp.json()
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status != 200:
                return None
            return json.loads(r.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None


def _opinion_to_sentiment(opinion: str, title: str = "") -> str:
    op = (opinion or "").strip().lower()
    if any(k in op for k in ("buy", "매수", "outperform", "비중확대", "strong")):
        return "호재"
    if any(k in op for k in ("sell", "매도", "underperform", "비중축소", "하향")):
        return "주의"
    if any(k in (title or "") for k in ("목표가 하향", "투자의견 하향", "실적 부진", "적자")):
        return "주의"
    if any(k in (title or "") for k in ("배당 상향", "배당금 상향", "목표가 상향", "주주환원", "서프라이즈")):
        return "호재"
    return "중립"


def _strip_report_html(raw_html: str) -> list[str]:
    """증권사 리포트 HTML 본문에서 문단/문장 단위로 깔끔한 핵심 요약을 추출한다."""
    if not raw_html:
        return []
    text = re.sub(r"<(br|p|div|li)[^>]*>", "\n", raw_html, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    raw_lines = [ln.strip(" -•·※\t") for ln in re.split(r"[\n\r]+|(?<=\.)\s+", text)]

    picked: list[str] = []
    seen: set[str] = set()
    for ln in raw_lines:
        ln = _compact_spaces(ln)
        if len(ln) < 14:
            continue
        if re.fullmatch(r"[\d\s.,:%\-+/()]+", ln):
            continue
        short = ln[:120] + ("…" if len(ln) > 120 else "")
        if short not in seen:
            seen.add(short)
            picked.append(short)
        if len(picked) >= 3:
            break
    return picked


def format_analyst_report_item(
    stock_name: str,
    stock_code: str,
    detail: dict[str, Any],
) -> dict[str, Any] | None:
    """증권사 리포트 상세 JSON(researchContent)을 고정 research.json 스키마 항목으로 변환한다."""
    rc = detail.get("researchContent") if isinstance(detail.get("researchContent"), dict) else detail
    if not isinstance(rc, dict):
        return None

    research_id = str(rc.get("researchId") or rc.get("id") or "").strip()
    title = _compact_spaces(str(rc.get("title") or rc.get("tit") or ""))
    broker = _compact_spaces(str(rc.get("brokerName") or rc.get("bnm") or ""))
    write_dt = format_rcept_dt(str(rc.get("writeDate") or rc.get("wdt") or ""))
    if not research_id or not title or not write_dt:
        return None

    opinion = _compact_spaces(str(rc.get("opinion") or ""))
    goal_price = _parse_float(rc.get("goalPrice"))
    base_price = _parse_float(rc.get("priceAtWriteDate"))

    summary: list[str] = []
    meta_parts: list[str] = []
    if opinion and opinion.lower() not in ("-", "n/a", "nr", "없음", "not rated", "none"):
        meta_parts.append(f"투자의견 {opinion}")
    if goal_price and goal_price > 0:
        gp_txt = f"목표주가 {int(round(goal_price)):,}원"
        if base_price and base_price > 0:
            upside = (goal_price / base_price - 1.0) * 100.0
            gp_txt += f" (작성일 {int(round(base_price)):,}원 대비 {upside:+.1f}%)"
        meta_parts.append(gp_txt)
    if meta_parts:
        prefix = f"[{broker}] " if broker else ""
        summary.append(prefix + " · ".join(meta_parts))

    body_lines = _strip_report_html(str(rc.get("content") or ""))
    for bl in body_lines:
        if len(summary) >= 3:
            break
        if bl not in summary:
            summary.append(bl)

    if not summary:
        summary = [f"{broker + ' ' if broker else ''}기업분석 리포트입니다. 원문 링크에서 상세 내용을 확인하세요."]

    url = sanitize_url(str(rc.get("attachUrl") or "")) or NAVER_RESEARCH_WEB_URL.format(
        stock_code=stock_code, research_id=research_id
    )
    report_nm = f"[{broker}] {title}" if broker else title

    return {
        "rcept_no": f"RPT-{research_id}",
        "stock_name": stock_name,
        "stock_code": stock_code,
        "rcept_dt": write_dt,
        "report_nm": report_nm,
        "category": "IR",
        "sentiment": _opinion_to_sentiment(opinion, title),
        "summary": summary[:3],
        "url": url,
    }


def collect_analyst_reports(
    watchlist: list[dict[str, str]],
    existing_ids: set[str],
    lookback_days: int = REPORT_LOOKBACK_DAYS,
    max_per_stock: int = MAX_REPORTS_PER_STOCK,
    sleep_sec: float = 0.15,
) -> list[dict[str, Any]]:
    """관심종목별 공개 증권사 애널리스트 리포트(목표주가·투자의견·핵심요약·원문 링크)를 수집한다."""
    cutoff = (datetime.now(KST) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    new_items: list[dict[str, Any]] = []
    seen_ids = set(existing_ids)

    for stock in watchlist:
        stock_name = stock["name"]
        stock_code = stock["stock_code"]
        query_code = stock.get("dart_stock_code") or stock_code

        integ = _http_get_json(NAVER_INTEGRATION_URL.format(stock_code=query_code))
        if not integ or not isinstance(integ.get("researches"), list):
            continue

        picked_for_stock = 0
        for row in integ["researches"]:
            if picked_for_stock >= max_per_stock:
                break
            rid = str(row.get("id") or "").strip()
            wdt = format_rcept_dt(str(row.get("wdt") or ""))
            if not rid or (wdt and wdt < cutoff):
                continue

            rcept_no = f"RPT-{rid}"
            if rcept_no in seen_ids:
                picked_for_stock += 1
                continue

            detail = _http_get_json(NAVER_RESEARCH_DETAIL_URL.format(research_id=rid))
            item = format_analyst_report_item(stock_name, stock_code, detail or row)
            if item:
                seen_ids.add(rcept_no)
                new_items.append(item)
                picked_for_stock += 1
            if sleep_sec > 0:
                time.sleep(sleep_sec)

    return new_items


def prune_noise_items(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """기존 DART 공시 항목 중 노이즈 필터에 걸리는 항목을 제거한다. (RPT-/IR- 리포트는 유지)"""
    kept: list[dict[str, Any]] = []
    removed = 0
    for it in items:
        rcept_no = str(it.get("rcept_no") or "")
        report_nm = str(it.get("report_nm") or "")
        is_dart = bool(re.fullmatch(r"\d{14}", rcept_no))
        if is_dart and not is_target_disclosure(report_nm):
            removed += 1
            continue
        kept.append(it)
    return kept, removed


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="관심종목 공시·IR 수집 및 요약 파이프라인")
    parser.add_argument(
        "--watchlist",
        type=Path,
        default=DEFAULT_WATCHLIST_PATH,
        help="관심종목 JSON 경로 (기본: docs/data/watchlist.json)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_RESEARCH_PATH,
        help="출력 JSON 경로 (기본: docs/data/research.json)",
    )
    parser.add_argument(
        "--sync-watchlist",
        type=Path,
        default=None,
        help="스크리닝 결과(screener_mobile_latest.html / screener_candidates_*.csv / reports 폴더)에서 금융·비금융 상위 종목 자동 선정",
    )
    parser.add_argument(
        "--sync-watchlist-only",
        action="store_true",
        help="--sync-watchlist로 watchlist.json만 갱신하고 종료",
    )
    parser.add_argument(
        "--fin-count",
        type=int,
        default=5,
        help="--sync-watchlist 시 선정할 금융 상위 종목 수 (기본: 5)",
    )
    parser.add_argument(
        "--nonfin-count",
        type=int,
        default=5,
        help="--sync-watchlist 시 선정할 비금융 상위 종목 수 (기본: 5)",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="API 키 없이 샘플 데이터 3건으로 docs/data/research.json 생성",
    )
    parser.add_argument(
        "--bundle",
        type=Path,
        default=None,
        help="기존 Colab/Drive qualitative_raw_bundle_latest.json(.gz) 입력 경로",
    )
    parser.add_argument(
        "--all-bundle-stocks",
        action="store_true",
        help="--bundle 사용 시 watchlist.json 외 번들 내 전체 종목도 포함",
    )
    parser.add_argument(
        "--reports-only",
        action="store_true",
        help="DART_API_KEY 없이 증권사 애널리스트 리포트 수집 및 기존 노이즈 공시 정제만 수행",
    )
    parser.add_argument(
        "--no-reports",
        action="store_true",
        help="증권사 애널리스트 리포트 수집을 생략하고 DART 공시만 처리",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=float(os.environ.get("GEMINI_SLEEP_SEC", "1.0")),
        help="API 호출 간 대기 시간(초, 기본: 1.0)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.sync_watchlist is not None:
        selected = select_watchlist_from_screener(
            args.sync_watchlist,
            fin_count=args.fin_count,
            nonfin_count=args.nonfin_count,
        )
        if not selected:
            print("[ERROR] 스크리닝 결과에서 선정된 종목이 없습니다.", file=sys.stderr)
            return 1
        save_watchlist(args.watchlist, selected)
        print(
            f"[OK] 스크리닝 상위 {len(selected)}종목(비금융 {args.nonfin_count} · 금융 {args.fin_count}) -> {args.watchlist}"
        )
        if args.sync_watchlist_only:
            return 0

    if args.mock:
        mock_items, _ = merge_and_trim_items([], build_mock_items(), max_items=MAX_ITEMS)
        payload = save_research(args.output, mock_items)
        print(f"[MOCK] 샘플 {len(payload['items'])}건을 {args.output}에 저장했습니다.")
        return 0

    watchlist = load_watchlist(args.watchlist)
    existing = load_existing_research(args.output)
    raw_existing_items = existing.get("items") or []
    existing_items, pruned_count = prune_noise_items(raw_existing_items)
    existing_ids = {str(it.get("rcept_no") or "") for it in existing_items if it.get("rcept_no")}

    new_items: list[dict[str, Any]] = []

    if args.bundle is not None:
        if not args.bundle.exists():
            print(f"[ERROR] 번들 파일을 찾을 수 없습니다: {args.bundle}", file=sys.stderr)
            return 1
        new_items.extend(
            collect_from_bundle(
                bundle_path=args.bundle,
                watchlist=watchlist,
                existing_ids=existing_ids,
                all_bundle_stocks=args.all_bundle_stocks,
                sleep_sec=args.sleep,
            )
        )
    elif not args.reports_only:
        dart_api_key = os.environ.get("DART_API_KEY", "").strip()
        if not dart_api_key:
            print(
                "[ERROR] DART_API_KEY 환경변수가 설정되어 있지 않습니다. (--mock, --bundle, 또는 --reports-only 사용 가능)",
                file=sys.stderr,
            )
            return 1
        new_items.extend(
            collect_from_dart(
                api_key=dart_api_key,
                watchlist=watchlist,
                existing_ids=existing_ids,
                lookback_days=LOOKBACK_DAYS,
                sleep_sec=args.sleep,
            )
        )

    if not args.no_reports:
        current_ids = existing_ids | {str(it.get("rcept_no") or "") for it in new_items if it.get("rcept_no")}
        report_items = collect_analyst_reports(
            watchlist=watchlist,
            existing_ids=current_ids,
            lookback_days=REPORT_LOOKBACK_DAYS,
            max_per_stock=MAX_REPORTS_PER_STOCK,
        )
        new_items.extend(report_items)

    merged_items, added_count = merge_and_trim_items(existing_items, new_items, max_items=MAX_ITEMS)

    # 신규 항목이 있거나 노이즈 정제가 발생했거나 출력 파일이 아직 없을 때만 저장해 빈 커밋을 방지한다.
    if added_count > 0 or pruned_count > 0 or not args.output.exists():
        save_research(args.output, merged_items)
        print(
            f"[OK] 신규 {added_count}건 추가 · 노이즈 {pruned_count}건 제거 (총 {len(merged_items)}건) -> {args.output}"
        )
    else:
        print(f"[OK] 변경 없음 (기존 {len(existing_items)}건 유지)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
