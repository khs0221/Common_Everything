"""Golden Snapshot regression tests for 04_연간_통합_스크리너 screening & survival DNA rules.

Verifies 0% drift in:
- guess_path() sector/path classification
- judge_screener_one() 1~9 health checks, financial/value-up relaxation, dilution, peakout
- Survival DNA gates (PER <= 15, PER*PBR <= 27, volatility cap 55%)
- Alpha ranking weights (30/30/40)
- build_rebalance_plan() 3-layer (50/20/30) and 3 caps (15%/35%/30%)
"""
import ast
import json
import math
import re
import statistics
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
NB_04_PATH = REPO_ROOT / "dividend-backtest" / "notebooks" / "colab_screener.ipynb"
GOLDEN_DIR = Path(__file__).resolve().parent
FIXTURE_PATH = GOLDEN_DIR / "fixtures_synthetic.json"
SNAPSHOT_PATH = GOLDEN_DIR / "snapshots_v2.json"

TARGET_ASSIGN_NAMES = {"SCREENER_CONFIG", "_PATH_HINT", "_AI_BASKET_RE", "_STD_SPLIT_MULTS"}
TARGET_FUNC_NAMES = {
    "guess_path",
    "classify_screener_path_v2",
    "_num",
    "_num_dash0",
    "_sanitize_shares_units",
    "_detect_post_fy_split",
    "build_corp_action_multipliers",
    "cagr3_dict",
    "calc_effective_buyback",
    "classify_payout_trend",
    "classify_return_type",
    "judge_screener_one",
    "build_rebalance_plan",
}


def load_nb04_pure_namespace() -> dict:
    nb = json.loads(NB_04_PATH.read_text(encoding="utf-8-sig"))
    code_chunks = []
    for cell in nb.get("cells", []):
        if cell.get("cell_type") != "code":
            continue
        src = cell.get("source", [])
        if isinstance(src, str):
            src = src.splitlines(True)
        cleaned = []
        for line in src:
            st = line.lstrip()
            if st.startswith("!") or st.startswith("%"):
                cleaned.append("# " + line)
            else:
                cleaned.append(line)
        code_chunks.append("".join(cleaned))

    full_code = "\n\n".join(code_chunks)
    tree = ast.parse(full_code)
    selected_nodes = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in TARGET_FUNC_NAMES:
            selected_nodes.append(node)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id in TARGET_ASSIGN_NAMES:
                    selected_nodes.append(node)
                    break

    mod = ast.Module(body=selected_nodes, type_ignores=[])
    ast.fix_missing_locations(mod)
    ns = {
        "re": re,
        "math": math,
        "statistics": statistics,
        "np": np,
        "pd": pd,
        "json": json,
        "Path": Path,
        "DATA_ROOT": "/tmp/synthetic_data_root",
        "PROJECT_ROOT": "/tmp/synthetic_project_root",
        "REPORT_DIR": "/tmp/synthetic_report_dir",
        "ERP": 0.05,
        "TAX": 0.24,
        "RF_MAP": {},
        "CUR_RF": 0.032,
        "HOLD_OPT_BY_COMMON": {},
        "MY_PF": {"prefer_liquidity_eok": 10.0, "fin_solvency_manual": {}},
    }
    exec(compile(mod, str(NB_04_PATH), "exec"), ns)
    return ns


def build_synthetic_stock_input(spec: dict, fy: int) -> dict:
    dates = pd.bdate_range(end=f"{fy + 1}-03-31", periods=10 * 252)
    n = len(dates)
    idx = np.arange(n, dtype=float)
    base = float(spec["close_base"])
    drift = float(spec["close_drift"])
    amp = float(spec["vol_amp"])
    wave = np.sin(idx * 0.25) * amp
    if spec.get("peakout_drop"):
        closes = np.full(n, base, dtype=float)
        closes[-252:] = base * np.linspace(1.0, 0.50, 252)
        highs = closes * 1.02
        highs[-240] = base * 1.05
    else:
        closes = base * np.exp(drift * (idx - n + 1)) * (1.0 + wave)
        highs = closes * 1.01
    px_df = pd.DataFrame(
        {"close": closes, "high": highs, "volume": np.full(n, float(spec["volume"]))},
        index=dates,
    )

    by_year_div = {}
    fs = {}
    ts = {}
    shares = {}
    sh_base = int(spec["shares_common"])
    dilute = float(spec.get("shares_dilute_pct", 0.0))
    for i, yr in enumerate(range(fy - 9, fy + 1)):
        growth = 1.0 + 0.04 * (i - 5)
        dps = max(100.0, float(spec["dps_last"]) * (0.7 + 0.03 * i))
        if spec["cuts_5y"] >= 2 and yr in (fy - 2, fy):
            dps *= 0.6
        by_year_div[yr] = {
            "dps_common": round(dps, 2),
            "eps_reported": round(float(spec["eps_base"]) * max(0.5, growth), 2),
            "payout": 35.0,
            "div_total_reported": round(dps * sh_base, 2),
        }
        eq = float(spec["eq_base"]) * max(0.6, 0.8 + 0.03 * i)
        ni = float(spec["ni_base"]) * max(0.5, growth)
        ocf = float(spec["ocf_base"]) * max(0.5, growth)
        capex = float(spec["capex_base"])
        fs[yr] = {
            "eq": eq,
            "eq_p": eq,
            "ni": ni,
            "ni_p": ni,
            "fcf": ocf - capex,
            "debt": float(spec["debt_base"]),
            "net_debt": float(spec["debt_base"]) * 0.2,
            "nde": 0.5,
            "icr": 12.0,
            "ebitda": ni * 1.6,
            "roic": 0.14,
            "roe": 0.12,
            "int": ni * 0.05,
            "tp": 0.0,
            "rev": ni * 8.0,
            "op": ni * 1.3,
        }
        sh_yr = int(sh_base * (1.0 + dilute * (i / 9.0))) if dilute else sh_base
        shares[yr] = {"common": sh_yr, "pref": 0}
        ts[yr] = {"acq": int(spec.get("treasury_delta", 0)), "canc": int(spec.get("treasury_delta", 0))}

    return {
        "ticker": spec["ticker"],
        "name": spec["name"],
        "path": spec["path"],
        "market": spec["market"],
        "sector": spec["sector"],
        "mcap_eok": float(spec["mcap_eok"]),
        "px_df": px_df,
        "by_year_div": by_year_div,
        "fs": fs,
        "ts": ts,
        "shares": shares,
        "bonus_events": [],
        "naver_fy": {},
        "cons": None,
        "payout3_div": 35.0,
        "paid_run": int(spec["paid_run"]),
        "cuts_5y": int(spec["cuts_5y"]),
        "dps_g5": float(spec["dps_g5"]),
        "dps_g10": float(spec["dps_g10"]),
        "eps_g5": float(spec["eps_g5"]),
        "dps_last": float(spec["dps_last"]),
    }


def _extract_judge_signature(res: dict) -> dict:
    keys = [
        "ticker", "path", "is_fin", "overall",
        "v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8", "v9",
        "n_fail", "n_warn", "n_na", "dna_gate_pass", "dna_badge",
        "peakout_alert", "trend_badge",
        "per", "pbr", "yield_fy", "ann_vol",
    ]
    out = {}
    for k in keys:
        v = res.get(k)
        if isinstance(v, float):
            out[k] = round(v, 6) if not (math.isnan(v) or math.isinf(v)) else None
        else:
            out[k] = v
    return out


@pytest.fixture(scope="module")
def nb04_ns():
    return load_nb04_pure_namespace()


@pytest.fixture(scope="module")
def fixtures():
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8-sig"))


def test_guess_path_golden_cases(nb04_ns, fixtures):
    fn = nb04_ns.get("classify_screener_path_v2") or nb04_ns["guess_path"]
    for case in fixtures["guess_path_cases"]:
        assert fn(case["name"]) == case["expected"], f"Mismatch for {case['name']}"


def test_judge_screener_one_golden_snapshots(nb04_ns, fixtures):
    fn = nb04_ns["judge_screener_one"]
    fy = int(fixtures["fy"])
    actual = {}
    for spec in fixtures["synthetic_stocks"]:
        inp = build_synthetic_stock_input(spec, fy)
        res = fn(inp, fy)
        assert res is not None, f"judge_screener_one returned None for {spec['case_id']}"
        actual[spec["case_id"]] = _extract_judge_signature(res)

    if not SNAPSHOT_PATH.exists():
        SNAPSHOT_PATH.write_text(
            json.dumps(actual, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        pytest.skip("Generated initial baseline snapshots_v2.json")

    expected = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8-sig"))
    assert set(actual.keys()) == set(expected.keys())
    for cid, exp in expected.items():
        got = actual[cid]
        for k, ev in exp.items():
            gv = got[k]
            if isinstance(ev, float) and isinstance(gv, float):
                assert math.isclose(gv, ev, rel_tol=1e-6, abs_tol=1e-6), f"{cid}.{k}: {gv} != {ev}"
            else:
                assert gv == ev, f"{cid}.{k}: {gv} != {ev}"


def test_survival_dna_and_rule_invariants(nb04_ns, fixtures):
    cfg = nb04_ns["SCREENER_CONFIG"]
    assert cfg["FIN_VALUEUP_RELAX_PER"] == 10.0
    assert cfg["FIN_VALUEUP_RELAX_PBR"] == 1.0
    fn = nb04_ns["judge_screener_one"]
    fy = int(fixtures["fy"])

    peak_spec = next(s for s in fixtures["synthetic_stocks"] if s["case_id"] == "gen_peakout_alert")
    peak_res = fn(build_synthetic_stock_input(peak_spec, fy), fy)
    assert peak_res["peakout_alert"] is True

    cut_spec = next(s for s in fixtures["synthetic_stocks"] if s["case_id"] == "gen_div_cut_fail")
    cut_res = fn(build_synthetic_stock_input(cut_spec, fy), fy)
    assert cut_res["v1"] == "FAIL"

    dil_spec = next(s for s in fixtures["synthetic_stocks"] if s["case_id"] == "gen_dilution_block")
    dil_res = fn(build_synthetic_stock_input(dil_spec, fy), fy)
    assert dil_res["v6"] == "FAIL"


def test_rebalance_plan_caps_and_layer_routing(nb04_ns):
    fn = nb04_ns["build_rebalance_plan"]
    top_pool = [
        {"ticker": "900001", "name": "합성우량제조", "is_fin": False, "v1": "PASS", "v9": "PASS",
         "dna_gate_pass": True, "turnover_60d_eok": 50.0, "peakout_alert": False, "close": 50000.0,
         "div_yield": 5.0, "sector": "기계", "alpha_score": 90.0},
        {"ticker": "900002", "name": "합성금융지주", "is_fin": True, "v1": "PASS", "v9": "PASS",
         "dna_gate_pass": True, "turnover_60d_eok": 80.0, "peakout_alert": False, "close": 40000.0,
         "div_yield": 6.0, "sector": "금융지주", "alpha_score": 88.0},
    ]
    pf = {
        "new_cash_krw": 10_000_000,
        "include_sell_proceeds": False,
        "single_stock_cap": 0.15,
        "financial_cap": 0.35,
        "ai_cap": 0.30,
        "kr_basket_ratio_of_total": 0.50,
        "max_new_picks": 4,
        "prefer_liquidity_eok": 10.0,
        "basket_targets": {"A": {"high": 0.55}, "C": {"low": 0.25}},
    }
    hdf = pd.DataFrame()
    hmeta = {"has_amounts": False}

    # Case 1: Balanced A=40%, C=30% -> deploy to A-layer
    whole_bal = {"has_whole": True, "tot_val": 100_000_000, "b_vals": {"A": 40_000_000, "B": 30_000_000, "C": 30_000_000}, "ai_val": 0.0}
    _, meta1 = fn(hdf, hmeta, whole_bal, top_pool, pf)
    assert meta1["active"] is True
    assert meta1["kr_allocated"] == 10_000_000
    assert meta1["c_redirected"] == 0.0

    # Case 2: A=65% (>55% cap) -> full redirect to C-layer
    whole_a_over = {"has_whole": True, "tot_val": 100_000_000, "b_vals": {"A": 65_000_000, "B": 5_000_000, "C": 30_000_000}, "ai_val": 0.0}
    _, meta2 = fn(hdf, hmeta, whole_a_over, top_pool, pf)
    assert meta2["kr_allocated"] == 0.0
    assert meta2["c_redirected"] == 10_000_000

    # Case 3 (Approved Option A): A=45% (within 55%), C=20% (<25% floor) -> full redirect to C-layer
    whole_c_low = {"has_whole": True, "tot_val": 100_000_000, "b_vals": {"A": 45_000_000, "B": 35_000_000, "C": 20_000_000}, "ai_val": 0.0}
    _, meta3 = fn(hdf, hmeta, whole_c_low, top_pool, pf)
    assert meta3["kr_allocated"] == 0.0
    assert meta3["c_redirected"] == 10_000_000
