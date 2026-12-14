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

        summary_rows.append(
            "<tr>"
            f"<td><code>{_esc(res['ticker'])}</code></td>"
            f"<td><strong>{_esc(res['name'])}</strong></td>"
            f"<td>{_esc(res['sector'])}</td>"
            f"<td><span class=\"badge\" style=\"color:{sig_fg};background:{sig_bg};\">{_esc(sig_label)}</span></td>"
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
              {flags_html}
              <div class="kpi-grid">
                <div class="kpi">
                  <span class="kpi-label">ROE P_pl / 하방 / LCB</span>
                  <strong class="kpi-val">{_esc(_fmt_num(roe_cap.get('ppl'), 2))} / {_esc(_fmt_num(roe_cap.get('ppl_down'), 2))} / {_esc(_fmt_num(roe_cap.get('ppl_lcb'), 2))}</strong>
                </div>
                <div class="kpi">
                  <span class="kpi-label">ROE 최근 / LCL / UCL</span>
                  <strong class="kpi-val">{_esc(_fmt_num(roe_spc.get('latest_value'), 1, '%'))} / {_esc(_fmt_num(roe_spc.get('lcl_base'), 1, '%'))} / {_esc(_fmt_num(roe_spc.get('ucl_base'), 1, '%'))}</strong>
                </div>
                <div class="kpi">
                  <span class="kpi-label">커버리지 P_pl / 하방 / LCB</span>
                  <strong class="kpi-val">{_esc(_fmt_num(cov_cap.get('ppl'), 2))} / {_esc(_fmt_num(cov_cap.get('ppl_down'), 2))} / {_esc(_fmt_num(cov_cap.get('ppl_lcb'), 2))}</strong>
                </div>
                <div class="kpi">
                  <span class="kpi-label">커버리지 최근 / LCL / UCL</span>
                  <strong class="kpi-val">{_esc(_fmt_num(cov_spc.get('latest_value'), 2, 'x'))} / {_esc(_fmt_num(cov_spc.get('lcl_base'), 2, 'x'))} / {_esc(_fmt_num(cov_spc.get('ucl_base'), 2, 'x'))}</strong>
                </div>
              </div>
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
    .kpi-label {{ display: block; font-size: 0.75rem; color: var(--muted); }}
    .kpi-val {{ font-size: 0.92rem; color: var(--text); }}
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
      <p>재무 시계열(ROE · 배당커버리지)의 공정능력(P_pl / 하방 P_pl / 95% LCB), 섹터 잔차 분리, Phase I/II I-MR 관리도 진단</p>
      <div class="meta-row">
        <span class="meta-pill">소스: {_esc(source)}</span>
        <span class="meta-pill">기준 시점: {_esc(as_of)}</span>
        <span class="meta-pill">적용 스냅샷: {_esc(eff_snap)}</span>
        <span class="meta-pill">진단 종목: {len(results)}개</span>
        {stale_badge}
      </div>
    </section>

    <section class="table-wrap" aria-label="진단 요약표">
      <table>
        <thead>
          <tr>
            <th>티커</th>
            <th>종목명</th>
            <th>섹터</th>
            <th>신호</th>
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
