"""Comprehensive test suite for Corporate SPC Lite."""

from __future__ import annotations

import gzip
import json
import math
import sys
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = PKG_DIR.parent
if str(PKG_DIR) not in sys.path:
    sys.path.insert(0, str(PKG_DIR))

from adapters import (  # noqa: E402
    FinancialPoint,
    PitJsonlAdapter,
    TabularAdapter,
    compute_coverage,
    is_contiguous_period,
    parse_period_key,
)
from cli import main as cli_main  # noqa: E402
from metrics import (  # noqa: E402
    D2_MR2,
    DEFAULT_ROE_LSL,
    ROE_SIGMA_FLOOR,
    analyze_control_chart,
    compute_capability,
    compute_sector_residuals,
    diagnose_ticker,
)
from report import render_html_report  # noqa: E402

PIT_DATA_PATH = REPO_ROOT / "dividend-backtest" / "data" / "kr_fundamentals_pit.jsonl.gz"
QUARTERLY_SAMPLE_PATH = PKG_DIR / "sample_data" / "quarterly_sample.jsonl"


# ---------------------------------------------------------------------------
# 1. Exact Analytical Verification Tests
# ---------------------------------------------------------------------------


def test_capability_symmetric_exact_match() -> None:
    """On symmetric data, sqrt(2)-normalized median-anchored P_pl_down MUST equal P_pl."""
    vals = [6.0, 8.0, 10.0, 12.0, 14.0]
    lsl = 5.0
    cap = compute_capability(vals, lsl=lsl)

    expected_mean = 10.0
    expected_std = math.sqrt(40.0 / 4.0)  # sqrt(10)
    expected_ppl = (expected_mean - lsl) / (3.0 * expected_std)
    expected_se = math.sqrt(1.0 / (9.0 * 5.0) + (expected_ppl ** 2) / (2.0 * 4.0))
    expected_lcb = expected_ppl - 1.64485 * expected_se

    assert cap["status"] == "OK"
    assert cap["n"] == 5
    assert cap["low_sample_warning"] is True
    assert math.isclose(cap["mean"], expected_mean, rel_tol=1e-12)
    assert math.isclose(cap["std"], expected_std, rel_tol=1e-12)
    assert math.isclose(cap["s_down"], expected_std, rel_tol=1e-12)
    assert math.isclose(cap["ppl"], expected_ppl, rel_tol=1e-12)
    assert math.isclose(cap["ppl_down"], expected_ppl, rel_tol=1e-12)
    assert math.isclose(cap["ppl_lcb"], expected_lcb, rel_tol=1e-12)


def test_capability_right_skewed_rewards_upside() -> None:
    """Right-skewed upside spike should hurt P_pl more than downside P_pl_down."""
    vals = [9.5, 10.0, 10.0, 10.5, 25.0]
    cap = compute_capability(vals, lsl=5.0)
    assert cap["status"] == "OK"
    assert cap["ppl_down"] is not None
    assert cap["ppl_down"] > cap["ppl"]


def test_imr_phase1_phase2_exact_limits() -> None:
    """Verify exact Phase I baseline CL/LCL/UCL and out-of-sample Phase II LCL breach."""
    series = [
        ("2019", 10.0),
        ("2020", 12.0),
        ("2021", 10.0),
        ("2022", 12.0),
        ("2023", 10.0),
        ("2024", 1.0),  # sharp breakdown
    ]
    res = analyze_control_chart(series, lsl=5.0, sigma_floor=0.5)
    # Baseline = [10, 12, 10, 12, 10] -> mean = 10.8, all 4 MRs = 2.0 -> mean_mr = 2.0
    expected_cl = 10.8
    expected_sigma = 2.0 / D2_MR2
    expected_lcl = expected_cl - 3.0 * expected_sigma
    expected_ucl = expected_cl + 3.0 * expected_sigma

    assert math.isclose(res["cl_base"], expected_cl, rel_tol=1e-12)
    assert math.isclose(res["sigma_mr_base"], expected_sigma, rel_tol=1e-12)
    assert math.isclose(res["lcl_base"], expected_lcl, rel_tol=1e-12)
    assert math.isclose(res["ucl_base"], expected_ucl, rel_tol=1e-12)
    assert res["lcl_breach"] is True
    assert res["mr_shock_breach"] is True
    assert res["has_period_gap"] is False


def test_sector_residual_excludes_self_and_computes_exact_median() -> None:
    """Sector median must strictly exclude self."""
    universe = [
        FinancialPoint("000001", "Target", "tech", "2024", 20.0, 100.0, 20.0, 5.0),
        FinancialPoint("000002", "Peer1", "tech", "2024", 8.0, 100.0, 20.0, 5.0),
        FinancialPoint("000003", "Peer2", "tech", "2024", 10.0, 100.0, 20.0, 5.0),
        FinancialPoint("000004", "Peer3", "tech", "2024", 12.0, 100.0, 20.0, 5.0),
    ]
    res = compute_sector_residuals(universe, "000001", "roe")
    assert res["benchmark_source"] == "sector"
    assert res["min_peer_count"] == 3
    row = res["series"][0]
    assert math.isclose(row["benchmark_median"], 10.0, rel_tol=1e-12)
    assert math.isclose(row["residual"], 10.0, rel_tol=1e-12)


# ---------------------------------------------------------------------------
# 2. Edge Cases & Data Integrity Tests
# ---------------------------------------------------------------------------


def test_insufficient_data_and_partial_metric_sufficiency() -> None:
    """n < 5 returns INSUFFICIENT_DATA; valid Coverage still produces a diagnosis when ROE n < 5."""
    cap = compute_capability([10.0, 11.0, 12.0, 13.0], lsl=5.0)
    assert cap["status"] == "INSUFFICIENT_DATA"
    assert cap["ppl"] is None

    # 4 valid ROE years (n=4 < 5), 6 valid Coverage years (n=6 >= 5)
    universe = []
    for i, yr in enumerate(["2019", "2020", "2021", "2022", "2023", "2024"]):
        roe = None if i < 2 else 10.0 + i * 0.2
        universe.append(FinancialPoint("111111", "PartialCo", "bank", yr, roe, 3000.0, 1000.0, 3.0))
        for p_idx in range(3):
            universe.append(
                FinancialPoint(f"22222{p_idx}", f"Peer{p_idx}", "bank", yr, 9.0, 2500.0, 1000.0, 2.5)
            )

    diag = diagnose_ticker(universe, "111111")
    assert diag["roe"]["spc"]["status"] == "INSUFFICIENT_DATA"
    assert diag["coverage"]["spc"]["status"] != "INSUFFICIENT_DATA"
    assert diag["signal"] != "INSUFFICIENT_DATA"
    assert "1/2" in diag["completeness"]


def test_zero_and_near_zero_variance_no_inf_or_nan() -> None:
    """Exact zero and near-zero (1e-15) variance must never raise or emit inf/nan."""
    for vals, expected_status in [
        ([10.0, 10.0, 10.0, 10.0, 10.0], "CONSTANT_ABOVE_LSL"),
        ([10.0, 10.0 + 1e-15, 10.0, 10.0 - 1e-15, 10.0], "CONSTANT_ABOVE_LSL"),
        ([3.0, 3.0, 3.0, 3.0, 3.0], "CONSTANT_BELOW_LSL"),
    ]:
        cap = compute_capability(vals, lsl=5.0)
        assert cap["status"] == expected_status
        assert cap["ppl"] is None
        assert cap["ppl_down"] is None
        assert cap["ppl_lcb"] is None
        # Strict JSON serialization without NaN/Inf
        json.dumps(cap, allow_nan=False)


def test_period_helpers_and_non_contiguous_gaps() -> None:
    assert parse_period_key("2024") == (2024, 0)
    assert parse_period_key("2024Q3") == (2024, 3)
    assert parse_period_key("2024-Q1") == (2024, 1)
    assert is_contiguous_period("2023", "2024") is True
    assert is_contiguous_period("2022", "2024") is False
    assert is_contiguous_period("2023Q4", "2024Q1") is True
    assert is_contiguous_period("2024Q1", "2024Q3") is False

    # Gap between 2020 and 2022 must be flagged and excluded from MR
    series = [
        ("2019", 10.0),
        ("2020", 11.0),
        ("2022", 25.0),  # gap from 2020 -> 2022 should NOT be used as MR
        ("2023", 24.0),
        ("2024", 23.0),
    ]
    spc = analyze_control_chart(series, lsl=5.0, sigma_floor=0.5)
    assert spc["has_period_gap"] is True
    # Only contiguous pairs in baseline (2019->2020: MR=1.0, 2022->2023: MR=1.0) -> mean_mr=1.0
    assert math.isclose(spc["mean_mr_base"], 1.0, rel_tol=1e-12)


def test_zero_dps_after_payout_and_negative_eps_coverage() -> None:
    """Negative EPS with positive DPS preserves negative coverage; DPS cut to 0 triggers flag."""
    assert math.isclose(compute_coverage(-500.0, 1000.0), -0.5, rel_tol=1e-12)
    assert compute_coverage(500.0, 0.0) is None

    universe = [
        FinancialPoint("333333", "CutDivCo", "general", "2020", 11.0, 2000.0, 500.0, 4.0),
        FinancialPoint("333333", "CutDivCo", "general", "2021", 11.2, 2100.0, 500.0, 4.2),
        FinancialPoint("333333", "CutDivCo", "general", "2022", 10.8, 1900.0, 500.0, 3.8),
        FinancialPoint("333333", "CutDivCo", "general", "2023", 11.1, 2050.0, 500.0, 4.1),
        FinancialPoint("333333", "CutDivCo", "general", "2024", 10.9, 1800.0, 0.0, None),
    ]
    diag = diagnose_ticker(universe, "333333")
    assert diag["zero_dps_after_payout"] is True
    assert diag["signal"] in {"WATCH", "LCL_BREACH"}


def test_negative_equity_roe_sign_flip_guard(tmp_path: Path) -> None:
    """Negative equity must null ROE and set equity_negative=True even if raw ROE is positive."""
    pit_file = tmp_path / "pit_neg_eq.jsonl.gz"
    rec = {
        "ticker": "999001",
        "name": "NegEquityCo",
        "path": "general",
        "snapshots": {
            "2024": {
                "roe": {"2023": 0.12, "2024": 0.45},  # fake positive ROE when NI<0 and Eq<0
                "equity": {"2023": 1000.0, "2024": -500.0},
                "eps_reported": {"2023": 100.0, "2024": -200.0},
                "dps_common": {"2023": 50.0, "2024": 50.0},
            }
        },
    }
    with gzip.open(pit_file, "wt", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")

    pts, _ = PitJsonlAdapter(pit_file).load_universe("2024")
    by_yr = {p.period: p for p in pts}
    assert by_yr["2023"].equity_negative is False
    assert math.isclose(by_yr["2023"].roe, 12.0, rel_tol=1e-12)
    assert by_yr["2024"].equity_negative is True
    assert by_yr["2024"].roe is None
    assert math.isclose(by_yr["2024"].coverage, -4.0, rel_tol=1e-12)


def test_small_sector_series_wide_market_fallback_excludes_self() -> None:
    """3 tickers in sector including self = only 2 peers (< 3) -> series-wide market_fallback."""
    universe = []
    for yr in ["2020", "2021", "2022", "2023", "2024"]:
        # 3 tickers in niche sector (only 2 peers excluding self!)
        universe.append(FinancialPoint("000101", "Self", "niche", yr, 12.0, 1000.0, 500.0, 2.0))
        universe.append(FinancialPoint("000102", "PeerA", "niche", yr, 10.0, 1000.0, 500.0, 2.0))
        universe.append(FinancialPoint("000103", "PeerB", "niche", yr, 11.0, 1000.0, 500.0, 2.0))
        # Market peers in general sector
        universe.append(FinancialPoint("000201", "Mkt1", "general", yr, 6.0, 1000.0, 500.0, 2.0))
        universe.append(FinancialPoint("000202", "Mkt2", "general", yr, 7.0, 1000.0, 500.0, 2.0))
        universe.append(FinancialPoint("000203", "Mkt3", "general", yr, 8.0, 1000.0, 500.0, 2.0))

    res = compute_sector_residuals(universe, "000101", "roe")
    assert res["benchmark_source"] == "market_fallback"
    assert res["min_peer_count"] == 2
    assert res["fallback_reason"] is not None
    # All 5 periods use all-market peers excluding self: [10, 11, 6, 7, 8] -> median = 8.0
    for row in res["series"]:
        assert math.isclose(row["benchmark_median"], 8.0, rel_tol=1e-12)


# ---------------------------------------------------------------------------
# 3. Peakout vs Steady Compounder Guardrail Tests
# ---------------------------------------------------------------------------


def test_peakout_overextended_and_rollover_vs_steady_compounder() -> None:
    """Verify PEAKOUT_OVEREXTENDED, PEAKOUT_ROLLOVER, and Steady Compounder guardrail."""
    # A) Steady compounder: min ROE >= 7.0% and CV < 0.25 -> guardrail suppresses peakout
    comp_universe = [
        FinancialPoint("C00001", "Compounder", "general", str(2017 + i), r, 3000.0, 1000.0, 3.0)
        for i, r in enumerate([12.0, 12.4, 12.8, 13.2, 13.6, 14.0, 14.5, 16.5])
    ]
    comp_diag = diagnose_ticker(comp_universe, "C00001")
    assert comp_diag["peakout"]["is_steady_compounder"] is True
    assert comp_diag["peakout"]["peakout_risk"] is False
    assert comp_diag["signal"] == "STABLE"

    # B) Cyclical overextended peak
    over_universe = [
        FinancialPoint("P00001", "CyclicalOver", "general", str(2017 + i), r, 3000.0, 1000.0, 3.0)
        for i, r in enumerate([3.5, 4.2, 6.0, 5.5, 4.8, 7.0, 8.2, 26.0])
    ]
    over_diag = diagnose_ticker(over_universe, "P00001")
    assert over_diag["peakout"]["is_steady_compounder"] is False
    assert over_diag["peakout"]["peakout_type"] == "PEAKOUT_OVEREXTENDED"
    assert over_diag["signal"] == "PEAKOUT_RISK"

    # C) Cyclical rollover peak (n >= 6)
    roll_universe = [
        FinancialPoint("P00002", "CyclicalRoll", "general", str(2018 + i), r, 3000.0, 1000.0, 3.0)
        for i, r in enumerate([4.0, 5.5, 6.0, 7.0, 22.0, 14.0])
    ]
    roll_diag = diagnose_ticker(roll_universe, "P00002")
    assert roll_diag["peakout"]["is_steady_compounder"] is False
    assert roll_diag["peakout"]["peakout_type"] == "PEAKOUT_ROLLOVER"
    assert roll_diag["signal"] == "PEAKOUT_RISK"


# ---------------------------------------------------------------------------
# 4. Strict Look-Ahead Bias Tests (PIT + Tabular)
# ---------------------------------------------------------------------------


def test_zero_lookahead_pit_and_snapshot_bounds(tmp_path: Path) -> None:
    """Injecting extreme t+1 snapshot & act_dps MUST NOT alter diagnosis at as_of=t."""
    base_rec = {
        "ticker": "005930",
        "name": "TestSemi",
        "path": "general",
        "act_dps": {"2024": 999999.0},
        "snapshots": {
            "2023": {
                "roe": {"2019": 0.10, "2020": 0.11, "2021": 0.12, "2022": 0.11, "2023": 0.10},
                "eps_reported": {"2019": 3000, "2020": 3100, "2021": 3200, "2022": 3100, "2023": 3000},
                "dps_common": {"2019": 1000, "2020": 1000, "2021": 1000, "2022": 1000, "2023": 1000},
                "equity": {"2019": 1e12, "2020": 1e12, "2021": 1e12, "2022": 1e12, "2023": 1e12},
            },
            "2024": {
                "roe": {"2019": 0.10, "2020": 0.11, "2021": 0.12, "2022": 0.11, "2023": 0.10, "2024": 0.11},
                "eps_reported": {"2019": 3000, "2020": 3100, "2021": 3200, "2022": 3100, "2023": 3000, "2024": 3100},
                "dps_common": {"2019": 1000, "2020": 1000, "2021": 1000, "2022": 1000, "2023": 1000, "2024": 1000},
                "equity": {"2019": 1e12, "2020": 1e12, "2021": 1e12, "2022": 1e12, "2023": 1e12, "2024": 1e12},
            },
        },
    }
    mutated_rec = json.loads(json.dumps(base_rec))
    # Mutate future 2024 snapshot (including retroactive restatement of 2023!), top-level act_dps,
    # and inject a stray "2024" fiscal-year key inside snapshot "2023" to verify yr <= effective_year filtering.
    mutated_rec["act_dps"] = {"2023": 0.0, "2024": 0.0}
    mutated_rec["snapshots"]["2023"]["roe"]["2024"] = -0.99
    mutated_rec["snapshots"]["2023"]["eps_reported"]["2024"] = -99999
    mutated_rec["snapshots"]["2023"]["dps_common"]["2024"] = 0.0
    mutated_rec["snapshots"]["2024"]["roe"]["2023"] = -0.95
    mutated_rec["snapshots"]["2024"]["roe"]["2024"] = -0.99
    mutated_rec["snapshots"]["2024"]["dps_common"]["2023"] = 0.0

    f_base = tmp_path / "base.jsonl.gz"
    f_mut = tmp_path / "mut.jsonl.gz"
    for fpath, rec in ((f_base, base_rec), (f_mut, mutated_rec)):
        with gzip.open(fpath, "wt", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")

    u1, m1 = PitJsonlAdapter(f_base).load_universe(as_of_period="2023")
    u2, m2 = PitJsonlAdapter(f_mut).load_universe(as_of_period="2023")
    d1 = diagnose_ticker(u1, "005930")
    d2 = diagnose_ticker(u2, "005930")

    assert json.dumps(d1, sort_keys=True, allow_nan=False) == json.dumps(d2, sort_keys=True, allow_nan=False)
    assert "2024" not in d2["periods"]
    assert m1["is_stale"] is False
    assert m1["effective_snapshot_year"] == "2023"

    # Quarterly as_of_period must be rejected for PIT annual snapshots
    with pytest.raises(ValueError, match="quarterly"):
        PitJsonlAdapter(f_base).load_universe(as_of_period="2024Q2")

    # Earlier than min snapshot must raise ValueError
    with pytest.raises(ValueError):
        PitJsonlAdapter(f_base).load_universe(as_of_period="2017")

    # Later than max snapshot must raise ValueError unless allow_stale=True
    with pytest.raises(ValueError):
        PitJsonlAdapter(f_base, allow_stale=False).load_universe(as_of_period="2026")

    _, m_stale = PitJsonlAdapter(f_base, allow_stale=True).load_universe(as_of_period="2026")
    assert m_stale["is_stale"] is True
    assert m_stale["effective_snapshot_year"] == "2024"


def test_zero_lookahead_tabular(tmp_path: Path) -> None:
    """Injecting extreme future rows in tabular JSONL MUST NOT alter as_of diagnosis."""
    rows_base = [
        {"ticker": "T00001", "name": "TabCo", "sector": "tech", "period": f"2023Q{q}", "roe": 12.0 + q * 0.2, "eps": 2000, "dps": 800}
        for q in range(1, 5)
    ] + [
        {"ticker": "T00001", "name": "TabCo", "sector": "tech", "period": "2024Q1", "roe": 12.5, "eps": 2100, "dps": 800}
    ]
    rows_future = rows_base + [
        {"ticker": "T00001", "name": "TabCo", "sector": "tech", "period": "2024Q2", "roe": -80.0, "eps": -9000, "dps": 0}
    ]

    p1 = tmp_path / "tab1.jsonl"
    p2 = tmp_path / "tab2.jsonl"
    p1.write_text("\n".join(json.dumps(r) for r in rows_base) + "\n", encoding="utf-8")
    p2.write_text("\n".join(json.dumps(r) for r in rows_future) + "\n", encoding="utf-8")

    u1, _ = TabularAdapter(p1).load_universe(as_of_period="2024Q1")
    u2, _ = TabularAdapter(p2).load_universe(as_of_period="2024Q1")
    d1 = diagnose_ticker(u1, "T00001")
    d2 = diagnose_ticker(u2, "T00001")
    assert json.dumps(d1, sort_keys=True, allow_nan=False) == json.dumps(d2, sort_keys=True, allow_nan=False)


# ---------------------------------------------------------------------------
# 5. CLI Smoke Test & HTML/SVG Hygiene Test
# ---------------------------------------------------------------------------


def test_cli_pit_smoke_and_html_hygiene(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Run CLI on real PIT dataset, verify HTML escaping, SVG presence, zero local paths/URLs, strict JSON."""
    out_html = tmp_path / "pit_report.html"
    out_json = tmp_path / "pit_report.json"

    rc = cli_main([
        "--source", "pit",
        "--input", str(PIT_DATA_PATH),
        "--as-of", "2024",
        "--output", str(out_html),
        "--json-output", str(out_json),
    ])
    assert rc == 0
    assert out_html.exists() and out_html.stat().st_size > 2000
    assert out_json.exists()

    html_text = out_html.read_text(encoding="utf-8")
    assert "KT&amp;G" in html_text
    assert "<svg" in html_text
    assert "/home/" not in html_text
    assert "/Users/" not in html_text
    assert "http://" not in html_text
    assert "https://" not in html_text

    # Strict JSON validation (no NaN/Inf)
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    json.dumps(payload, allow_nan=False)
    assert len(payload["results"]) == 5

    by_ticker = {r["ticker"]: r for r in payload["results"]}
    # 삼성카드 (financial_holding: only 2 tickers in universe -> 1 peer < 3 -> market_fallback)
    assert by_ticker["029780"]["roe"]["residual"]["benchmark_source"] == "market_fallback"
    # KB금융 has n=4 ROE (INSUFFICIENT_DATA) but valid Coverage (1/2 partial diagnosis)
    assert by_ticker["105560"]["roe"]["spc"]["status"] == "INSUFFICIENT_DATA"
    assert by_ticker["105560"]["coverage"]["spc"]["status"] != "INSUFFICIENT_DATA"
    assert "1/2" in by_ticker["105560"]["completeness"]


def test_cli_quarterly_sample_and_unknown_tickers(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Verify quarterly_sample.jsonl covers all 6 archetypes and unknown ticker handling."""
    out_html = tmp_path / "q_report.html"
    out_json = tmp_path / "q_report.json"

    rc = cli_main([
        "--source", "jsonl",
        "--input", str(QUARTERLY_SAMPLE_PATH),
        "--output", str(out_html),
        "--json-output", str(out_json),
    ])
    assert rc == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    by_t = {r["ticker"]: r for r in payload["results"]}
    assert by_t["Q00001"]["signal"] == "STABLE"
    assert by_t["Q00002"]["signal"] == "PEAKOUT_RISK"
    assert by_t["Q00003"]["signal"] == "LCL_BREACH"
    assert by_t["Q00004"]["signal"] == "WATCH"
    assert by_t["Q00005"]["roe"]["residual"]["benchmark_source"] == "market_fallback"
    assert by_t["Q00006"]["signal"] == "INSUFFICIENT_DATA"

    # Unknown ticker only -> non-zero exit
    rc_bad = cli_main([
        "--source", "jsonl",
        "--input", str(QUARTERLY_SAMPLE_PATH),
        "--tickers", "NO_SUCH_TICKER",
        "--output", str(tmp_path / "bad.html"),
    ])
    assert rc_bad != 0
    captured = capsys.readouterr()
    assert "Unknown ticker skipped" in captured.err


def test_html_xss_escaping_and_constant_svg_range() -> None:
    """Dynamic names/sectors with HTML special characters must be escaped cleanly."""
    universe = [
        FinancialPoint("X00001", '<script>alert("x")</script>&Co', 'a"b<c>', f"202{i}", 10.0, 1000.0, 500.0, 2.0)
        for i in range(5)
    ]
    diag = diagnose_ticker(universe, "X00001")
    html_text = render_html_report([diag], metadata={"source": "test", "as_of_period": "2024"})
    assert "<script>" not in html_text
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;&amp;Co" in html_text
    assert "<svg" in html_text


def test_latest_equity_negative_escalates_to_lcl_breach() -> None:
    """Latest-period equity <= 0 must escalate to LCL_BREACH (never STABLE) with Korean warning."""
    universe = [
        FinancialPoint("E00001", "ImpairedCo", "general", "2019", 12.0, 2000.0, 500.0, 4.0, False),
        FinancialPoint("E00001", "ImpairedCo", "general", "2020", 12.2, 2050.0, 500.0, 4.1, False),
        FinancialPoint("E00001", "ImpairedCo", "general", "2021", 12.1, 2020.0, 500.0, 4.04, False),
        FinancialPoint("E00001", "ImpairedCo", "general", "2022", 12.3, 2080.0, 500.0, 4.16, False),
        FinancialPoint("E00001", "ImpairedCo", "general", "2023", 12.4, 2100.0, 500.0, 4.2, False),
        # Latest period has equity <= 0 (so ROE is nulled); prior 5 ROE values were steady!
        FinancialPoint("E00001", "ImpairedCo", "general", "2024", None, 2100.0, 500.0, 4.2, True),
    ]
    diag = diagnose_ticker(universe, "E00001")
    assert diag["latest_equity_negative"] is True
    assert diag["signal"] == "LCL_BREACH"
    assert any("최신 기수 자본잠식(자본≤0) 감지" in line for line in diag["commentary"])


def test_tabular_file_format_canonicalization_and_dedup(tmp_path: Path) -> None:
    """TabularAdapter respects explicit file_format, canonicalizes periods, and deduplicates last-row-wins."""
    # File without .csv extension loaded with explicit file_format="csv"
    data_file = tmp_path / "records.dat"
    data_file.write_text(
        "ticker,name,sector,period,roe,eps,dps\n"
        "A00001,Alpha,tech,2024-Q3,10.0,1000,500\n"
        "A00001,Alpha,tech,2024q3,14.0,1400,500\n"
        "A00002,Beta,tech,2024Q3,11.0,1100,500\n"
        "A00003,Gamma,tech,2024-q3,12.0,1200,500\n"
        "A00004,Delta,tech,2024Q3,13.0,1300,500\n",
        encoding="utf-8",
    )
    pts, meta = TabularAdapter(data_file, file_format="csv").load_universe()
    assert meta["source"] == "csv"
    assert len(pts) == 4  # A00001 duplicate collapsed (last-row-wins)
    a1 = next(p for p in pts if p.ticker == "A00001")
    assert a1.period == "2024Q3"
    assert math.isclose(a1.roe, 14.0, rel_tol=1e-12)

    # All 3 peers share canonical "2024Q3" so sector median works
    res = compute_sector_residuals(pts, "A00001", "roe")
    assert res["benchmark_source"] == "sector"
    assert res["min_peer_count"] == 3
    assert math.isclose(res["series"][0]["benchmark_median"], 12.0, rel_tol=1e-12)


def test_weakness_attribution_sector_wide_when_residual_improves() -> None:
    """When res_t < 0 but bench fell sharply and residual improved (res_delta > 0), attribute SECTOR_WIDE."""
    universe = [
        # Period 2023: Target=12, Sector median=16 -> res=-4
        FinancialPoint("W00001", "Target", "tech", "2023", 12.0, 1000, 500, 2.0),
        FinancialPoint("W00002", "P1", "tech", "2023", 15.0, 1000, 500, 2.0),
        FinancialPoint("W00003", "P2", "tech", "2023", 16.0, 1000, 500, 2.0),
        FinancialPoint("W00004", "P3", "tech", "2023", 17.0, 1000, 500, 2.0),
        # Period 2024: Target=9 (dropped 3), Sector median=10 (dropped 6) -> res=-1 (improved by +3!)
        FinancialPoint("W00001", "Target", "tech", "2024", 9.0, 1000, 500, 2.0),
        FinancialPoint("W00002", "P1", "tech", "2024", 9.0, 1000, 500, 2.0),
        FinancialPoint("W00003", "P2", "tech", "2024", 10.0, 1000, 500, 2.0),
        FinancialPoint("W00004", "P3", "tech", "2024", 11.0, 1000, 500, 2.0),
    ]
    res = compute_sector_residuals(universe, "W00001", "roe")
    assert res["weakness_attribution"] == "SECTOR_WIDE"
    assert res["company_specific_weakness"] is False


def test_cli_clean_error_exit_on_invalid_as_of_or_missing_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI catches FileNotFoundError and ValueError cleanly and returns exit code 1."""
    rc_missing = cli_main([
        "--source", "jsonl",
        "--input", str(tmp_path / "does_not_exist.jsonl"),
        "--output", str(tmp_path / "out.html"),
    ])
    assert rc_missing == 1
    assert "[ERROR]" in capsys.readouterr().err

    rc_qtr = cli_main([
        "--source", "pit",
        "--input", str(PIT_DATA_PATH),
        "--as-of", "2024Q2",
        "--output", str(tmp_path / "out.html"),
    ])
    assert rc_qtr == 1
    assert "[ERROR]" in capsys.readouterr().err


def test_cli_from_watchlist_loads_watchlist_tickers(tmp_path: Path) -> None:
    """CLI --from-watchlist loads dart_stock_code/stock_code in order and renders HTML."""
    wl_path = tmp_path / "watchlist.json"
    wl_path.write_text(
        json.dumps(
            [
                {"name": "제일기획", "stock_code": "030000", "dart_stock_code": "030000"},
                {"name": "삼성카드", "stock_code": "029780", "dart_stock_code": "029780"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    out_html = tmp_path / "wl_spc.html"
    rc = cli_main([
        "--source", "pit",
        "--from-watchlist", str(wl_path),
        "--output", str(out_html),
    ])
    assert rc == 0
    text = out_html.read_text(encoding="utf-8")
    assert "제일기획" in text
    assert "삼성카드" in text
    assert "처음 보는 사람을 위한 1분 읽는 법" in text
    assert "판정 사유" in text
    assert "reason-box" in text



