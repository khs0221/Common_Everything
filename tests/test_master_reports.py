"""Unit tests for scripts/build_master_reports.py."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_master_reports as bmr  # noqa: E402


def test_build_both_master_reports_escapes_script_tags_and_handles_missing(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    out_dir = tmp_path / "out"
    raw_dir.mkdir()

    # Sub-report containing inline </script> and Korean title + date
    (raw_dir / "screener_mobile_latest.html").write_text(
        "<!DOCTYPE html><html><head><title>스크리너 (2026-12-12)</title></head>"
        "<body><h1>스크리너</h1><script>const x = '</script><p>safe</p>';</script></body></html>",
        encoding="utf-8",
    )
    (raw_dir / "spc_report_latest.html").write_text(
        "<!DOCTYPE html><html><head><title>Corporate SPC Lite</title></head>"
        "<body><svg><text>KT&amp;G</text></svg></body></html>",
        encoding="utf-8",
    )
    (raw_dir / "backtest_final_summary_mobile_latest.html").write_text(
        "<!DOCTYPE html><html><head><title>백테스트 총괄 (2026-12-10)</title></head>"
        "<body><div>결과</div></body></html>",
        encoding="utf-8",
    )

    res = bmr.build_both_master_reports(search_dirs=[raw_dir], output_dir=out_dir, built_at="2026-12-14 12:00 KST")

    assert res["operational"]["loaded_count"] == 2
    assert res["operational"]["total_count"] == len(bmr.OPERATIONAL_SPECS)
    assert res["archive"]["loaded_count"] == 1
    assert res["archive"]["total_count"] == len(bmr.ARCHIVE_SPECS)

    op_html = (out_dir / "01_실전_통합_대시보드.html").read_text(encoding="utf-8")
    ar_html = (out_dir / "02_백테스트_검증_아카이브.html").read_text(encoding="utf-8")

    # Verify JSON payload inside <script id="REPORT_PAYLOADS"> parses cleanly without premature </script> break
    m = re.search(r'<script id="REPORT_PAYLOADS" type="application/json">(.*?)</script>', op_html, re.S)
    assert m is not None
    payloads = json.loads(m.group(1))
    assert set(payloads.keys()) == {"screener", "spc"}
    assert "KT&amp;G" in payloads["spc"]
    assert "</script>" in payloads["screener"]

    m_ar = re.search(r'<script id="REPORT_PAYLOADS" type="application/json">(.*?)</script>', ar_html, re.S)
    assert m_ar is not None
    ar_payloads = json.loads(m_ar.group(1))
    assert set(ar_payloads.keys()) == {"backtest_summary"}

    # Missing reports should render as disabled buttons rather than crashing
    assert "미생성" in op_html
    assert "미생성" in ar_html
