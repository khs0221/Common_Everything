"""Integration tests for 18 (Early Warning) + 03 (Preferred) -> 05 (Qualitative Hub) satellite pipeline.

All tickers and portfolio records are strictly synthetic (900001~).
"""
import ast
import csv
import html as _html
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pandas as pd
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
NB_18_PATH = REPO_ROOT / "dividend-backtest" / "notebooks" / "colab_first_cut_early_warning.ipynb"
NB_03_PATH = REPO_ROOT / "dividend-backtest" / "notebooks" / "colab_preferred_tracker.ipynb"
NB_05_PATH = REPO_ROOT / "dividend-backtest" / "notebooks" / "colab_qualitative_ai_monitor.ipynb"


def _load_nb_symbols(
    nb_path: Path,
    func_names: set[str],
    assign_names: set[str] | None = None,
    extra_ns: dict | None = None,
) -> dict:
    nb = json.loads(nb_path.read_text(encoding="utf-8-sig"))
    ns = {
        "os": os,
        "re": re,
        "csv": csv,
        "json": json,
        "pd": pd,
        "Path": Path,
        "yaml": yaml,
        "_ew_yaml": yaml,
        "_um_json": json,
        "_um_escape": _html.escape,
    }
    if extra_ns:
        ns.update(extra_ns)
    assign_names = assign_names or set()
    for c in nb.get("cells", []):
        if c.get("cell_type") != "code":
            continue
        src = "".join(c.get("source", []))
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in func_names:
                exec(compile(ast.Module(body=[node], type_ignores=[]), f"<{nb_path.name}:{node.name}>", "exec"), ns)
            elif isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id in assign_names:
                        exec(compile(ast.Module(body=[node], type_ignores=[]), f"<{nb_path.name}:{tgt.id}>", "exec"), ns)
    missing = func_names - set(ns.keys())
    assert not missing, f"Missing functions in {nb_path.name}: {missing}"
    return ns


def _build_synthetic_pii_yaml(target_path: Path) -> tuple[str, str]:
    """Create a synthetic my_kr_portfolio.yaml containing fake PII fields at runtime."""
    fake_acct = "-".join(["110", "123", "456789"])
    fake_memo = "\uac00\uc871\uacc4\uc88c"
    pf_obj = {
        "prefer_liquidity_eok": 12.0,
        "overrides": {
            "900001": {
                "qty": 999,
                "avg_cost": 50000,
                "amount": 49950000,
                "account": fake_acct,
                "memo": fake_memo,
            },
            "900015": {
                "common_ticker": "900010",
                "qty": 999,
                "avg_cost": 50000,
                "account": fake_acct,
                "memo": fake_memo,
            },
            "900099": {
                "etf": True,
                "qty": 500,
                "avg_cost": 10000,
                "account": fake_acct,
                "memo": fake_memo,
            },
            "AAPL": {
                "qty": 10,
                "avg_cost": 200,
            },
        },
        "watchlist": [
            {"ticker": "900002", "memo": fake_memo},
            {"ticker": "900088", "etf": True},
        ],
    }
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(yaml.safe_dump(pf_obj, allow_unicode=True), encoding="utf-8")
    return fake_acct, fake_memo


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


def test_nb18_universe_loader_pii_isolation_and_hub_export(tmp_path):
    ns = _load_nb_symbols(
        NB_18_PATH,
        {"_ew_risk_tier", "load_early_warning_universe", "export_early_warning_hub"},
        assign_names={"PUBLIC_9_STOCKS"},
    )
    load_univ = ns["load_early_warning_universe"]
    export_hub = ns["export_early_warning_hub"]

    # 1) Empty directory -> FALLBACK_SAMPLE
    fb_tickers, fb_mode = load_univ(tmp_path / "empty_dir")
    assert fb_mode == "FALLBACK_SAMPLE"
    assert len(fb_tickers) == len(ns["PUBLIC_9_STOCKS"])

    # 2) FALLBACK_SAMPLE export isolation: only first_cut_sample.csv written; canonical & manifest untouched
    fb_res = export_hub(
        [{"code": "900001", "name": "합성A", "lights": 2, "s1": True, "s3": True, "diag_year": 2026, "diag_dt": "20260401"}],
        tmp_path,
        "2026-12-11",
        run_mode="FALLBACK_SAMPLE",
        missing_count=0,
    )
    ew_dir = tmp_path / "dividend_lab_outputs" / "early_warning"
    mf_path = tmp_path / "dividend_lab_outputs" / "pipeline_manifest.json"
    assert fb_res["manifest_updated"] is False
    assert (ew_dir / "first_cut_sample.csv").is_file()
    assert not (ew_dir / "first_cut_latest.csv").exists()
    assert not mf_path.exists()

    # 3) Synthetic screener CSV + synthetic PII YAML -> AUTO_PIPELINE whitelist only
    scr_csv = tmp_path / "dividend_lab_outputs" / "screener" / "screener_candidates_latest.csv"
    scr_csv.parent.mkdir(parents=True, exist_ok=True)
    scr_csv.write_text("\ufeffticker,name,group\n900003,합성C,후보\n900001,합성A,보유\n", encoding="utf-8-sig")
    fake_acct, fake_memo = _build_synthetic_pii_yaml(tmp_path / "dividend_screener" / "my_kr_portfolio.yaml")

    tickers, mode = load_univ(tmp_path)
    assert mode == "AUTO_PIPELINE"
    assert tickers == ["900003", "900001", "900010", "900002"]
    assert "900099" not in tickers  # etf: true excluded
    assert "900088" not in tickers  # watchlist etf: true excluded
    assert "900015" not in tickers  # mapped to common_ticker 900010
    assert "AAPL" not in tickers    # non-6-digit excluded

    # 4) AUTO_PIPELINE canonical CSV & manifest export (0 PII, relative file path)
    auto_rows = [
        {
            "code": "900001", "name": "합성배당A", "lights": 3,
            "s1": True, "s2": True, "s3": True, "s4": False, "s5": False,
            "unbroken_5y": True, "diag_year": 2026, "diag_dt": "20260401",
        },
        {
            "code": "900010", "name": "합성자동차", "lights": 0,
            "s1": False, "s2": False, "s3": False, "s4": False, "s5": False,
            "unbroken_5y": True, "diag_year": 2026, "diag_dt": "20260401",
        },
    ]
    auto_res = export_hub(auto_rows, tmp_path, "2026-12-11", run_mode="AUTO_PIPELINE", missing_count=2)
    assert auto_res["manifest_updated"] is True
    canon_csv = ew_dir / "first_cut_latest.csv"
    assert canon_csv.is_file()
    raw_csv_text = canon_csv.read_text(encoding="utf-8-sig")
    for forbidden in (fake_acct, fake_memo, "50000", "999", "avg_cost", "qty"):
        assert forbidden not in raw_csv_text

    df_ew = pd.read_csv(canon_csv, dtype=str, encoding="utf-8-sig")
    assert list(df_ew.columns) == [
        "code", "name", "lights", "s1", "s2", "s3", "s4", "s5",
        "risk_tier", "unbroken_5y", "diag_year", "diag_dt", "as_of", "run_mode",
    ]
    assert list(df_ew["code"]) == ["900001", "900010"]

    mf_text = mf_path.read_text(encoding="utf-8")
    for forbidden in (fake_acct, fake_memo, "900001", "900010", str(tmp_path)):
        assert forbidden not in mf_text
    mf = json.loads(mf_text)
    st18 = mf["stages"]["18_early_warning"]
    assert st18["count"] == 2
    assert st18["missing_count"] == 2
    assert st18["as_of"] == "2026-12-11"
    assert st18["run_mode"] == "AUTO_PIPELINE"
    assert st18["file"] == "early_warning/first_cut_latest.csv"


def test_nb03_pref_yaml_and_1_to_n_hub_export(tmp_path):
    ns = _load_nb_symbols(
        NB_03_PATH,
        {"_load_pref_yaml", "export_preferred_hub"},
        extra_ns={
            "PREF_CONFIG": {"MIN_LIQ_EOK": 10.0},
            "HELD_PREF_SET": set(),
        },
    )
    yaml_path = tmp_path / "dividend_screener" / "my_kr_portfolio.yaml"
    fake_acct, fake_memo = _build_synthetic_pii_yaml(yaml_path)

    held = ns["_load_pref_yaml"](yaml_path)
    assert held == {"900015"}
    assert ns["PREF_CONFIG"]["MIN_LIQ_EOK"] == 12.0

    # 1:N preferred pairs for common_code 900010 (3 preferred stocks)
    pair_results = [
        {
            "c_tk": "900010", "p_tk": "900019", "p_nm": "합성차3우B",
            "is_held": False, "pct_pos": 15.0, "cur_disc": 0.48, "yld_spread": 0.021,
            "liq_p_eok": 5.0, "cust_breach": False, "판정": "유동성 주의",
        },
        {
            "c_tk": "900010", "p_tk": "900017", "p_nm": "합성차2우B",
            "is_held": False, "pct_pos": 22.0, "cur_disc": 0.44, "yld_spread": 0.019,
            "liq_p_eok": 35.0, "cust_breach": True, "판정": "보통주 검토(기준선돌파)",
        },
        {
            "c_tk": "900010", "p_tk": "900015", "p_nm": "합성차우",
            "is_held": True, "pct_pos": 30.0, "cur_disc": 0.42, "yld_spread": 0.018,
            "liq_p_eok": 80.0, "cust_breach": False, "판정": "우선주 유리",
        },
    ]
    res = ns["export_preferred_hub"](pair_results, tmp_path, "2026-12-11", run_mode="AUTO_PIPELINE")
    assert res["count"] == 3
    csv_path = Path(res["csv_path"])
    assert csv_path.is_file()

    raw_csv = csv_path.read_text(encoding="utf-8-sig")
    for forbidden in (fake_acct, fake_memo, "50000", "999"):
        assert forbidden not in raw_csv

    df = pd.read_csv(csv_path, dtype=str, encoding="utf-8-sig")
    assert list(df.columns) == [
        "common_code", "pref_code", "pref_name", "is_held",
        "pct_pos", "cur_disc", "yld_spread", "liq_p_eok",
        "cust_breach", "verdict", "as_of", "run_mode",
    ]
    assert len(df) == 3
    assert set(df["common_code"]) == {"900010"}
    assert set(df["pref_code"]) == {"900015", "900017", "900019"}

    mf_text = Path(res["manifest_path"]).read_text(encoding="utf-8")
    for forbidden in (fake_acct, fake_memo, "900015", str(tmp_path)):
        assert forbidden not in mf_text
    mf = json.loads(mf_text)
    st03 = mf["stages"]["03_preferred"]
    assert st03 == {
        "as_of": "2026-12-11",
        "run_mode": "AUTO_PIPELINE",
        "count": 3,
        "file": "preferred/preferred_summary_latest.csv",
    }


def test_nb05_upstream_context_prompt_and_mobile_hub_end_to_end(tmp_path):
    # Prepare synthetic 18 & 03 hub CSVs
    ew_csv = tmp_path / "dividend_lab_outputs" / "early_warning" / "first_cut_latest.csv"
    ew_csv.parent.mkdir(parents=True, exist_ok=True)
    ew_csv.write_text(
        "\ufeffcode,name,lights,s1,s2,s3,s4,s5,risk_tier,unbroken_5y,diag_year,diag_dt,as_of,run_mode\n"
        "900001,합성배당A,3,1,1,1,0,0,고위험 (3+등),True,2026,20260401,2026-12-11,AUTO_PIPELINE\n"
        "900002,합성만료B,4,1,1,1,1,0,고위험 (3+등),True,2026,20260401,2026-11-01,AUTO_PIPELINE\n"
        "900003,합성샘플C,3,1,1,1,0,0,고위험 (3+등),True,2026,20260401,2026-12-11,FALLBACK_SAMPLE\n"
        "900010,합성차D,1,0,1,0,0,0,관찰 (1등),True,2026,20260401,2026-12-11,AUTO_PIPELINE\n",
        encoding="utf-8-sig",
    )

    pref_csv = tmp_path / "dividend_lab_outputs" / "preferred" / "preferred_summary_latest.csv"
    pref_csv.parent.mkdir(parents=True, exist_ok=True)
    pref_csv.write_text(
        "\ufeffcommon_code,pref_code,pref_name,is_held,pct_pos,cur_disc,yld_spread,liq_p_eok,cust_breach,verdict,as_of,run_mode\n"
        "900010,900019,합성차3우B,False,12.0,0.50,0.02,5.0,False,유동성 주의,2026-12-11,AUTO_PIPELINE\n"
        "900010,900017,합성차2우B,False,20.0,0.45,0.018,40.0,True,보통주 검토(기준선돌파),2026-12-11,AUTO_PIPELINE\n"
        "900010,900015,합성차우 </script><img src=x>,True,30.0,0.42,0.017,80.0,False,우선주 유리,2026-12-11,AUTO_PIPELINE\n"
        "900001,900005,합성A우,False,NaN,None,0.01,25.0,False,우선주 유리,2026-12-11,AUTO_PIPELINE\n"
        "900002,900025,만료우,True,10.0,0.55,0.02,50.0,False,우선주 매우 유리,2026-10-01,AUTO_PIPELINE\n",
        encoding="utf-8-sig",
    )

    ns05 = _load_nb_symbols(
        NB_05_PATH,
        {
            "load_upstream_pipeline_context",
            "_norm_sig",
            "_calc_evidence_coverage",
            "_parse_red_team_score",
            "_migrate_qual_record",
            "compute_concentration_xray",
            "_build_upstream_prompt_summary",
            "_safe_json_for_script",
            "build_universal_mobile_app_html",
        },
        assign_names={"TICKER_TO_GROUP", "_MOBILE_HTML_TEMPLATE"},
    )

    # 1) load_upstream_pipeline_context checks
    ctx = ns05["load_upstream_pipeline_context"](tmp_path, ref_date="2026-12-11")
    assert len(ctx["preferred"]["900010"]) == 3  # 1:N list preserved, no overwrite!
    assert ctx["early_warning"]["900001"]["is_stale"] is False
    assert ctx["early_warning"]["900001"]["is_fallback"] is False
    assert ctx["early_warning"]["900002"]["is_stale"] is True   # 40 days old > 30
    assert ctx["early_warning"]["900003"]["is_fallback"] is True
    assert ctx["preferred"]["900001"][0]["pct_pos"] is None     # NaN cleaned
    assert ctx["preferred"]["900001"][0]["cur_disc"] is None    # None string cleaned
    assert ctx["preferred"]["900002"][0]["is_stale"] is True

    # 2) Prompt injection rule: only valid & not stale & not fallback & lights >= 2
    ns05["UPSTREAM_CTX"] = ctx
    p_valid = ns05["_build_upstream_prompt_summary"]("900001")
    p_stale = ns05["_build_upstream_prompt_summary"]("900002")
    p_fb = ns05["_build_upstream_prompt_summary"]("900003")
    p_low = ns05["_build_upstream_prompt_summary"]("900010")
    assert "[18번 D-12M 조기경보: 3/5, 고위험 (3+등)]" in p_valid
    assert "18번 D-12M" not in p_stale
    assert "18번 D-12M" not in p_fb
    assert "18번 D-12M" not in p_low

    # 3) build_universal_mobile_app_html checks
    ordered_results = [
        {
            "ticker": "900001",
            "name": "합성배당A",
            "role": "보유중",
            "n_dart": 2,
            "n_pub_ir": 0,
            "n_drv_ir": 0,
            "docs_meta": [],
            # Deliberate KPI severity branch test: grade="유지" + rule_level="재검토-룰경보" -> must count as 재검토!
            "pre_audit": {"rule_level": "재검토-룰경보", "triggers": ["물적분할"], "evidence_quote": "", "source_ref": ""},
            "ai": {
                "overall_grade": "유지",
                "signal_5_div_cut": {"status": "없음", "summary": "정상", "evidence_quote": "배당", "source_ref": "r1"},
                "signal_6_return_policy": {"status": "유지", "summary": "정상", "evidence_quote": "환원", "source_ref": "r1"},
                "signal_7_capital_alloc": {"status": "경고", "summary": "분할", "evidence_quote": "물적분할", "source_ref": "r1"},
                "ir_key_points": [],
                "analyst_comment": "코멘트 </script><script>alert(1)</script>",
                "red_team_risk": "리스크",
                "red_team_score": 4,
            },
        },
        {
            "ticker": "900010",
            "name": "합성차D",
            "role": "보유중",
            "n_dart": 1,
            "n_pub_ir": 0,
            "n_drv_ir": 0,
            "docs_meta": [],
            "pre_audit": {"rule_level": "없음", "triggers": [], "evidence_quote": "", "source_ref": ""},
            "ai": {
                "overall_grade": "유지",
                "signal_5_div_cut": {"status": "없음", "summary": "", "evidence_quote": "", "source_ref": ""},
                "signal_6_return_policy": {"status": "유지", "summary": "", "evidence_quote": "", "source_ref": ""},
                "signal_7_capital_alloc": {"status": "정상", "summary": "", "evidence_quote": "", "source_ref": ""},
                "ir_key_points": [],
                "analyst_comment": "정상 유지",
                "red_team_risk": "",
                "red_team_score": 2,
            },
        },
        {
            "ticker": "900002",
            "name": "합성만료B",
            "role": "관심",
            "n_dart": 1,
            "n_pub_ir": 0,
            "n_drv_ir": 0,
            "docs_meta": [],
            "pre_audit": {"rule_level": "없음", "triggers": [], "evidence_quote": "", "source_ref": ""},
            "ai": {
                "overall_grade": "유지",
                "signal_5_div_cut": {"status": "없음", "summary": "", "evidence_quote": "", "source_ref": ""},
                "signal_6_return_policy": {"status": "유지", "summary": "", "evidence_quote": "", "source_ref": ""},
                "signal_7_capital_alloc": {"status": "정상", "summary": "", "evidence_quote": "", "source_ref": ""},
                "ir_key_points": [],
                "analyst_comment": "만료 테스트",
                "red_team_risk": "",
                "red_team_score": 1,
            },
        },
    ]

    html_out = ns05["build_universal_mobile_app_html"](
        ordered_results,
        as_of_str="2026-12-11",
        upstream_ctx=ctx,
    )

    # XSS & inline onclick & NaN/None guards
    assert "</script><script>" not in html_out.lower()
    assert "</script><img" not in html_out.lower()
    assert "onclick=" not in html_out.lower()
    assert 'data-filter="d12m"' in html_out or '["d12m", "D-12M 경보"]' in html_out

    m_script = re.search(r"<script>\s*(.*?)\s*</script>", html_out, re.S)
    assert m_script is not None
    js_body = m_script.group(1)
    _node_check_js(js_body)

    m_data = re.search(r"const\s+DATA\s*=\s*(\{.*?\});\s*\n", js_body, re.S)
    assert m_data is not None
    raw_json_str = m_data.group(1)
    assert "NaN" not in raw_json_str
    payload = json.loads(raw_json_str)

    # KPI severity order check: 900001 (유지 + 재검토-룰경보) -> cnt_review=1, cnt_keep=2 (900010, 900002)
    assert "유지 2 · 관찰 0 · 재검토 1" in payload["kpis"][0]["sub"]

    row_by_tk = {r["ticker"]: r for r in payload["rows"]}
    # 900001: valid 18번 lights=3, preferred has NaN/None stripped
    assert row_by_tk["900001"]["ew_valid"] is True
    assert row_by_tk["900001"]["ew_lights"] == 3
    assert "NaN" not in row_by_tk["900001"]["pref_ref"]["text"]
    assert "None" not in row_by_tk["900001"]["pref_ref"]["text"]

    # 900002: stale 18번 -> ew_valid=False, ew_expired=True; stale 03번 -> pref_ref=None
    assert row_by_tk["900002"]["ew_valid"] is False
    assert row_by_tk["900002"]["ew_expired"] is True
    assert row_by_tk["900002"]["pref_ref"] is None

    # 900010: 1:N deterministic selection -> is_held (900015) first + "외 2종"
    pref10 = row_by_tk["900010"]["pref_ref"]
    assert pref10["pref_code"] == "900015"
    assert pref10["is_held"] is True
    assert pref10["extra_count"] == 2
    assert "★보유" in pref10["text"]
    assert "외 2종" in pref10["text"]
