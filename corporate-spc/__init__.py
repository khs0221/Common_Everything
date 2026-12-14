"""Corporate SPC Lite: Statistical Process Control diagnostics for fundamental time series."""

from __future__ import annotations

import sys
from pathlib import Path

_PKG_DIR = str(Path(__file__).resolve().parent)

try:
    from .adapters import (
        BaseAdapter,
        FinancialPoint,
        PitJsonlAdapter,
        TabularAdapter,
        compute_coverage,
        is_contiguous_period,
        normalize_ticker,
        parse_period_key,
    )
    from .metrics import (
        COVERAGE_SIGMA_FLOOR,
        D2_MR2,
        D4_MR2,
        DEFAULT_COVERAGE_LSL,
        DEFAULT_ROE_LSL,
        MIN_SAMPLES,
        ROE_SIGMA_FLOOR,
        analyze_control_chart,
        compute_capability,
        compute_sector_residuals,
        diagnose_ticker,
    )
    from .report import render_html_report
except ImportError:
    if _PKG_DIR not in sys.path:
        sys.path.insert(0, _PKG_DIR)
    from adapters import (  # type: ignore[no-redef]
        BaseAdapter,
        FinancialPoint,
        PitJsonlAdapter,
        TabularAdapter,
        compute_coverage,
        is_contiguous_period,
        normalize_ticker,
        parse_period_key,
    )
    from metrics import (  # type: ignore[no-redef]
        COVERAGE_SIGMA_FLOOR,
        D2_MR2,
        D4_MR2,
        DEFAULT_COVERAGE_LSL,
        DEFAULT_ROE_LSL,
        MIN_SAMPLES,
        ROE_SIGMA_FLOOR,
        analyze_control_chart,
        compute_capability,
        compute_sector_residuals,
        diagnose_ticker,
    )
    from report import render_html_report  # type: ignore[no-redef]

__all__ = [
    "BaseAdapter",
    "FinancialPoint",
    "PitJsonlAdapter",
    "TabularAdapter",
    "compute_coverage",
    "is_contiguous_period",
    "normalize_ticker",
    "parse_period_key",
    "COVERAGE_SIGMA_FLOOR",
    "D2_MR2",
    "D4_MR2",
    "DEFAULT_COVERAGE_LSL",
    "DEFAULT_ROE_LSL",
    "MIN_SAMPLES",
    "ROE_SIGMA_FLOOR",
    "analyze_control_chart",
    "compute_capability",
    "compute_sector_residuals",
    "diagnose_ticker",
    "render_html_report",
]
