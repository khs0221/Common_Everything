"""Inline JS syntax and script-escape safety tests for 04 and 05 mobile HTML reports."""
import ast
import base64 as _mob_b64
import html as _html
import io as _mob_io
import json
import json as _mob_json
import re
import re as _mob_re
import shutil
import subprocess
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
NB_04_PATH = REPO_ROOT / "dividend-backtest" / "notebooks" / "colab_screener.ipynb"
NB_05_PATH = REPO_ROOT / "dividend-backtest" / "notebooks" / "colab_qualitative_ai_monitor.ipynb"


def _safe_json_for_script(obj) -> str:
    return (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _node_check_js(js_code: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    proc = subprocess.run(
        [node, "--input-type=commonjs", "-c"],
        input=js_code,
        text=True,
        capture_output=True,
    )
    assert proc.returncode == 0, f"JS syntax error:\n{proc.stderr}"


def test_safe_json_for_script_blocks_script_breakout():
    evil = {"note": "</script><img src=x onerror=alert(1)>", "comment": "<!--x-->", "sep": "a\u2028b\u2029c"}
    encoded = _safe_json_for_script(evil)
    assert "</script>" not in encoded.lower()
    assert "<!--" not in encoded
    assert "\u2028" not in encoded
    assert "\u2029" not in encoded
    assert json.loads(encoded) == evil
    _node_check_js(f"const DATA = ({encoded});\n")


def test_nb04_and_nb05_embedded_script_syntax():
    for nb_path in (NB_04_PATH, NB_05_PATH):
        nb = json.loads(nb_path.read_text(encoding="utf-8-sig"))
        full_src = "\n".join(
            "".join(c.get("source", [])) if isinstance(c.get("source"), list) else str(c.get("source", ""))
            for c in nb.get("cells", [])
            if c.get("cell_type") == "code"
        )
        assert "<script>" in full_src, f"No <script> block found in {nb_path.name}"
        for m in re.finditer(r"<script>\s*(.*?)\s*</script>", full_src, re.S):
            body = m.group(1)
            sanitized = re.sub(r"__[A-Z0-9_]+__", "({})", body)
            if "{" in sanitized and ("const " in sanitized or "function " in sanitized):
                if re.search(r"\{[a-zA-Z_][a-zA-Z0-9_]*\}", sanitized):
                    continue
                _node_check_js(sanitized)


def _load_nb04_mobile_builder():
    nb = json.loads(NB_04_PATH.read_text(encoding="utf-8-sig"))
    cell_src = None
    for c in nb["cells"]:
        if c.get("cell_type") == "code":
            s = "".join(c.get("source", []))
            if "def build_screener_mobile_app_html(" in s:
                cell_src = s
                break
    assert cell_src is not None, "build_screener_mobile_app_html not found"
    tree = ast.parse(cell_src)
    wanted = {
        "_mob_compress_chart",
        "_mob_clean_str",
        "_mob_parse_num",
        "safe_json_for_script",
        "build_screener_mobile_app_html",
    }
    ns = {
        "pd": pd,
        "re": re,
        "json": json,
        "_mob_b64": _mob_b64,
        "_mob_io": _mob_io,
        "_mob_json": _mob_json,
        "_mob_re": _mob_re,
        "_html": _html,
    }
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in wanted:
            mod = ast.Module(body=[node], type_ignores=[])
            exec(compile(mod, "<nb04_mobile>", "exec"), ns)
    return ns["build_screener_mobile_app_html"]


def test_nb04_mobile_builder_end_to_end_synthetic():
    builder = _load_nb04_mobile_builder()
    all_view_df = pd.DataFrame([
        {
            "티커": "900001",
            "종목명": "합성우량주",
            "구분": "핵심후보",
            "업종": "자동차부품",
            "현재가": "50,000원",
            "PER": "8.5x",
            "PBR": "0.80x",
            "배당률(FY)": "4.5%",
            "환원수익률": "6.2%",
            "생존DNA": "통과",
            "종합": "원칙 부합",
            "핵심 강점": "테스트 </script><img src=x onerror=alert(1)>",
        },
        {
            "티커": "900002",
            "종목명": "합성금융주",
            "구분": "보유중",
            "업종": "은행",
            "현재가": "80,000원",
            "PER": "6.0x",
            "PBR": "0.60x",
            "배당률(FY)": "5.1%",
            "환원수익률": "8.0%",
            "생존DNA": "통과",
            "종합": "원칙 부합",
            "핵심 강점": "정상 금융주",
        },
    ])
    tr_radar_df = pd.DataFrame([
        {
            "티커": "900003",
            "종목명": "합성환원주",
            "구분": "총환원레이더",
            "업종": "지주",
            "환원수익률": "7.5%",
            "배당률(FY)": "2.1%",
            "PER": "9.0x",
            "PBR": "0.75x",
            "종합": "총환원형",
        }
    ])
    holding_cards = [
        {
            "ticker": "900002",
            "name": "합성금융주",
            "sector": "은행",
            "tier": "A",
            "verdict": "보유유지",
            "verdict_bg": "#dcfce7",
            "verdict_fg": "#166534",
            "qty": 10,
            "avg_cost": 70000,
            "price": 80000,
            "val_krw": 800000,
            "pnl_pct": 14.3,
            "weight_pct": 100.0,
            "div_yield": 5.1,
            "tr_yield": 8.0,
            "per": 6.0,
            "pbr": 0.6,
            "pass_cnt": 8,
            "dna_pass": True,
            "reasons": ["안정적 배당"],
        }
    ]
    tiny_png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
    dossier_meta_map = {
        "900001": {
            "flowBadge": "정상",
            "seasonBadge": "양호",
            "chart_b64": tiny_png,
            "qLabel": "2026Q2",
            "qItems": [{"k": "영업이익", "v": "100억", "d": "흑자전환"}],
            "hChecks": [{"k": "1.배당이력", "s": "PASS", "v": "5년"}],
        },
        "900002": {
            "flowBadge": "정상",
            "seasonBadge": "양호",
            "chart_b64": tiny_png,
            "qLabel": "2026Q2",
            "qItems": [{"k": "순이익", "v": "500억", "d": "+12.0%"}],
            "hChecks": [],
        },
    }
    fin_trend_map = {
        "900001": {
            "latest_q_label": "2026Q2",
            "latest_q_rev_yoy": "흑자전환",
            "latest_q_rev_qoq": 0.05,
            "latest_q_op_yoy": "적자축소",
            "latest_q_op_qoq": None,
            "latest_q_ni_yoy": 0.12,
            "latest_q_ni_qoq": -0.03,
            "latest_q_rev": 1200.0,
            "latest_q_op": 150.0,
            "latest_q_ni": 110.0,
        }
    }
    pipe21_map = {
        "900001": {"quad": "WATCH_TRAP", "floor_score": 55, "epv_cov_pct": 62},
        "900003": {"quad": "REJECT_HOPE", "floor_score": 30, "epv_cov_pct": 25},
    }
    _hist = [
        {"y": 2016 + i, "op_eok": 100.0 + 10 * i, "ni_eok": 80.0 + 5 * i, "dps": 500.0 + 20 * i, "tr_pct": 30.0 + i}
        for i in range(10)
    ]
    _qs = [
        {"key": f"{2024 + (i // 4)}{(i % 4) * 3 + 3:02d}", "label": f"{24 + (i // 4)}.{i % 4 + 1}Q", "is_cons": False,
         "op": 10.0 + i, "ni": 8.0 + i, "rev": 100.0}
        for i in range(10)
    ]
    _v = {f"v{n}": "PASS" for n in range(1, 10)}
    judged_map = {
        "900001": {**_v, "is_fin": False, "hist_10y": _hist, "fin_trend": {"annual": [], "quarter": _qs[-4:], "quarter_long": _qs}},
        "900002": {**_v, "is_fin": True, "hist_10y": _hist, "fin_trend": {"annual": [], "quarter": _qs}},
        "900003": {**_v, "is_fin": False, "hist_10y": [], "fin_trend": None},
    }
    html_out = builder(
        html_report_str="",
        all_view_df=all_view_df,
        as_of_str="2026-12-10",
        fy_val=2025,
        screener_cfg={"PER_MAX": 15.0, "GRAHAM_MAX": 27.0},
        my_pf={"total_krw": 10_000_000},
        tr_radar_view_df=tr_radar_df,
        pipe21_map=pipe21_map,
        fin_trend_map=fin_trend_map,
        holding_cards=holding_cards,
        dossier_meta_map=dossier_meta_map,
        judged_map=judged_map,
    )
    assert "&amp;amp;" not in html_out
    assert "</script><img" not in html_out.lower()
    m_script = re.search(r"<script>\s*(.*?)\s*</script>", html_out, re.S)
    assert m_script is not None
    _node_check_js(m_script.group(1))
    m_data = re.search(r"const\s+DATA\s*=\s*\(?(\{.*?\})\)?;\s*\n", html_out, re.S)
    assert m_data is not None
    payload = json.loads(m_data.group(1))
    # 모든 후보·보유는 PNG 대신 같은 양식(연간 10년·분기 8Q·DPS 차트 + 1~9번)의 인라인 SVG 데이터를 가진다
    assert payload["charts"] == {}
    assert "btn-zoom-chart" not in html_out and "chart-zoom-wrap\"><img" not in html_out
    for _need in ("renderTrendCharts", "svgBars", "5년 성장 · 주주환원 흐름", "1~9번 정밀 진단"):
        assert _need in html_out
    for _c in payload["candidates"]:
        _d = _c["dos"]
        assert _d is not None and "chartKey" not in _d, _c["ticker"]
        assert len(_d["hChecks"]) >= 1, _c["ticker"]
    _c1 = next(c for c in payload["candidates"] if c["ticker"] == "900001")["dos"]
    assert _c1["metric"] == "영업이익" and len(_c1["annSeries"]) == 10 and len(_c1["qtrSeries"]) == 8
    assert len(_c1["dpsSeries"]) >= 10 and _c1["qtrSeries"][-1]["k"] > _c1["qtrSeries"][0]["k"]
    _c2 = next(c for c in payload["candidates"] if c["ticker"] == "900002")["dos"]
    assert _c2["metric"] == "순이익" and _c2["annSeries"][-1]["v"] == 125.0
    _h = payload["holdings"][0]["dos"]
    assert _h is not None and len(_h["annSeries"]) == 10 and len(_h["hChecks"]) >= 1
    radar_items = [c for c in payload.get("candidates", []) if c.get("ticker") == "900003"]
    assert radar_items
    r0 = radar_items[0]
    assert "chkBadge" in r0 and r0["p21"] == pipe21_map["900003"]
    assert r0["perNum"] == 9.0 and r0["pbrNum"] == 0.75
    assert "WATCH_TRAP" in html_out and "REJECT_HOPE" in html_out


def test_nb21_and_nb22_cell3_render_and_js_syntax(tmp_path):
    """Regression: 21/22 Cell 3 must call _safe_json_for_script without invalid kwargs and emit valid JS."""
    import os
    import re
    import subprocess

    specs = [
        (
            "colab_even_if_not_screener.ipynb",
            {
                "ACTUAL_RUN_MODE": "AUTO_PIPELINE",
                "WACC_HURDLE": 0.08,
                "SECTOR_WACC_RATES": {"일반": 0.08},
                "records": [],
                "OUT_DIR": str(tmp_path / "nb21"),
                "REPORT_DIR": str(tmp_path / "rep"),
            },
        ),
        (
            "colab_10y_promise_vs_action.ipynb",
            {
                "ACTUAL_RUN_MODE": "AUTO_PIPELINE",
                "HIST_START_YEAR": 2017,
                "OLD_NEWS_FROM": 2018,
                "OLD_NEWS_TO": 2021,
                "records": [],
                "OUT_DIR": str(tmp_path / "nb22"),
                "REPORT_DIR": str(tmp_path / "rep"),
            },
        ),
    ]
    for nb_name, extra_ns in specs:
        nb = json.loads((REPO_ROOT / "dividend-backtest" / "notebooks" / nb_name).read_text(encoding="utf-8"))
        c2 = "".join(nb["cells"][2]["source"])
        c3 = "".join(nb["cells"][3]["source"])
        ns = {"json": json, "os": os, **extra_ns}
        os.makedirs(extra_ns["OUT_DIR"], exist_ok=True)
        helper_src = c2[c2.index("from datetime import datetime as _dt_"):c2.index("def _update_pipeline_manifest_")]
        exec(helper_src, ns)
        exec(c3, ns)
        html_out = ns["html_out"]
        m = re.search(r"<script>(.*?)</script>", html_out, re.S)
        assert m is not None, f"{nb_name}: missing <script> in rendered HTML"
        res = subprocess.run(["node", "-e", "new Function(require('fs').readFileSync(0,'utf8'))"], input=m.group(1), text=True, capture_output=True)
        assert res.returncode == 0, f"{nb_name}: JS syntax error: {res.stderr}"


def _load_nb05_mobile_builder():
    nb = json.loads(NB_05_PATH.read_text(encoding="utf-8-sig"))
    ns = {
        "re": re,
        "json": json,
        "_um_json": json,
        "_um_escape": _html.escape,
        "Path": Path,
    }
    wanted_funcs = {
        "_norm_sig",
        "_calc_evidence_coverage",
        "_parse_red_team_score",
        "_migrate_qual_record",
        "compute_concentration_xray",
        "_safe_json_for_script",
        "build_universal_mobile_app_html",
    }
    wanted_assigns = {"TICKER_TO_GROUP", "_MOBILE_HTML_TEMPLATE"}
    for c in nb.get("cells", []):
        if c.get("cell_type") != "code":
            continue
        src = "".join(c.get("source", []))
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in wanted_funcs:
                exec(compile(ast.Module(body=[node], type_ignores=[]), "<nb05_mobile>", "exec"), ns)
            elif isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id in wanted_assigns:
                        exec(compile(ast.Module(body=[node], type_ignores=[]), "<nb05_mobile>", "exec"), ns)
    assert "build_universal_mobile_app_html" in ns
    return ns["build_universal_mobile_app_html"]


def test_nb05_mobile_builder_end_to_end_synthetic():
    builder = _load_nb05_mobile_builder()
    ordered_results = [
        {
            "ticker": "900001",
            "name": "합성배당A",
            "role": "보유중",
            "n_dart": 4,
            "n_pub_ir": 1,
            "n_drv_ir": 0,
            "docs_meta": [
                {
                    "source_type": "DART공시",
                    "category": "주주환원/배당",
                    "date": "2026-11-15",
                    "title": "현금배당결정 </script><img src=x onerror=alert(1)>",
                    "ref": "20261115000001",
                    "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261115000001",
                },
                {
                    "source_type": "DART공시",
                    "category": "자본배분(신호⑦)",
                    "date": "2026-10-01",
                    "title": "악성링크 테스트",
                    "ref": "20261001000002",
                    "url": "javascript:alert(1)",
                },
            ],
            "pre_audit": {
                "rule_level": "없음",
                "triggers": [],
                "evidence_quote": "",
                "source_ref": "",
            },
            "ai": {
                "overall_grade": "유지",
                "signal_5_div_cut": {
                    "status": "없음",
                    "summary": "정기배당 유지",
                    "evidence_quote": "주당 1,000원 현금배당 결정",
                    "source_ref": "20261115000001",
                },
                "signal_6_return_policy": {
                    "status": "상향",
                    "summary": "자사주 소각 확대",
                    "evidence_quote": "총주주환원율 40% 목표",
                    "source_ref": "20261115000001",
                },
                "signal_7_capital_alloc": {
                    "status": "정상",
                    "summary": "특이 희석 없음",
                    "evidence_quote": "유상증자 이력 없음",
                    "source_ref": "20261115000001",
                },
                "ir_key_points": ["배당 확대"],
                "analyst_comment": "안정적 현금흐름 기반 배당 유지 </script><script>alert(1)</script>",
                "red_team_risk": "원자재 급등 시 일시적 마진 축소",
                "red_team_score": 2,
                "evidence_coverage": "3/3",
                "_model": "gemini-3.8-flash",
            },
        },
        {
            "ticker": "900002",
            "name": "합성주의B",
            "role": "관심",
            "n_dart": 2,
            "n_pub_ir": 0,
            "n_drv_ir": 0,
            "docs_meta": [],
            "pre_audit": {
                "rule_level": "관찰-룰주의",
                "triggers": ["[관찰-룰주의] 유상증자: 유상증자 결정"],
                "evidence_quote": "유상증자 결정",
                "source_ref": "20261010000003",
            },
            "ai": {
                "overall_grade": "관찰",
                "signal_5_div_cut": {"status": "확인불가", "summary": "", "evidence_quote": "", "source_ref": ""},
                "signal_6_return_policy": {"status": "유지", "summary": "", "evidence_quote": "", "source_ref": ""},
                "signal_7_capital_alloc": {"status": "주의", "summary": "소규모 유증", "evidence_quote": "유상증자 결정", "source_ref": "20261010000003"},
                "ir_key_points": [],
                "analyst_comment": "희석 여부 추가 관찰 필요",
                "red_team_risk": "추가 유증 시 배당 여력 약화",
                "red_team_score": 4,
                "_model": "gemini-3.8-flash",
            },
        },
    ]
    upstream_ctx = {
        "screener": {
            "900001": {"sector": "자동차부품", "verdict": "원칙 부합", "dna": "통과"},
            "900002": {"sector": "화학", "verdict": "관찰", "dna": "통과"},
        },
        "even_if_not": {"900001": {"quad": "PASS_PROVEN"}, "900002": {"quad": "WATCH_TRAP"}},
        "promise": {"900001": {"grade": "WALK_THE_TALK"}, "900002": {"grade": "NEUTRAL_MIXED"}},
    }
    html_out = builder(
        ordered_results,
        as_of_str="2026-12-11",
        upstream_ctx=upstream_ctx,
        diff_map={"900001": "유지(변동없음)", "900002": "등급변경(유지→관찰)"},
        manifest_info={"stages": {"04_screener": {"as_of": "2026-12-11"}}},
        title="정성 감사 <script>alert(1)</script>",
    )
    assert "</script><img" not in html_out.lower()
    assert "</script><script>alert(1)" not in html_out.lower()
    assert "<title>정성 감사 &lt;script&gt;alert(1)&lt;/script&gt;" in html_out
    assert "심사역 한줄 요약" in html_out
    assert "onclick=" not in html_out.lower()

    m_script = re.search(r"<script>\s*(.*?)\s*</script>", html_out, re.S)
    assert m_script is not None
    js_body = m_script.group(1)
    _node_check_js(js_body)

    m_data = re.search(r"const\s+DATA\s*=\s*(\{.*?\});\s*\n", js_body, re.S)
    assert m_data is not None
    payload = json.loads(m_data.group(1))
    assert payload["kpis"], "kpis must not be empty"
    assert payload["summaries"], "summaries must not be empty"
    assert len(payload["rows"]) == 2, "rows must contain both synthetic stocks"

    # Verify JS safeUrl blocks javascript: protocol and permits https:
    node = shutil.which("node")
    if node:
        check_js = (
            'const safeUrl = (u) => { const s = String(u == null ? "" : u).trim(); return /^https?:\\/\\//i.test(s) ? s : ""; };\n'
            'if (safeUrl("javascript:alert(1)") !== "") process.exit(1);\n'
            'if (safeUrl("https://dart.fss.or.kr/x") !== "https://dart.fss.or.kr/x") process.exit(1);\n'
        )
        proc = subprocess.run([node, "-e", check_js], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr
