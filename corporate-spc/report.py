"""Static HTML & Inline SVG report generator for Corporate SPC Lite.

Pure Python standard library implementation with zero external CDN, JS, or URL dependencies.
All dynamic text and attributes are escaped via `html.escape(..., quote=True)`.
"""

from __future__ import annotations

import html
import math
from typing import Any, Sequence

_CLAMP_BOUNDS: dict[str, tuple[float, float]] = {
    "roe": (-50.0, 60.0),
    "coverage": (-5.0, 20.0),
}

_SIGNAL_META: dict[str, tuple[str, str, str]] = {
    "STABLE": ("안정 (STABLE)", "#15803d", "#dcfce7"),
    "WATCH": ("주의 (WATCH)", "#b45309", "#fef3c7"),
    "PEAKOUT_RISK": ("피크아웃 경보 (PEAKOUT)", "#c2410c", "#ffedd5"),
    "LCL_BREACH": ("하한 이탈 (LCL BREACH)", "#b91c1c", "#fee2e2"),
    "INSUFFICIENT_DATA": ("데이터 부족", "#475569", "#f1f5f9"),
}


def _esc(val: Any) -> str:
    return html.escape(str(val), quote=True)


def _fmt_num(val: float | None, digits: int = 2, suffix: str = "") -> str:
    if val is None or not math.isfinite(val):
        return "—"
    return f"{val:.{digits}f}{suffix}"


def _split_segments(
    points: Sequence[tuple[float, float | None]],
) -> list[list[tuple[float, float]]]:
    """Split (x, y) series into contiguous non-None segments so gaps never plot as 0."""
    segments: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    for x, y in points:
        if y is None or not math.isfinite(y):
            if current:
                segments.append(current)
                current = []
        else:
            current.append((x, y))
    if current:
        segments.append(current)
    return segments


def _clamp_val(val: float, bounds: tuple[float, float]) -> tuple[float, str]:
    lo, hi = bounds
    if val > hi:
        return hi, "high"
    if val < lo:
        return lo, "low"
    return val, "ok"


def _compute_y_range(
    values: Sequence[float | None],
    bounds: tuple[float, float],
) -> tuple[float, float]:
    clamped = [
        _clamp_val(v, bounds)[0]
        for v in values
        if v is not None and math.isfinite(v)
    ]
    if not clamped:
        return (0.0, 10.0)
    y_min = min(clamped)
    y_max = max(clamped)
    if math.isclose(y_min, y_max, rel_tol=1e-9, abs_tol=1e-9):
        pad = max(abs(y_max) * 0.1, 1.0)
        return (y_min - pad, y_max + pad)
    span = y_max - y_min
    return (y_min - span * 0.14, y_max + span * 0.16)


def _x_positions(n: int, left: float, width: float) -> list[float]:
    if n <= 1:
        return [left + width / 2.0]
    step = width / (n - 1)
    return [left + i * step for i in range(n)]


def _y_to_px(y: float, y_min: float, y_max: float, top: float, height: float) -> float:
    ratio = (y - y_min) / (y_max - y_min)
    return top + height * (1.0 - ratio)


def _render_x_ticks(
    periods: Sequence[str],
    xs: Sequence[float],
    y_px: float,
) -> list[str]:
    n = len(periods)
    if n == 0:
        return []
    max_labels = 6
    if n <= max_labels:
        indices = list(range(n))
    else:
        step = max(1, (n - 1) // (max_labels - 1))
        indices = list(range(0, n, step))
        if indices[-1] != n - 1:
            indices[-1] = n - 1
    out: list[str] = []
    for idx in indices:
        out.append(
            f'<text x="{xs[idx]:.1f}" y="{y_px:.1f}" text-anchor="middle" '
            f'font-size="9.5" fill="#64748b">{_esc(periods[idx])}</text>'
        )
    return out


def _render_sector_svg(
    svg_id: str,
    title: str,
    unit: str,
    res_data: dict[str, Any],
    bounds: tuple[float, float],
) -> str:
    """SVG Chart 1: Ticker vs Sector/Market Median + Residual bars."""
    series = res_data.get("series") or []
    w, h = 420.0, 178.0
    ml, mr, mt, mb = 44.0, 14.0, 24.0, 26.0
    pw, ph = w - ml - mr, h - mt - mb

    if not series:
        return (
            f'<svg id="{_esc(svg_id)}" viewBox="0 0 {int(w)} {int(h)}" role="img" '
            f'aria-label="{_esc(title)}" class="spc-svg">'
            f'<rect x="0" y="0" width="{int(w)}" height="{int(h)}" rx="6" fill="#f8fafc"/>'
            f'<text x="{w/2:.1f}" y="{h/2:.1f}" text-anchor="middle" font-size="11" fill="#64748b">'
            f'데이터 없음</text></svg>'
        )

    periods = [row["period"] for row in series]
    vals = [row["value"] for row in series]
    benches = [row["benchmark_median"] for row in series]
    residuals = [row["residual"] for row in series]

    y_min, y_max = _compute_y_range(vals + benches, bounds)
    xs = _x_positions(len(series), ml, pw)

    parts: list[str] = [
        f'<svg id="{_esc(svg_id)}" viewBox="0 0 {int(w)} {int(h)}" role="img" '
        f'aria-label="{_esc(title)}" class="spc-svg">',
        f'<rect x="0" y="0" width="{int(w)}" height="{int(h)}" rx="6" fill="#f8fafc" stroke="#e2e8f0"/>',
        f'<text x="{ml:.1f}" y="15" font-size="10.5" font-weight="600" fill="#1e293b">{_esc(title)}</text>',
    ]

    # Grid lines & Y labels
    for frac in (0.0, 0.5, 1.0):
        yv = y_min + frac * (y_max - y_min)
        yp = _y_to_px(yv, y_min, y_max, mt, ph)
        parts.append(
            f'<line x1="{ml:.1f}" y1="{yp:.1f}" x2="{w - mr:.1f}" y2="{yp:.1f}" '
            f'stroke="#e2e8f0" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{ml - 5:.1f}" y="{yp + 3.5:.1f}" text-anchor="end" '
            f'font-size="9.5" fill="#64748b">{yv:.1f}</text>'
        )

    # Benchmark dashed polyline (split across None gaps)
    bench_pts: list[tuple[float, float | None]] = []
    for x, bv in zip(xs, benches):
        if bv is None or not math.isfinite(bv):
            bench_pts.append((x, None))
        else:
            cbv, _ = _clamp_val(bv, bounds)
            bench_pts.append((x, _y_to_px(cbv, y_min, y_max, mt, ph)))
    for seg in _split_segments(bench_pts):
        if len(seg) >= 2:
            pts_str = " ".join(f"{x:.1f},{y:.1f}" for x, y in seg)
            parts.append(
                f'<polyline fill="none" stroke="#94a3b8" stroke-width="1.6" '
                f'stroke-dasharray="4,3" points="{pts_str}"/>'
            )

    # Ticker solid polyline (split across None gaps)
    val_pts: list[tuple[float, float | None]] = []
    for x, vv in zip(xs, vals):
        if vv is None or not math.isfinite(vv):
            val_pts.append((x, None))
        else:
            cvv, _ = _clamp_val(vv, bounds)
            val_pts.append((x, _y_to_px(cvv, y_min, y_max, mt, ph)))
    for seg in _split_segments(val_pts):
        if len(seg) >= 2:
            pts_str = " ".join(f"{x:.1f},{y:.1f}" for x, y in seg)
            parts.append(
                f'<polyline fill="none" stroke="#2563eb" stroke-width="2.1" points="{pts_str}"/>'
            )

    # Points & outlier markers with exact values in <title>
    for x, p, vv, bv, rv in zip(xs, periods, vals, benches, residuals):
        if vv is None or not math.isfinite(vv):
            continue
        cvv, cflag = _clamp_val(vv, bounds)
        yp = _y_to_px(cvv, y_min, y_max, mt, ph)
        tip = f"{p}: 종목 {vv:.2f}{unit}"
        if bv is not None and math.isfinite(bv):
            tip += f" | 기준 {bv:.2f}{unit}"
        if rv is not None and math.isfinite(rv):
            tip += f" | 잔차 {rv:+.2f}{unit}"
        if cflag == "high":
            parts.append(
                f'<text x="{x:.1f}" y="{yp + 4:.1f}" text-anchor="middle" font-size="11" '
                f'fill="#dc2626"><title>{_esc(tip)} (상단 클램프)</title>▲</text>'
            )
        elif cflag == "low":
            parts.append(
                f'<text x="{x:.1f}" y="{yp + 4:.1f}" text-anchor="middle" font-size="11" '
                f'fill="#dc2626"><title>{_esc(tip)} (하단 클램프)</title>▼</text>'
            )
        else:
            parts.append(
                f'<circle cx="{x:.1f}" cy="{yp:.1f}" r="3" fill="#2563eb">'
                f'<title>{_esc(tip)}</title></circle>'
            )

    # Legend
    bench_lbl = "섹터 중앙값" if res_data.get("benchmark_source") == "sector" else "시장 중앙값(폴백)"
    parts.append(
        f'<text x="{w - mr:.1f}" y="15" text-anchor="end" font-size="9" fill="#475569">'
        f'— 종목 · -- {_esc(bench_lbl)}</text>'
    )
    parts.extend(_render_x_ticks(periods, xs, h - 8.0))
    parts.append("</svg>")
    return "".join(parts)


def _render_spc_svg(
    svg_id: str,
    title: str,
    unit: str,
    spc_data: dict[str, Any],
    peakout: dict[str, Any] | None,
    bounds: tuple[float, float],
) -> str:
    """SVG Chart 2: Phase I/II I-MR Control Chart with CL / UCL / LCL / LSL lines."""
    series = spc_data.get("series") or []
    w, h = 420.0, 178.0
    ml, mr, mt, mb = 44.0, 14.0, 24.0, 26.0
    pw, ph = w - ml - mr, h - mt - mb

    if not series:
        return (
            f'<svg id="{_esc(svg_id)}" viewBox="0 0 {int(w)} {int(h)}" role="img" '
            f'aria-label="{_esc(title)}" class="spc-svg">'
            f'<rect x="0" y="0" width="{int(w)}" height="{int(h)}" rx="6" fill="#f8fafc"/>'
            f'<text x="{w/2:.1f}" y="{h/2:.1f}" text-anchor="middle" font-size="11" fill="#64748b">'
            f'데이터 없음</text></svg>'
        )

    periods = [row["period"] for row in series]
    vals = [row["value"] for row in series]
    cl = spc_data.get("cl_base")
    ucl = spc_data.get("ucl_base")
    lcl = spc_data.get("lcl_base")
    lsl = spc_data.get("lsl")

    ref_vals: list[float | None] = list(vals)
    for rv in (cl, ucl, lcl, lsl):
        if rv is not None and math.isfinite(rv):
            ref_vals.append(rv)

    y_min, y_max = _compute_y_range(ref_vals, bounds)
    xs = _x_positions(len(series), ml, pw)

    parts: list[str] = [
        f'<svg id="{_esc(svg_id)}" viewBox="0 0 {int(w)} {int(h)}" role="img" '
        f'aria-label="{_esc(title)}" class="spc-svg">',
        f'<rect x="0" y="0" width="{int(w)}" height="{int(h)}" rx="6" fill="#f8fafc" stroke="#e2e8f0"/>',
        f'<text x="{ml:.1f}" y="15" font-size="10.5" font-weight="600" fill="#1e293b">{_esc(title)}</text>',
    ]

    # Grid lines
    for frac in (0.0, 0.5, 1.0):
        yv = y_min + frac * (y_max - y_min)
        yp = _y_to_px(yv, y_min, y_max, mt, ph)
        parts.append(
            f'<line x1="{ml:.1f}" y1="{yp:.1f}" x2="{w - mr:.1f}" y2="{yp:.1f}" '
            f'stroke="#e2e8f0" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{ml - 5:.1f}" y="{yp + 3.5:.1f}" text-anchor="end" '
            f'font-size="9.5" fill="#64748b">{yv:.1f}</text>'
        )

    # Control limit lines
    def _draw_hline(val: float | None, color: str, dash: str, label: str) -> None:
        if val is None or not math.isfinite(val):
            return
        cval, _ = _clamp_val(val, bounds)
        yp = _y_to_px(cval, y_min, y_max, mt, ph)
        parts.append(
            f'<line x1="{ml:.1f}" y1="{yp:.1f}" x2="{w - mr:.1f}" y2="{yp:.1f}" '
            f'stroke="{color}" stroke-width="1.2" stroke-dasharray="{dash}"/>'
        )
        parts.append(
            f'<text x="{w - mr - 2:.1f}" y="{yp - 2.5:.1f}" text-anchor="end" '
            f'font-size="8.5" fill="{color}">{_esc(label)} {val:.1f}</text>'
        )

    _draw_hline(ucl, "#f97316", "4,3", "UCL")
    _draw_hline(cl, "#0f766e", "2,2", "CL")
    _draw_hline(lcl, "#dc2626", "4,3", "LCL")
    _draw_hline(lsl, "#7c3aed", "1.5,2.5", "LSL")

    # Series polyline (split across None gaps)
    val_pts: list[tuple[float, float | None]] = []
    for x, vv in zip(xs, vals):
        if vv is None or not math.isfinite(vv):
            val_pts.append((x, None))
        else:
            cvv, _ = _clamp_val(vv, bounds)
            val_pts.append((x, _y_to_px(cvv, y_min, y_max, mt, ph)))
    for seg in _split_segments(val_pts):
        if len(seg) >= 2:
            pts_str = " ".join(f"{x:.1f},{y:.1f}" for x, y in seg)
            parts.append(
                f'<polyline fill="none" stroke="#0f172a" stroke-width="2.0" points="{pts_str}"/>'
            )

    latest_period = spc_data.get("latest_period")
    is_lcl_breach = bool(spc_data.get("lcl_breach"))
    is_peakout = bool(peakout and peakout.get("peakout_risk"))

    for x, p, vv in zip(xs, periods, vals):
        if vv is None or not math.isfinite(vv):
            continue
        cvv, cflag = _clamp_val(vv, bounds)
        yp = _y_to_px(cvv, y_min, y_max, mt, ph)
        is_latest = p == latest_period
        color = "#0f172a"
        radius = 3.0
        if is_latest and is_lcl_breach:
            color = "#dc2626"
            radius = 4.6
        elif is_latest and is_peakout:
            color = "#ea580c"
            radius = 4.6
        elif is_latest:
            color = "#2563eb"
            radius = 4.0

        tip = f"{p}: {vv:.2f}{unit}"
        if cflag == "high":
            parts.append(
                f'<text x="{x:.1f}" y="{yp + 4:.1f}" text-anchor="middle" font-size="11" '
                f'fill="{color}"><title>{_esc(tip)} (상단 클램프)</title>▲</text>'
            )
        elif cflag == "low":
            parts.append(
                f'<text x="{x:.1f}" y="{yp + 4:.1f}" text-anchor="middle" font-size="11" '
                f'fill="{color}"><title>{_esc(tip)} (하단 클램프)</title>▼</text>'
            )
        else:
            parts.append(
                f'<circle cx="{x:.1f}" cy="{yp:.1f}" r="{radius:.1f}" fill="{color}">'
                f'<title>{_esc(tip)}</title></circle>'
            )

    if spc_data.get("status") == "INSUFFICIENT_DATA":
        parts.append(
            f'<text x="{w - mr:.1f}" y="15" text-anchor="end" font-size="9" fill="#b45309">'
            f'표본 부족 (n={int(spc_data.get("n", 0))} &lt; 5)</text>'
        )

    parts.extend(_render_x_ticks(periods, xs, h - 8.0))
    parts.append("</svg>")
    return "".join(parts)


def render_html_report(
    results: Sequence[dict[str, Any]],
    metadata: dict[str, Any] | None = None,
    title: str = "Corporate SPC Lite 진단 리포트",
) -> str:
    """Render a self-contained static HTML report with inline SVG charts."""
    meta = metadata or {}
    source = str(meta.get("source", "unknown"))
    as_of = str(meta.get("as_of_period", ""))
    eff_snap = str(meta.get("effective_snapshot_year", as_of))
    is_stale = bool(meta.get("is_stale", False))

    stale_badge = (
        '<span class="meta-pill warn">STALE SNAPSHOT</span>' if is_stale else ""
    )

    # Summary table rows
    summary_rows: list[str] = []
    for res in results:
        sig = res["signal"]
        sig_label, sig_fg, sig_bg = _SIGNAL_META.get(sig, (sig, "#334155", "#f1f5f9"))
        roe_cap = res["roe"]["spc"]["capability"]
        cov_cap = res["coverage"]["spc"]["capability"]
        roe_spc = res["roe"]["spc"]
        cov_spc = res["coverage"]["spc"]
        primary_res = (
            res["roe"]["residual"]
            if roe_cap.get("status") != "INSUFFICIENT_DATA"
            else res["coverage"]["residual"]
        )
        bench_src = primary_res["benchmark_source"]
        bench_txt = "섹터" if bench_src == "sector" else "시장(폴백)"
        reasons = res.get("signal_reasons") or []
        reason_cell = " · ".join(reasons) if reasons else "특이 경보 없음"

        summary_rows.append(
            "<tr>"
            f"<td><code>{_esc(res['ticker'])}</code></td>"
            f"<td><strong>{_esc(res['name'])}</strong></td>"
            f"<td>{_esc(res['sector'])}</td>"
            f"<td><span class=\"badge\" style=\"color:{sig_fg};background:{sig_bg};\">{_esc(sig_label)}</span></td>"
            f"<td class=\"reason-cell\">{_esc(reason_cell)}</td>"
            f"<td>{_esc(res['completeness'])}</td>"
            f"<td>{_esc(_fmt_num(roe_spc.get('latest_value'), 1, '%'))}</td>"
            f"<td>{_esc(_fmt_num(roe_cap.get('ppl'), 2))}</td>"
            f"<td>{_esc(_fmt_num(roe_cap.get('ppl_down'), 2))}</td>"
            f"<td>{_esc(_fmt_num(cov_spc.get('latest_value'), 2, 'x'))}</td>"
            f"<td>{_esc(_fmt_num(cov_cap.get('ppl'), 2))}</td>"
            f"<td>{_esc(bench_txt)}</td>"
            "</tr>"
        )

    # Per-ticker detail cards
    cards_html: list[str] = []
    for card_idx, res in enumerate(results):
        sig = res["signal"]
        sig_label, sig_fg, sig_bg = _SIGNAL_META.get(sig, (sig, "#334155", "#f1f5f9"))
        roe_spc = res["roe"]["spc"]
        roe_cap = roe_spc["capability"]
        roe_res = res["roe"]["residual"]
        cov_spc = res["coverage"]["spc"]
        cov_cap = cov_spc["capability"]
        cov_res = res["coverage"]["residual"]
        peakout = res["peakout"]

        roe_sector_svg = _render_sector_svg(
            svg_id=f"c{card_idx}_roe_sector",
            title="ROE (%) · 종목 vs 기준 중앙값",
            unit="%",
            res_data=roe_res,
            bounds=_CLAMP_BOUNDS["roe"],
        )
        roe_spc_svg = _render_spc_svg(
            svg_id=f"c{card_idx}_roe_spc",
            title="ROE (%) · Phase I/II I-MR 관리도",
            unit="%",
            spc_data=roe_spc,
            peakout=peakout,
            bounds=_CLAMP_BOUNDS["roe"],
        )
        cov_sector_svg = _render_sector_svg(
            svg_id=f"c{card_idx}_cov_sector",
            title="배당커버리지 (x) · 종목 vs 기준 중앙값",
            unit="x",
            res_data=cov_res,
            bounds=_CLAMP_BOUNDS["coverage"],
        )
        cov_spc_svg = _render_spc_svg(
            svg_id=f"c{card_idx}_cov_spc",
            title="배당커버리지 (x) · Phase I/II I-MR 관리도",
            unit="x",
            spc_data=cov_spc,
            peakout=None,
            bounds=_CLAMP_BOUNDS["coverage"],
        )

        commentary_items = "".join(
            f"<li>{_esc(line)}</li>" for line in res.get("commentary", [])
        )

        flags: list[str] = []
        if peakout.get("is_steady_compounder"):
            flags.append('<span class="flag ok">Steady Compounder</span>')
        if peakout.get("peakout_risk"):
            flags.append(f'<span class="flag warn">{_esc(peakout.get("peakout_type"))}</span>')
        if res.get("zero_dps_after_payout"):
            flags.append('<span class="flag danger">무배당 전환(DPS=0)</span>')
        if res.get("equity_negative_periods"):
            flags.append(
                f'<span class="flag danger">자본잠식 ROE 제외 ({len(res["equity_negative_periods"])}기)</span>'
            )
        if roe_spc.get("has_period_gap") or cov_spc.get("has_period_gap"):
            flags.append('<span class="flag muted">기간 결측 구간 존재</span>')

        flags_html = f'<div class="flag-row">{"".join(flags)}</div>' if flags else ""

        card_reasons = res.get("signal_reasons") or []
        if sig != "STABLE" and card_reasons:
            reason_items = "".join(f"<li>{_esc(r)}</li>" for r in card_reasons)
            reason_box_html = (
                f'<div class="reason-box" style="border-left-color:{sig_fg};background:{sig_bg};">'
                f'<div class="reason-title" style="color:{sig_fg};">{_esc(sig_label)} 판정 사유</div>'
                f'<ul>{reason_items}</ul>'
                f'</div>'
            )
        else:
            reason_box_html = ""

        cards_html.append(
            f"""
            <article class="card">
              <header class="card-head">
                <div>
                  <h2>{_esc(res['name'])} <span class="ticker">({_esc(res['ticker'])})</span></h2>
                  <p class="sub">섹터: {_esc(res['sector'])} · 최근 기수: {_esc(res['latest_period'])} · {_esc(res['completeness'])}</p>
                </div>
                <span class="badge lg" style="color:{sig_fg};background:{sig_bg};">{_esc(sig_label)}</span>
              </header>
              {reason_box_html}
              {flags_html}
              <div class="kpi-grid">
                <div class="kpi">
                  <span class="kpi-label">ROE 안전여유도 (P_pl / 하방 / 보수적 LCB)</span>
                  <strong class="kpi-val">{_esc(_fmt_num(roe_cap.get('ppl'), 2))} / {_esc(_fmt_num(roe_cap.get('ppl_down'), 2))} / {_esc(_fmt_num(roe_cap.get('ppl_lcb'), 2))}</strong>
                  <span class="kpi-hint">기준선 ROE 5% · 1.0 이상 양호, 0.5 미만 불안</span>
                </div>
                <div class="kpi">
                  <span class="kpi-label">ROE 최근값 / 정상 하한(LCL) / 상한(UCL)</span>
                  <strong class="kpi-val">{_esc(_fmt_num(roe_spc.get('latest_value'), 1, '%'))} / {_esc(_fmt_num(roe_spc.get('lcl_base'), 1, '%'))} / {_esc(_fmt_num(roe_spc.get('ucl_base'), 1, '%'))}</strong>
                  <span class="kpi-hint">LCL 미만은 급락 이탈 · UCL 초과는 단기 과열 점검</span>
                </div>
                <div class="kpi">
                  <span class="kpi-label">배당 방어력 커버리지 (P_pl / 하방 / LCB)</span>
                  <strong class="kpi-val">{_esc(_fmt_num(cov_cap.get('ppl'), 2))} / {_esc(_fmt_num(cov_cap.get('ppl_down'), 2))} / {_esc(_fmt_num(cov_cap.get('ppl_lcb'), 2))}</strong>
                  <span class="kpi-hint">기준선 1.0배(이익≥배당) · 1.0 이상 안전</span>
                </div>
                <div class="kpi">
                  <span class="kpi-label">커버리지 최근값 / 정상 하한(LCL) / 상한(UCL)</span>
                  <strong class="kpi-val">{_esc(_fmt_num(cov_spc.get('latest_value'), 2, 'x'))} / {_esc(_fmt_num(cov_spc.get('lcl_base'), 2, 'x'))} / {_esc(_fmt_num(cov_spc.get('ucl_base'), 2, 'x'))}</strong>
                  <span class="kpi-hint">1배 미만이면 번 돈보다 배당을 더 많이 주는 상태</span>
                </div>
              </div>
              <p class="chart-guide-line">차트 읽는 법: <strong>왼쪽 2개</strong>는 동종 업종 중앙값 대비 격차(막대가 아래로 내려가면 이 회사만의 약세), <strong>오른쪽 2개</strong>는 과거 평소 변동 범위(점선 UCL·LCL) 이탈 여부입니다.</p>
              <div class="chart-grid">
                <div class="chart-box">{roe_sector_svg}</div>
                <div class="chart-box">{roe_spc_svg}</div>
                <div class="chart-box">{cov_sector_svg}</div>
                <div class="chart-box">{cov_spc_svg}</div>
              </div>
              <ul class="commentary">{commentary_items}</ul>
            </article>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{_esc(title)}</title>
  <style>
    :root {{
      --bg: #f1f5f9;
      --surface: #ffffff;
      --border: #e2e8f0;
      --text: #0f172a;
      --muted: #64748b;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 24px 16px 48px;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Malgun Gothic",
                   "Noto Sans KR", "Segoe UI", Roboto, sans-serif;
      line-height: 1.5;
    }}
    .container {{ max-width: 1240px; margin: 0 auto; }}
    .hero {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 20px 24px;
      margin-bottom: 20px;
    }}
    .hero h1 {{ margin: 0 0 6px; font-size: 1.45rem; }}
    .hero p {{ margin: 0; color: var(--muted); font-size: 0.92rem; }}
    .meta-row {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }}
    .meta-pill {{
      display: inline-block;
      padding: 3px 10px;
      border-radius: 999px;
      background: #e2e8f0;
      color: #334155;
      font-size: 0.78rem;
      font-weight: 600;
    }}
    .meta-pill.warn {{ background: #fef3c7; color: #b45309; }}
    .table-wrap {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      overflow-x: auto;
      margin-bottom: 24px;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.86rem; }}
    th, td {{ padding: 10px 12px; text-align: left; border-bottom: 1px solid var(--border); white-space: nowrap; }}
    th {{ background: #f8fafc; color: #475569; font-weight: 600; }}
    .badge {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 0.76rem;
      font-weight: 700;
    }}
    .badge.lg {{ padding: 4px 12px; font-size: 0.82rem; }}
    .cards {{ display: flex; flex-direction: column; gap: 20px; }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 20px;
    }}
    .card-head {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 12px;
      margin-bottom: 12px;
    }}
    .card-head h2 {{ margin: 0; font-size: 1.15rem; }}
    .ticker {{ color: var(--muted); font-weight: 500; font-size: 0.95rem; }}
    .sub {{ margin: 2px 0 0; color: var(--muted); font-size: 0.84rem; }}
    .flag-row {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }}
    .flag {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 6px;
      font-size: 0.75rem;
      font-weight: 600;
    }}
    .flag.ok {{ background: #dcfce7; color: #166534; }}
    .flag.warn {{ background: #ffedd5; color: #9a3412; }}
    .flag.danger {{ background: #fee2e2; color: #991b1b; }}
    .flag.muted {{ background: #f1f5f9; color: #475569; }}
    .reason-cell {{ white-space: normal; min-width: 220px; max-width: 340px; font-size: 0.78rem; color: #334155; line-height: 1.4; }}
    .reason-box {{
      border-left: 4px solid #b45309;
      border-radius: 8px;
      padding: 10px 14px;
      margin-bottom: 12px;
    }}
    .reason-title {{ font-size: 0.82rem; font-weight: 800; margin-bottom: 4px; }}
    .reason-box ul {{ margin: 0; padding-left: 18px; font-size: 0.82rem; color: #1e293b; line-height: 1.5; }}
    .reason-box li {{ margin-bottom: 2px; }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 10px;
      margin-bottom: 14px;
    }}
    .kpi {{
      background: #f8fafc;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 8px 12px;
    }}
    .kpi-label {{ display: block; font-size: 0.75rem; color: var(--muted); font-weight: 600; }}
    .kpi-val {{ font-size: 0.92rem; color: var(--text); }}
    .kpi-hint {{ display: block; font-size: 0.72rem; color: #64748b; margin-top: 2px; }}
    .chart-guide-line {{ margin: 0 0 10px; font-size: 0.78rem; color: #475569; background: #f8fafc; padding: 7px 10px; border-radius: 6px; border: 1px solid var(--border); }}
    .guide-box {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-left: 4px solid #0f766e;
      border-radius: 12px;
      padding: 16px 20px;
      margin-bottom: 20px;
    }}
    .guide-box summary {{
      cursor: pointer;
      font-weight: 800;
      font-size: 0.98rem;
      color: #0f766e;
      list-style: none;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    .guide-box summary::-webkit-details-marker {{ display: none; }}
    .guide-box summary::after {{ content: "접기 ▲"; font-size: 0.78rem; font-weight: 600; color: var(--muted); }}
    .guide-box:not([open]) summary::after {{ content: "펼치기 ▼"; }}
    .guide-body {{ margin-top: 14px; font-size: 0.85rem; color: #334155; }}
    .guide-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
      gap: 12px;
      margin: 12px 0;
    }}
    .guide-card {{
      background: #f8fafc;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px 14px;
    }}
    .guide-card h3 {{ margin: 0 0 6px; font-size: 0.88rem; color: #0f172a; }}
    .guide-card p, .guide-card li {{ font-size: 0.81rem; line-height: 1.55; margin: 0 0 4px; }}
    .guide-card ul {{ margin: 0; padding-left: 16px; }}
    .guide-table {{ width: 100%; border-collapse: collapse; font-size: 0.81rem; margin-top: 8px; }}
    .guide-table th, .guide-table td {{ padding: 7px 9px; border-bottom: 1px solid var(--border); white-space: normal; vertical-align: top; }}
    .guide-table th {{ background: #f1f5f9; color: #334155; }}
    .chart-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
      gap: 12px;
      margin-bottom: 14px;
    }}
    .chart-box {{ width: 100%; }}
    .spc-svg {{ width: 100%; height: auto; display: block; }}
    .commentary {{
      margin: 0;
      padding-left: 18px;
      color: #334155;
      font-size: 0.88rem;
    }}
    .commentary li {{ margin-bottom: 4px; }}
    .footer {{
      margin-top: 28px;
      text-align: center;
      color: var(--muted);
      font-size: 0.78rem;
    }}
  </style>
</head>
<body>
  <main class="container">
    <section class="hero">
      <h1>{_esc(title)}</h1>
      <p>제조업 품질관리(SPC · 통계적 공정관리)를 기업 재무제표에 적용해, <strong>배당 유지 체력 · 실적 정점(피크아웃) 함정 · 업황 침체 vs 개별 부실</strong>을 한눈에 진단하는 리포트입니다.</p>
      <div class="meta-row">
        <span class="meta-pill">소스: {_esc(source)}</span>
        <span class="meta-pill">기준 시점: {_esc(as_of)}</span>
        <span class="meta-pill">적용 스냅샷: {_esc(eff_snap)}</span>
        <span class="meta-pill">진단 종목: {len(results)}개</span>
        {stale_badge}
      </div>
    </section>

    <details class="guide-box" open>
      <summary>처음 보는 사람을 위한 1분 읽는 법 · 용어 &amp; 피크아웃 해석 가이드</summary>
      <div class="guide-body">
        <div class="guide-grid">
          <div class="guide-card">
            <h3>1. 이 리포트가 답해주는 3가지 질문</h3>
            <ul>
              <li><strong>배당 체력:</strong> 이 회사가 앞으로도 배당을 안 깎고 줄 만큼 이익이 안정적인가? (<code>ROE</code> · <code>배당커버리지</code>)</li>
              <li><strong>피크아웃 함정:</strong> 지금 실적이 좋아 보여도, 경기 꼭지(정점)에서 사서 물릴 위험은 없는가? (<code>PEAKOUT</code>)</li>
              <li><strong>원인 분리:</strong> 실적이 흔들릴 때 업황 전체 탓인가, 이 회사만 나쁜 단품 불량인가? (<code>업종 잔차</code>)</li>
            </ul>
          </div>
          <div class="guide-card">
            <h3>2. 피크아웃 경보 vs 우량 복리주 구분 원리</h3>
            <ul>
              <li><strong>과열 피크아웃(OVEREXTENDED):</strong> 과거에 이익이 낮았던 경기민감주가 최근 ROE가 평소 상한(UCL)을 뚫고 급등하며 변동성이 커진 상태 → <em>“고점 매수 주의”</em></li>
              <li><strong>정점 꺾임(ROLLOVER):</strong> 최근 1~2기 정점 이후 급락하며 안전여유도(P_pl)가 빠르게 무너지는 상태 → <em>“실적 하락 초입 경보”</em></li>
              <li><strong>우량 복리주(Steady Compounder):</strong> 과거 내내 ROE가 높고 흔들림이 적은 기업은 일시적 호황에도 피크아웃 오경보를 차단합니다.</li>
            </ul>
          </div>
          <div class="guide-card">
            <h3>3. 신호등 4단계 &amp; 바로 할 행동</h3>
            <ul>
              <li><span class="badge" style="color:#15803d;background:#dcfce7;">안정</span> 평소 범위 내에서 안전하게 유지 → 보유·분할 매수 검토</li>
              <li><span class="badge" style="color:#b45309;background:#fef3c7;">주의</span> 안전여유도 1.0 미만, 3기 연속 하락, 무배당 전환 등 → <code>21번(본업바닥)</code>·<code>05번(공시)</code> 확인</li>
              <li><span class="badge" style="color:#c2410c;background:#ffedd5;">피크아웃 경보</span> 경기 정점 과열·꺾임 신호 → 추격 매수 금지, <code>21번</code>으로 기대감 과열 점검</li>
              <li><span class="badge" style="color:#b91c1c;background:#fee2e2;">하한 이탈</span> 평소 하한(LCL) 붕괴 또는 자본잠식 → <code>18번(배당삭감 전조)</code>·<code>05번</code> 즉시 점검</li>
            </ul>
          </div>
        </div>

        <table class="guide-table" aria-label="핵심 지표 쉬운 해설표">
          <thead>
            <tr>
              <th style="width:18%;">지표 이름</th>
              <th style="width:44%;">쉬운 뜻 (비유)</th>
              <th style="width:38%;">해석 기준</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>ROE (자기자본이익률)</strong></td>
              <td>회사가 자기 돈 100원으로 1년에 얼마를 벌었는지 보여주는 수익성 지표</td>
              <td>최소 하한 기준(LSL) <strong>5.0%</strong> 이상 유지가 목표</td>
            </tr>
            <tr>
              <td><strong>배당커버리지 (EPS/DPS)</strong></td>
              <td>1주당 번 돈(EPS)으로 배당금(DPS)을 몇 배나 감당할 수 있는지 보여주는 방어력</td>
              <td>최소 기준 <strong>1.0x</strong> (1배 미만이면 번 돈보다 배당을 더 주는 적자배당 상태)</td>
            </tr>
            <tr>
              <td><strong>P_pl (안전여유도)</strong></td>
              <td>평균 실적이 최소 기준선(LSL)보다 평소 흔들림(3σ) 대비 얼마나 여유 있게 떨어져 있는가</td>
              <td><strong>1.0 이상</strong> 안정 · <strong>0.5~1.0</strong> 관찰 · <strong>0.5 미만</strong> 불안정</td>
            </tr>
            <tr>
              <td><strong>하방 P_pl / 95% LCB</strong></td>
              <td><strong>하방 P_pl</strong>은 위로 잘 번 해는 벌점 주지 않고 <em>아래로 빠진 흔들림만</em> 계산. <strong>LCB</strong>는 연수가 적을 때 보수적으로 낮춰 잡은 하한치</td>
              <td>하방 P_pl &gt; 일반 P_pl이면 우상향 성향. LCB까지 양수면 보수적으로도 안전</td>
            </tr>
            <tr>
              <td><strong>CL / LCL / UCL (관리도)</strong></td>
              <td>과거 데이터로 계산한 평소 평균(CL)과 정상 변동 범위(하한 LCL ~ 상한 UCL)</td>
              <td>최근 점이 <strong>LCL 아래</strong>로 빠지면 비정상 급락, <strong>UCL 위</strong>면 단기 과열 점검</td>
            </tr>
            <tr>
              <td><strong>업종 잔차 · 시장 폴백</strong></td>
              <td><code>내 종목 - 동종 업종 중앙값</code>. 동종 기업이 3개 미만이면 전체 시장 중앙값(<code>시장 폴백</code>)으로 비교</td>
              <td>잔차가 <strong>(-)</strong>로 벌어지면 업황 탓이 아니라 <em>이 회사만의 약세</em> 신호</td>
            </tr>
            <tr>
              <td><strong>부분 진단 / 데이터 부족</strong></td>
              <td>통계 왜곡을 막기 위해 유효 연수가 <strong>5기 미만</strong>인 지표는 억지로 점수를 내지 않음</td>
              <td><code>▲</code>/<code>▼</code> 표시는 극단값이 차트 상·하한에 표시됨을 뜻함(마우스 올리면 원값 표시)</td>
            </tr>
          </tbody>
        </table>
      </div>
    </details>

    <section class="table-wrap" aria-label="진단 요약표">
      <table>
        <thead>
          <tr>
            <th>티커</th>
            <th>종목명</th>
            <th>섹터</th>
            <th>신호</th>
            <th>판정 사유</th>
            <th>진단 완전성</th>
            <th>최근 ROE</th>
            <th>ROE P_pl</th>
            <th>ROE 하방 P_pl</th>
            <th>최근 커버리지</th>
            <th>커버리지 P_pl</th>
            <th>비교 기준</th>
          </tr>
        </thead>
        <tbody>
          {"".join(summary_rows)}
        </tbody>
      </table>
    </section>

    <section class="cards">
      {"".join(cards_html)}
    </section>

    <footer class="footer">
      Corporate SPC Lite · Pure-Stdlib Static Diagnostics (No External CDN / Zero Look-Ahead PIT)
    </footer>
  </main>
</body>
</html>
"""
