"""Unit tests for Phase 1 data enrichment upgrades in colab_screener.ipynb."""
import ast
import json
import math
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
NB_04_PATH = REPO_ROOT / "dividend-backtest" / "notebooks" / "colab_screener.ipynb"


def _load_nb04_funcs(func_names: set[str]) -> dict:
    nb = json.loads(NB_04_PATH.read_text(encoding="utf-8-sig"))
    chunks = []
    for cell in nb.get("cells", []):
        if cell.get("cell_type") != "code":
            continue
        src = "".join(cell.get("source", []))
        cleaned = "\n".join(
            ("# " + ln) if ln.lstrip().startswith(("!", "%")) else ln
            for ln in src.splitlines()
        )
        chunks.append(cleaned)
    tree = ast.parse("\n\n".join(chunks))
    selected = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in func_names
    ]
    mod = ast.Module(body=selected, type_ignores=[])
    ast.fix_missing_locations(mod)
    ns = {"re": re, "math": math}
    exec(compile(mod, str(NB_04_PATH), "exec"), ns)
    return ns


def test_parse_tesstk_summary_dedup_and_fallback():
    ns = _load_nb04_funcs({"_num", "_num_dash0", "_stock_class", "_parse_tesstk_summary"})
    parse_ts = ns["_parse_tesstk_summary"]

    # 1) Latest rcept_no filter + 총계 priority + dsps/end_qy extraction
    rows = [
        {"rcept_no": "20250301000001", "stock_knd": "보통주", "acqs_mth1": "총계",
         "change_qy_acqs": "100", "change_qy_incnr": "50", "change_qy_dsps": "10", "end_qy": "40"},
        {"rcept_no": "20250315000002", "stock_knd": "보통주", "acqs_mth1": "총계",
         "change_qy_acqs": "200", "change_qy_incnr": "120", "change_qy_dsps": "30", "end_qy": "50"},
        {"rcept_no": "20250315000002", "stock_knd": "보통주", "acqs_mth1": "배당가능이익 범위 내 취득",
         "change_qy_acqs": "200", "change_qy_incnr": "120", "change_qy_dsps": "30", "end_qy": "50"},
    ]
    res = parse_ts(rows, stock_kind="common")
    assert res == {"acq": 200.0, "canc": 120.0, "dsps": 30.0, "end_qy": 50.0}

    # 2) Fallback when no 총계/합계 row exists
    rows_no_tot = [
        {"rcept_no": "20250315000002", "stock_knd": "보통주", "acqs_mth1": "직접취득",
         "change_qy_acqs": "80", "change_qy_incnr": "40", "change_qy_dsps": "5", "end_qy": "35"},
        {"rcept_no": "20250315000002", "stock_knd": "보통주", "acqs_mth1": "신탁계약",
         "change_qy_acqs": "20", "change_qy_incnr": "10", "change_qy_dsps": "0", "end_qy": "10"},
        {"rcept_no": "20250315000002", "stock_knd": "보통주", "acqs_mth1": "소계",
         "change_qy_acqs": "100", "change_qy_incnr": "50", "change_qy_dsps": "5", "end_qy": "45"},
    ]
    res2 = parse_ts(rows_no_tot, stock_kind="common")
    assert res2 == {"acq": 100.0, "canc": 50.0, "dsps": 5.0, "end_qy": 45.0}


def test_extract_fs_year_revenue_cis_and_financial_guard():
    ns = _load_nb04_funcs({"_num", "_pick_best_revenue", "extract_fs_year"})
    extract = ns["extract_fs_year"]

    # CIS-only insurance company + sub-revenue decoy with ifrs-full_Revenue
    rows = [
        {"sj_div": "CIS", "account_id": "ifrs-full_Revenue", "account_nm": "수수료수익", "thstrm_amount": "50000000000"},
        {"sj_div": "CIS", "account_id": "ifrs-full_InsuranceRevenue", "account_nm": "보험수익", "thstrm_amount": "900000000000"},
        {"sj_div": "CIS", "account_id": "dart_OperatingIncomeLoss", "account_nm": "영업이익", "thstrm_amount": "120000000000"},
        {"sj_div": "CIS", "account_id": "ifrs-full_ProfitLoss", "account_nm": "당기순이익", "thstrm_amount": "95000000000"},
        {"sj_div": "BS", "account_id": "ifrs-full_Equity", "account_nm": "자본총계", "thstrm_amount": "1500000000000"},
    ]
    res = extract(rows, "thstrm_amount")
    assert res["rev"] == 900000000000.0
    assert res["op"] == 120000000000.0


def test_calc_cal_ym_non_december_fiscal_years():
    ns = _load_nb04_funcs({"_calc_cal_ym"})
    calc = ns["_calc_cal_ym"]

    # 12월 결산
    assert calc(2025, "11013", "12") == "202503"
    assert calc(2025, "11011", "12") == "202512"
    # 3월 결산 (FY2025 = 2025.04 ~ 2026.03)
    assert calc(2025, "11013", "03") == "202506"
    assert calc(2025, "11012", "03") == "202509"
    assert calc(2025, "11014", "03") == "202512"
    assert calc(2025, "11011", "03") == "202603"
    # 6월 결산 (FY2025 = 2025.07 ~ 2026.06)
    assert calc(2025, "11013", "06") == "202509"
    assert calc(2025, "11011", "06") == "202606"


def test_compute_div_yield_ttm_ref_guards():
    ns = _load_nb04_funcs({"compute_div_yield_ttm_ref"})
    fn = ns["compute_div_yield_ttm_ref"]

    # Valid 4 non-consensus quarters
    ft_ok = {
        "quarters": [
            {"is_cons": False, "dps": 500},
            {"is_cons": False, "dps": 500},
            {"is_cons": False, "dps": 500},
            {"is_cons": False, "dps": 500},
            {"is_cons": True, "dps": 600},
        ]
    }
    assert abs(fn(ft_ok, 40000.0, 2000.0) - 0.05) < 1e-9

    # Incomplete (< 4 non-cons quarters) -> None
    assert fn({"quarters": [{"is_cons": False, "dps": 500}] * 3}, 40000.0, 2000.0) is None

    # Sanity bound violation (split mismatch > 3x or < 0.3x) -> None
    assert fn(ft_ok, 40000.0, 500.0) is None
    assert fn(ft_ok, 40000.0, 10000.0) is None


def test_parse_alot_12y_pref_separation_and_split_adjust():
    ns = _load_nb04_funcs({"_num", "_num_dash0", "_stock_class", "parse_alot_12y"})
    # Inject stub dart_get
    fake_rows = {
        2025: [
            {"stlm_dt": "2025-12-31", "se": "주당 액면가액(원)", "stock_knd": "", "thstrm": "100", "frmtrm": "500", "lwfr": "500"},
            {"stlm_dt": "2025-12-31", "se": "주당 현금배당금(원)", "stock_knd": "보통주(분기)", "thstrm": "200", "frmtrm": "800", "lwfr": "700"},
            {"stlm_dt": "2025-12-31", "se": "주당 현금배당금(원)", "stock_knd": "결산배당", "thstrm": "300", "frmtrm": "1200", "lwfr": "1000"},
            {"stlm_dt": "2025-12-31", "se": "주당 현금배당금(원)", "stock_knd": "우선주(결산)", "thstrm": "550", "frmtrm": "2100", "lwfr": "1800"},
        ]
    }
    ns["dart_get"] = lambda ep, corp, cy, **kw: fake_rows.get(cy, [])
    by_y = ns["parse_alot_12y"]("00000001", 2025)

    # 2025: common = 200 + 300 = 500 (pref 550 excluded from common!), pref = 550
    assert by_y[2025]["dps_common"] == 500.0
    assert by_y[2025]["dps_pref"] == 550.0
    # 2024: split ratio = 100/500 = 0.2 -> common (800+1200)*0.2 = 400, pref 2100*0.2 = 420
    assert abs(by_y[2024]["dps_common"] - 400.0) < 1e-9
    assert abs(by_y[2024]["dps_pref"] - 420.0) < 1e-9
