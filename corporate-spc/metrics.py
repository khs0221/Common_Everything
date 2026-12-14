"""Core SPC diagnostic engine for Corporate SPC Lite.

Implements:
  1. One-sided process capability (P_pl, sqrt(2)-normalized median-anchored downside P_pl_down,
     Bissell 95% lower confidence bound).
  2. Sector residual separation with self-exclusion and series-wide market fallback when peer count < 3.
  3. Phase I / Phase II I-MR control chart (out-of-sample evaluation of latest point),
     contiguous-period moving ranges, peakout risk with steady-compounder guardrail,
     dividend cut detection, and independent per-metric evaluation.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from typing import Any, Sequence

try:
    from .adapters import (
        FinancialPoint,
        is_contiguous_period,
        normalize_ticker,
        parse_period_key,
    )
except ImportError:  # pragma: no cover
    from adapters import (  # type: ignore[no-redef]
        FinancialPoint,
        is_contiguous_period,
        normalize_ticker,
        parse_period_key,
    )

DEFAULT_ROE_LSL = 5.0  # percentage points (%)
DEFAULT_COVERAGE_LSL = 1.0  # multiple (x)
MIN_SAMPLES = 5
D2_MR2 = 1.128
D4_MR2 = 3.267
ROE_SIGMA_FLOOR = 0.5  # %p
COVERAGE_SIGMA_FLOOR = 0.1  # x
Z_95_ONE_SIDED = 1.64485


def _finite_values(values: Sequence[float | None]) -> list[float]:
    out: list[float] = []
    for v in values:
        if v is None or isinstance(v, bool):
            continue
        fv = float(v)
        if math.isfinite(fv):
            out.append(fv)
    return out


def compute_capability(values: Sequence[float | None], lsl: float) -> dict[str, Any]:
    """Compute one-sided lower process capability metrics (P_pl, P_pl_down, P_pl_lcb).

    Args:
        values: Sequence of numeric observations (None/non-finite values are excluded).
        lsl: Lower specification limit (e.g. 5.0% for ROE, 1.0x for Coverage).

    Returns:
        JSON-serializable dict (never emits NaN or Inf).
    """
    vals = _finite_values(values)
    n = len(vals)
    if n < MIN_SAMPLES:
        return {
            "status": "INSUFFICIENT_DATA",
            "n": n,
            "lsl": float(lsl),
            "mean": None,
            "median": None,
            "std": None,
            "s_down": None,
            "ppl": None,
            "ppl_down": None,
            "ppl_lcb": None,
            "low_sample_warning": True,
            "zero_downside_variance": False,
        }

    mean = sum(vals) / n
    median = float(statistics.median(vals))
    var = sum((x - mean) ** 2 for x in vals) / (n - 1)
    std = math.sqrt(max(0.0, var))
    tol = max(1e-12, 1e-9 * abs(mean))

    if std <= tol:
        status = "CONSTANT_ABOVE_LSL" if mean > lsl else "CONSTANT_BELOW_LSL"
        return {
            "status": status,
            "n": n,
            "lsl": float(lsl),
            "mean": mean,
            "median": median,
            "std": 0.0,
            "s_down": 0.0,
            "ppl": None,
            "ppl_down": None,
            "ppl_lcb": None,
            "low_sample_warning": n < 7,
            "zero_downside_variance": True,
        }

    ppl = (mean - lsl) / (3.0 * std)

    # sqrt(2)-normalized median-anchored downside semideviation
    downside_sq = sum(min(0.0, x - median) ** 2 for x in vals)
    s_down = math.sqrt((2.0 / (n - 1)) * downside_sq)
    if s_down <= tol:
        ppl_down: float | None = None
        zero_downside_variance = True
    else:
        ppl_down = (mean - lsl) / (3.0 * s_down)
        zero_downside_variance = False

    # Bissell 95% conservative one-sided lower confidence bound
    se = math.sqrt(1.0 / (9.0 * n) + (ppl ** 2) / (2.0 * (n - 1)))
    ppl_lcb = ppl - Z_95_ONE_SIDED * se

    return {
        "status": "OK",
        "n": n,
        "lsl": float(lsl),
        "mean": mean,
        "median": median,
        "std": std,
        "s_down": s_down,
        "ppl": ppl,
        "ppl_down": ppl_down,
        "ppl_lcb": ppl_lcb,
        "low_sample_warning": n < 7,
        "zero_downside_variance": zero_downside_variance,
    }


def compute_sector_residuals(
    universe: Sequence[FinancialPoint],
    ticker: str,
    metric_name: str,
    lsl: float | None = None,
    sigma_floor: float | None = None,
) -> dict[str, Any]:
    """Separate ticker performance from sector/market median benchmark without self-contamination.

    If ANY active period (where `ticker` has a valid value) has fewer than 3 valid sector peers
    (excluding self), applies a consistent series-wide `market_fallback` across all periods of
    that metric to prevent mid-series regime-jump false alarms.
    """
    if metric_name not in {"roe", "coverage"}:
        raise ValueError(f"Unsupported metric_name: {metric_name!r}")

    norm_ticker = normalize_ticker(ticker)
    if lsl is None:
        lsl = DEFAULT_ROE_LSL if metric_name == "roe" else DEFAULT_COVERAGE_LSL
    if sigma_floor is None:
        sigma_floor = ROE_SIGMA_FLOOR if metric_name == "roe" else COVERAGE_SIGMA_FLOOR

    target_points = [pt for pt in universe if normalize_ticker(pt.ticker) == norm_ticker]
    target_points.sort(key=lambda pt: parse_period_key(pt.period))

    if not target_points:
        return {
            "metric": metric_name,
            "sector": "unknown",
            "benchmark_source": "market_fallback",
            "min_peer_count": 0,
            "fallback_reason": "종목 데이터 없음",
            "weakness_attribution": "NEUTRAL",
            "company_specific_weakness": False,
            "series": [],
        }

    target_sector = target_points[-1].sector

    # Index peer values by period strictly excluding self
    sector_peers_by_period: dict[str, list[float]] = defaultdict(list)
    market_peers_by_period: dict[str, list[float]] = defaultdict(list)

    for pt in universe:
        if normalize_ticker(pt.ticker) == norm_ticker:
            continue
        raw_val = getattr(pt, metric_name)
        if raw_val is None or isinstance(raw_val, bool):
            continue
        val = float(raw_val)
        if not math.isfinite(val):
            continue
        market_peers_by_period[pt.period].append(val)
        if pt.sector == target_sector:
            sector_peers_by_period[pt.period].append(val)

    active_peer_counts: list[int] = []
    for pt in target_points:
        raw_val = getattr(pt, metric_name)
        if raw_val is not None and not isinstance(raw_val, bool) and math.isfinite(float(raw_val)):
            active_peer_counts.append(len(sector_peers_by_period.get(pt.period, [])))

    min_peer_count = min(active_peer_counts) if active_peer_counts else 0

    if active_peer_counts and min_peer_count >= 3:
        benchmark_source = "sector"
        fallback_reason: str | None = None
    else:
        benchmark_source = "market_fallback"
        if not active_peer_counts:
            fallback_reason = "유효 관측치 없음 — 시장 중앙값 폴백"
        else:
            fallback_reason = (
                f"섹터({target_sector}) 피어 수 부족 (최소 {min_peer_count}개 < 3개, 자기 자신 제외) "
                "— 전 기간 시장 중앙값으로 통일"
            )

    series: list[dict[str, Any]] = []
    for pt in target_points:
        raw_val = getattr(pt, metric_name)
        val = (
            float(raw_val)
            if raw_val is not None and not isinstance(raw_val, bool) and math.isfinite(float(raw_val))
            else None
        )
        peer_pool = (
            sector_peers_by_period.get(pt.period, [])
            if benchmark_source == "sector"
            else market_peers_by_period.get(pt.period, [])
        )
        bench_med = float(statistics.median(peer_pool)) if peer_pool else None
        residual = (val - bench_med) if (val is not None and bench_med is not None) else None
        series.append(
            {
                "period": pt.period,
                "value": val,
                "benchmark_median": bench_med,
                "residual": residual,
                "peer_count": len(peer_pool),
            }
        )

    valid_rows = [row for row in series if row["value"] is not None and row["benchmark_median"] is not None]
    weakness_attribution = "NEUTRAL"
    company_specific_weakness = False

    if valid_rows:
        latest = valid_rows[-1]
        val_t = float(latest["value"])
        bench_t = float(latest["benchmark_median"])
        res_t = float(latest["residual"])

        val_delta: float | None = None
        bench_delta: float | None = None
        res_delta: float | None = None
        if len(valid_rows) >= 2:
            prev = valid_rows[-2]
            val_delta = val_t - float(prev["value"])
            bench_delta = bench_t - float(prev["benchmark_median"])
            res_delta = res_t - float(prev["residual"])

        is_weak = (val_t < lsl) or (val_delta is not None and val_delta < -sigma_floor)
        if is_weak:
            if res_t < 0.0 and (res_delta is None or res_delta <= 0.0 or (bench_delta is not None and bench_delta >= 0.0)):
                weakness_attribution = "COMPANY_SPECIFIC"
            elif bench_delta is not None and bench_delta < 0.0:
                weakness_attribution = "SECTOR_WIDE"
            elif res_t < 0.0:
                weakness_attribution = "COMPANY_SPECIFIC"
            else:
                weakness_attribution = "NEUTRAL"

        # Flag actionable company-specific weakness when clearly below benchmark & deteriorating/below LSL
        if weakness_attribution == "COMPANY_SPECIFIC" and (
            val_t < lsl or res_t <= -2.0 * sigma_floor
        ):
            company_specific_weakness = True

    return {
        "metric": metric_name,
        "sector": target_sector,
        "benchmark_source": benchmark_source,
        "min_peer_count": min_peer_count,
        "fallback_reason": fallback_reason,
        "weakness_attribution": weakness_attribution,
        "company_specific_weakness": company_specific_weakness,
        "series": series,
    }


def analyze_control_chart(
    points_series: Sequence[tuple[str, float | None]],
    lsl: float,
    sigma_floor: float,
) -> dict[str, Any]:
    """Run Phase I / Phase II I-MR control chart analysis on a single metric series.

    Phase I baseline uses x_1..x_{t-1} (n_base >= 4) so the latest point x_t cannot
    self-mask a sudden breakdown. Moving ranges are computed strictly over contiguous
    periods; non-contiguous gaps are flagged via `has_period_gap`.
    """
    ordered = sorted(points_series, key=lambda item: parse_period_key(item[0]))
    valid: list[tuple[str, float]] = [
        (p, float(v))
        for p, v in ordered
        if v is not None and not isinstance(v, bool) and math.isfinite(float(v))
    ]
    cap = compute_capability([v for _, v in valid], lsl)

    if len(valid) < MIN_SAMPLES:
        return {
            "status": "INSUFFICIENT_DATA",
            "n": len(valid),
            "lsl": float(lsl),
            "sigma_floor": float(sigma_floor),
            "capability": cap,
            "cl_base": None,
            "ucl_base": None,
            "lcl_base": None,
            "mean_mr_base": None,
            "sigma_mr_base": None,
            "mr_ucl": None,
            "last_mr": None,
            "latest_period": valid[-1][0] if valid else None,
            "latest_value": valid[-1][1] if valid else None,
            "lcl_breach": False,
            "ucl_breach": False,
            "mr_shock_breach": False,
            "consecutive_drop": 0,
            "has_period_gap": False,
            "series": [{"period": p, "value": v} for p, v in ordered],
        }

    base = valid[:-1]
    base_vals = [v for _, v in base]
    p_prev, x_prev = valid[-2]
    p_t, x_t = valid[-1]

    base_mrs: list[float] = []
    has_period_gap = False
    for idx in range(1, len(base)):
        if is_contiguous_period(base[idx - 1][0], base[idx][0]):
            base_mrs.append(abs(base[idx][1] - base[idx - 1][1]))
        else:
            has_period_gap = True

    last_step_contiguous = is_contiguous_period(p_prev, p_t)
    if not last_step_contiguous:
        has_period_gap = True

    cl_base = sum(base_vals) / len(base_vals)
    if base_mrs:
        mean_mr_base = sum(base_mrs) / len(base_mrs)
        raw_sigma_mr = mean_mr_base / D2_MR2
    else:
        base_var = sum((x - cl_base) ** 2 for x in base_vals) / (len(base_vals) - 1)
        raw_sigma_mr = math.sqrt(max(0.0, base_var))
        mean_mr_base = raw_sigma_mr * D2_MR2

    sigma_mr_base = max(raw_sigma_mr, sigma_floor)
    lcl_base = cl_base - 3.0 * sigma_mr_base
    ucl_base = cl_base + 3.0 * sigma_mr_base

    constant_below = cap["status"] == "CONSTANT_BELOW_LSL"
    lcl_breach = bool(x_t < lcl_base or constant_below)
    ucl_breach = bool(x_t > ucl_base)

    last_mr = abs(x_t - x_prev) if last_step_contiguous else None
    mr_ucl = D4_MR2 * max(mean_mr_base, sigma_floor * D2_MR2)
    mr_shock_breach = bool(
        last_step_contiguous and x_t < x_prev and last_mr is not None and last_mr > mr_ucl
    )

    consecutive_drop = 0
    idx = len(valid) - 1
    while idx > 0 and valid[idx][1] < valid[idx - 1][1]:
        consecutive_drop += 1
        idx -= 1

    return {
        "status": cap["status"],
        "n": len(valid),
        "lsl": float(lsl),
        "sigma_floor": float(sigma_floor),
        "capability": cap,
        "cl_base": cl_base,
        "ucl_base": ucl_base,
        "lcl_base": lcl_base,
        "mean_mr_base": mean_mr_base,
        "sigma_mr_base": sigma_mr_base,
        "mr_ucl": mr_ucl,
        "last_mr": last_mr,
        "latest_period": p_t,
        "latest_value": x_t,
        "lcl_breach": lcl_breach,
        "ucl_breach": ucl_breach,
        "mr_shock_breach": mr_shock_breach,
        "consecutive_drop": consecutive_drop,
        "has_period_gap": has_period_gap,
        "series": [{"period": p, "value": v} for p, v in ordered],
    }


def _evaluate_roe_peakout(
    roe_spc: dict[str, Any],
    roe_lsl: float = DEFAULT_ROE_LSL,
    sigma_floor: float = ROE_SIGMA_FLOOR,
) -> dict[str, Any]:
    """Evaluate cyclical peakout risk on ROE with a steady-compounder guardrail."""
    if roe_spc["status"] == "INSUFFICIENT_DATA":
        return {
            "peakout_risk": False,
            "peakout_type": None,
            "is_steady_compounder": False,
            "cv_base": None,
            "delta_ppl": None,
        }

    valid_vals = [
        float(item["value"])
        for item in roe_spc["series"]
        if item["value"] is not None and math.isfinite(float(item["value"]))
    ]
    n = len(valid_vals)
    if n < MIN_SAMPLES:
        return {
            "peakout_risk": False,
            "peakout_type": None,
            "is_steady_compounder": False,
            "cv_base": None,
            "delta_ppl": None,
        }

    base_vals = valid_vals[:-1]
    x_t = valid_vals[-1]
    mean_base = sum(base_vals) / len(base_vals)
    std_base = math.sqrt(
        max(0.0, sum((x - mean_base) ** 2 for x in base_vals) / (len(base_vals) - 1))
    )
    cap = roe_spc["capability"]
    std_all = float(cap["std"]) if cap["std"] is not None else 0.0
    ucl_base = float(roe_spc["ucl_base"])
    sigma_mr_base = float(roe_spc["sigma_mr_base"])

    cv_base: float | None = (std_base / abs(mean_base)) if abs(mean_base) > 1e-12 else None
    is_steady_compounder = bool(
        min(valid_vals) >= (roe_lsl + 2.0) and cv_base is not None and cv_base < 0.25
    )

    delta_ppl: float | None = None
    if n >= 6:
        prev_cap = compute_capability(valid_vals[:-1], roe_lsl)
        if cap["ppl"] is not None and prev_cap["ppl"] is not None:
            delta_ppl = float(cap["ppl"]) - float(prev_cap["ppl"])

    if is_steady_compounder:
        return {
            "peakout_risk": False,
            "peakout_type": None,
            "is_steady_compounder": True,
            "cv_base": cv_base,
            "delta_ppl": delta_ppl,
        }

    peakout_type: str | None = None

    # 1) PEAKOUT_OVEREXTENDED: cyclical surge above UCL with volatility expansion
    has_hist_trough = (min(base_vals) < roe_lsl) or ((max(base_vals) - min(base_vals)) >= 10.0)
    med_base = float(statistics.median(base_vals))
    vol_expanded = (std_all / max(std_base, sigma_floor)) > 1.35
    if (
        has_hist_trough
        and x_t > ucl_base
        and x_t > 1.5 * max(med_base, roe_lsl)
        and vol_expanded
    ):
        peakout_type = "PEAKOUT_OVEREXTENDED"

    # 2) PEAKOUT_ROLLOVER: requires n >= 6 (so n-1 >= 5 holds for delta_ppl)
    if peakout_type is None and n >= 6:
        cand_indices = [n - 2, n - 3]
        peak_idx = max(cand_indices, key=lambda i: valid_vals[i])
        peak_val = valid_vals[peak_idx]
        earlier = valid_vals[:peak_idx] if peak_idx >= 3 else valid_vals[:-2]
        med_earlier = float(statistics.median(earlier))
        peak_exceeded = (peak_val > ucl_base) or (peak_val > 1.5 * max(med_earlier, roe_lsl))
        dropped_from_peak = (
            (peak_val > 0.0 and ((peak_val - x_t) / peak_val) >= 0.20)
            or ((peak_val - x_t) >= 1.5 * sigma_mr_base)
        )
        cap_deteriorated = (delta_ppl is not None and delta_ppl < -0.3) or (
            cap["ppl"] is not None and float(cap["ppl"]) < 1.0
        )
        if peak_exceeded and dropped_from_peak and cap_deteriorated:
            peakout_type = "PEAKOUT_ROLLOVER"

    return {
        "peakout_risk": peakout_type is not None,
        "peakout_type": peakout_type,
        "is_steady_compounder": False,
        "cv_base": cv_base,
        "delta_ppl": delta_ppl,
    }


def _detect_zero_dps_after_payout(target_points: Sequence[FinancialPoint]) -> bool:
    """Return True if a ticker paid DPS > 0 in an earlier period and cut latest DPS to <= 0."""
    dps_vals = [
        float(pt.dps)
        for pt in target_points
        if pt.dps is not None and not isinstance(pt.dps, bool) and math.isfinite(float(pt.dps))
    ]
    if len(dps_vals) < 2:
        return False
    return any(d > 0.0 for d in dps_vals[:-1]) and dps_vals[-1] <= 0.0


def _build_commentary(
    name: str,
    signal: str,
    roe_spc: dict[str, Any],
    cov_spc: dict[str, Any],
    roe_res: dict[str, Any],
    cov_res: dict[str, Any],
    peakout: dict[str, Any],
    zero_dps_after_payout: bool,
    latest_equity_negative: bool,
    completeness: str,
) -> list[str]:
    """Generate 2~3 concise Korean quality-engineering commentary lines."""
    lines: list[str] = []

    roe_cap = roe_spc["capability"]
    cov_cap = cov_spc["capability"]
    roe_valid = roe_cap["status"] != "INSUFFICIENT_DATA"
    cov_valid = cov_cap["status"] != "INSUFFICIENT_DATA"

    def _fmt_ppl(cap: dict[str, Any]) -> str:
        if cap["status"] == "INSUFFICIENT_DATA":
            return f"표본 부족(n={cap['n']})"
        if cap["status"] in {"CONSTANT_ABOVE_LSL", "CONSTANT_BELOW_LSL"}:
            return f"무변동(평균 {cap['mean']:.2f})"
        ppl = cap["ppl"]
        down = cap["ppl_down"]
        lcb = cap["ppl_lcb"]
        down_s = f"{down:.2f}" if down is not None else "N/A(하방무변동)"
        lcb_s = f"{lcb:.2f}" if lcb is not None else "N/A"
        return f"P_pl {ppl:.2f} / 하방 {down_s} / 95% LCB {lcb_s}"

    # Line 1: Capability & completeness summary
    lines.append(
        f"[{completeness}] ROE 공정능력({_fmt_ppl(roe_cap)}), "
        f"배당커버리지({_fmt_ppl(cov_cap)})."
    )

    # Line 2: Control chart / peakout / dividend cut / equity impairment diagnostic
    if signal == "INSUFFICIENT_DATA":
        lines.append("ROE와 배당커버리지 모두 최소 표본(n=5) 미만으로 SPC 판정을 유보합니다.")
    elif signal == "LCL_BREACH":
        if latest_equity_negative:
            lines.append("최신 기수 자본잠식(자본≤0) 감지 — ROE 산출 불가 및 재무 건전성 위험.")
        breached = []
        if roe_spc["lcl_breach"]:
            breached.append(
                f"ROE({roe_spc['latest_value']:.1f}% < LCL {roe_spc['lcl_base']:.1f}%)"
                if roe_spc["lcl_base"] is not None and roe_spc["latest_value"] is not None
                else "ROE(하한 미달)"
            )
        if cov_spc["lcl_breach"]:
            breached.append(
                f"배당커버리지({cov_spc['latest_value']:.2f}x < LCL {cov_spc['lcl_base']:.2f}x)"
                if cov_spc["lcl_base"] is not None and cov_spc["latest_value"] is not None
                else "배당커버리지(하한 미달)"
            )
        if zero_dps_after_payout:
            breached.append("무배당 전환(DPS=0)")
        if breached:
            lines.append(
                f"관리하한(LCL) 이탈 감지: {', '.join(breached)} — 구조적 훼손 여부를 우선 점검해야 합니다."
            )
    elif signal == "PEAKOUT_RISK":
        ptype = "과열 상단 이탈(OVEREXTENDED)" if peakout["peakout_type"] == "PEAKOUT_OVEREXTENDED" else "고점 반락(ROLLOVER)"
        lines.append(
            f"ROE 사이클 피크아웃 경보({ptype}): 과거 변동폭 대비 과열·변동성 확대 구간으로 이익 정상화 리스크에 유의해야 합니다."
        )
    elif signal == "WATCH":
        reasons = []
        if zero_dps_after_payout:
            reasons.append("배당 지급 이력 후 무배당 전환")
        if roe_spc["consecutive_drop"] >= 3:
            reasons.append(f"ROE {roe_spc['consecutive_drop']}기 연속 하락")
        if cov_spc["consecutive_drop"] >= 3:
            reasons.append(f"커버리지 {cov_spc['consecutive_drop']}기 연속 하락")
        if roe_spc["mr_shock_breach"] or cov_spc["mr_shock_breach"]:
            reasons.append("단기 급락(MR 상한 초과)")
        if roe_cap["ppl"] is not None and roe_cap["ppl"] < 1.0:
            reasons.append("ROE 공정능력 1.0 미만")
        if cov_cap["ppl"] is not None and cov_cap["ppl"] < 1.0:
            reasons.append("커버리지 공정능력 1.0 미만")
        if (roe_valid and roe_res["company_specific_weakness"]) or (
            cov_valid and cov_res["company_specific_weakness"]
        ):
            reasons.append("업종 대비 기업 고유 약세")
        lines.append(f"주의 관찰(WATCH) 사유: {', '.join(reasons) or '경계 지표 감지'}.")
    else:
        if peakout["is_steady_compounder"]:
            lines.append(
                f"{name}은(는) 전 기간 ROE 하한 상회 및 낮은 변동계수(CV={peakout['cv_base']:.2f})로 안정 복리형(Steady Compounder) 패턴을 유지 중입니다."
            )
        else:
            lines.append(
                "Phase I/II I-MR 관리도 기준 이탈 없이 안정 범위(STABLE) 내에서 실적이 관리되고 있습니다."
            )

    # Line 3: Sector residual attribution / fallback notice
    attr_map = {
        "SECTOR_WIDE": "업종 전반 동반 약세",
        "COMPANY_SPECIFIC": "업종 대비 기업 고유 약세",
        "NEUTRAL": "업종 대비 특이 이탈 없음",
    }
    primary_res = roe_res if roe_cap["status"] != "INSUFFICIENT_DATA" else cov_res
    bench_label = "섹터 중앙값" if primary_res["benchmark_source"] == "sector" else "전체 시장 중앙값(폴백)"
    fallback_note = f" ({primary_res['fallback_reason']})" if primary_res["fallback_reason"] else ""
    lines.append(
        f"비교 기준: {bench_label}{fallback_note} · 최근 귀속 판정: {attr_map[primary_res['weakness_attribution']]}."
    )

    return lines


def diagnose_ticker(
    universe: Sequence[FinancialPoint],
    ticker: str,
    roe_lsl: float = DEFAULT_ROE_LSL,
    coverage_lsl: float = DEFAULT_COVERAGE_LSL,
) -> dict[str, Any]:
    """Run full Corporate SPC Lite diagnostics for a single ticker against its universe."""
    norm_ticker = normalize_ticker(ticker)
    target_points = [pt for pt in universe if normalize_ticker(pt.ticker) == norm_ticker]
    target_points.sort(key=lambda pt: parse_period_key(pt.period))

    if not target_points:
        raise KeyError(f"Ticker {norm_ticker!r} not found in universe.")

    name = target_points[-1].name
    sector = target_points[-1].sector
    periods = [pt.period for pt in target_points]
    equity_negative_periods = [pt.period for pt in target_points if pt.equity_negative]

    roe_series = [(pt.period, pt.roe) for pt in target_points]
    cov_series = [(pt.period, pt.coverage) for pt in target_points]

    # Evaluate ROE and Coverage independently
    roe_spc = analyze_control_chart(roe_series, lsl=roe_lsl, sigma_floor=ROE_SIGMA_FLOOR)
    cov_spc = analyze_control_chart(cov_series, lsl=coverage_lsl, sigma_floor=COVERAGE_SIGMA_FLOOR)

    roe_res = compute_sector_residuals(
        universe, norm_ticker, "roe", lsl=roe_lsl, sigma_floor=ROE_SIGMA_FLOOR
    )
    cov_res = compute_sector_residuals(
        universe, norm_ticker, "coverage", lsl=coverage_lsl, sigma_floor=COVERAGE_SIGMA_FLOOR
    )

    peakout = _evaluate_roe_peakout(roe_spc, roe_lsl=roe_lsl, sigma_floor=ROE_SIGMA_FLOOR)
    zero_dps_after_payout = _detect_zero_dps_after_payout(target_points)

    roe_cap = roe_spc["capability"]
    cov_cap = cov_spc["capability"]

    roe_valid = roe_cap["status"] != "INSUFFICIENT_DATA"
    cov_valid = cov_cap["status"] != "INSUFFICIENT_DATA"
    valid_count = int(roe_valid) + int(cov_valid)
    if valid_count == 2:
        completeness = "2/2 지표"
    elif valid_count == 1:
        completeness = "1/2 지표 (부분 진단)"
    else:
        completeness = "0/2 지표 (데이터 부족)"

    latest_equity_negative = periods[-1] in equity_negative_periods

    lcl_reasons: list[str] = []
    peakout_reasons: list[str] = []
    watch_reasons: list[str] = []

    if latest_equity_negative:
        lcl_reasons.append("최신 기수 자본잠식(자본≤0)")
    if roe_spc["lcl_breach"]:
        lcl_reasons.append(
            f"ROE 관리하한(LCL) 이탈 (최근 {roe_spc['latest_value']:.1f}% < LCL {roe_spc['lcl_base']:.1f}%)"
        )
    if cov_spc["lcl_breach"]:
        lcl_reasons.append(
            f"배당커버리지 관리하한(LCL) 이탈 (최근 {cov_spc['latest_value']:.2f}x < LCL {cov_spc['lcl_base']:.2f}x)"
        )
    if roe_cap["status"] == "CONSTANT_BELOW_LSL":
        lcl_reasons.append(f"ROE 고정값이 하한 기준({roe_lsl:.1f}%) 이하")
    if cov_cap["status"] == "CONSTANT_BELOW_LSL":
        lcl_reasons.append(f"배당커버리지 고정값이 하한 기준({coverage_lsl:.1f}x) 이하")
    if zero_dps_after_payout and roe_cap["ppl"] is not None and float(roe_cap["ppl"]) < 1.0:
        lcl_reasons.append(f"무배당 전환(DPS=0) + ROE P_pl 1.0 미만 ({float(roe_cap['ppl']):.2f})")

    if peakout["peakout_risk"]:
        ptype = peakout.get("peakout_type") or "PEAKOUT"
        if ptype == "PEAKOUT_OVEREXTENDED":
            peakout_reasons.append("ROE 평소 상한(UCL) 돌파 과열 + 변동성 확대 (고점 피크아웃 경보)")
        elif ptype == "PEAKOUT_ROLLOVER":
            peakout_reasons.append("최근 ROE 정점 이후 급락 + 안전여유도(P_pl) 하락 (실적 꺾임 경보)")
        else:
            peakout_reasons.append(f"ROE 피크아웃 위험 감지 ({ptype})")

    if roe_spc["consecutive_drop"] >= 3:
        watch_reasons.append(f"ROE {roe_spc['consecutive_drop']}기 연속 하락")
    if cov_spc["consecutive_drop"] >= 3:
        watch_reasons.append(f"배당커버리지 {cov_spc['consecutive_drop']}기 연속 하락")
    if roe_spc["mr_shock_breach"]:
        watch_reasons.append("ROE 직전 기수 대비 급락 충격(MR 상한 초과)")
    if cov_spc["mr_shock_breach"]:
        watch_reasons.append("배당커버리지 직전 기수 대비 급락 충격(MR 상한 초과)")
    if zero_dps_after_payout:
        watch_reasons.append("기존 배당 지급 후 무배당 전환(DPS=0)")
    if roe_cap["ppl"] is not None and float(roe_cap["ppl"]) < 1.0:
        watch_reasons.append(f"ROE 안전여유도(P_pl) 1.0 미만 ({float(roe_cap['ppl']):.2f})")
    if cov_cap["ppl"] is not None and float(cov_cap["ppl"]) < 1.0:
        watch_reasons.append(f"배당커버리지 안전여유도(P_pl) 1.0 미만 ({float(cov_cap['ppl']):.2f})")
    if roe_valid and roe_res["company_specific_weakness"]:
        lr = roe_res.get("latest_residual")
        lr_txt = f" (잔차 {lr:+.1f}%p)" if lr is not None else ""
        watch_reasons.append(f"ROE 동종 기준 대비 개별 약세{lr_txt}")
    if cov_valid and cov_res["company_specific_weakness"]:
        lr = cov_res.get("latest_residual")
        lr_txt = f" (잔차 {lr:+.2f}x)" if lr is not None else ""
        watch_reasons.append(f"배당커버리지 동종 기준 대비 개별 약세{lr_txt}")

    # Signal Priority
    if latest_equity_negative:
        signal = "LCL_BREACH"
        signal_reasons = lcl_reasons + peakout_reasons + watch_reasons
    elif not roe_valid and not cov_valid:
        signal = "INSUFFICIENT_DATA"
        signal_reasons = ["ROE 및 배당커버리지 모두 유효 표본 5기 미만"]
    elif lcl_reasons:
        signal = "LCL_BREACH"
        signal_reasons = lcl_reasons + peakout_reasons + watch_reasons
    elif peakout_reasons:
        signal = "PEAKOUT_RISK"
        signal_reasons = peakout_reasons + watch_reasons
    elif watch_reasons:
        signal = "WATCH"
        signal_reasons = watch_reasons
    else:
        signal = "STABLE"
        signal_reasons = []

    commentary = _build_commentary(
        name=name,
        signal=signal,
        roe_spc=roe_spc,
        cov_spc=cov_spc,
        roe_res=roe_res,
        cov_res=cov_res,
        peakout=peakout,
        zero_dps_after_payout=zero_dps_after_payout,
        latest_equity_negative=latest_equity_negative,
        completeness=completeness,
    )

    return {
        "ticker": norm_ticker,
        "name": name,
        "sector": sector,
        "periods": periods,
        "latest_period": periods[-1],
        "signal": signal,
        "signal_reasons": signal_reasons,
        "completeness": completeness,
        "valid_metric_count": valid_count,
        "zero_dps_after_payout": zero_dps_after_payout,
        "latest_equity_negative": latest_equity_negative,
        "equity_negative_periods": equity_negative_periods,
        "peakout": peakout,
        "roe": {
            "spc": roe_spc,
            "residual": roe_res,
        },
        "coverage": {
            "spc": cov_spc,
            "residual": cov_res,
        },
        "commentary": commentary,
    }
