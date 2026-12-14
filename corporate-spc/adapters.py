"""Data adapters for Corporate SPC Lite (Point-in-Time JSONL and Tabular CSV/JSONL)."""

from __future__ import annotations

import csv
import gzip
import json
import math
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

_ANNUAL_RE = re.compile(r"^(\d{4})$")
_QUARTER_RE = re.compile(r"^(\d{4})-?[Qq]([1-4])$")


@dataclass(frozen=True)
class FinancialPoint:
    """Standardized single-period corporate fundamental observation.

    Attributes:
        ticker: Normalized ticker code (e.g. "005930").
        name: Company display name.
        sector: Sector / industry classification.
        period: Period label ("2024" for annual, "2024Q3" for quarterly).
        roe: Return on equity in percentage points (e.g. 8.5 means 8.5%).
        eps: Earnings per share.
        dps: Dividends per share.
        coverage: Dividend coverage ratio (eps / dps when dps > 0, else None).
        equity_negative: True when reported equity <= 0 (triggers ROE nulling).
    """

    ticker: str
    name: str
    sector: str
    period: str
    roe: float | None
    eps: float | None
    dps: float | None
    coverage: float | None
    equity_negative: bool = False


def normalize_ticker(ticker: str) -> str:
    """Normalize a ticker string (strip whitespace, 6-digit zero-pad for numeric KRX tickers)."""
    cleaned = str(ticker).strip()
    if cleaned.isdigit() and len(cleaned) <= 6:
        return cleaned.zfill(6)
    return cleaned


def parse_period_key(period: str) -> tuple[int, int]:
    """Parse an annual ('2024') or quarterly ('2024Q3', '2024-Q3') period into (year, quarter).

    Annual periods map to (year, 0). Quarterly periods map to (year, 1..4).
    """
    text = str(period).strip()
    m_ann = _ANNUAL_RE.match(text)
    if m_ann:
        return (int(m_ann.group(1)), 0)
    m_qtr = _QUARTER_RE.match(text)
    if m_qtr:
        return (int(m_qtr.group(1)), int(m_qtr.group(2)))
    raise ValueError(f"Unsupported period format: {period!r} (expected YYYY or YYYYQ[1-4])")


def is_contiguous_period(p1: str, p2: str) -> bool:
    """Return True if p2 immediately follows p1 without a missing period gap."""
    y1, q1 = parse_period_key(p1)
    y2, q2 = parse_period_key(p2)
    if q1 == 0 and q2 == 0:
        return y2 == y1 + 1
    if q1 > 0 and q2 > 0:
        return (y2 == y1 and q2 == q1 + 1) or (y2 == y1 + 1 and q1 == 4 and q2 == 1)
    return False


def _safe_float(v: Any) -> float | None:
    """Sanitize a value into a finite float, rejecting bool, None, empty, NaN, and Inf."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, str):
        s = v.strip()
        if not s or s.lower() in {"nan", "inf", "-inf", "+inf", "none", "null", "n/a", "-"}:
            return None
        v = s
    try:
        val = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(val):
        return None
    return val


def compute_coverage(eps: float | None, dps: float | None) -> float | None:
    """Compute dividend coverage (EPS / DPS), preserving negative ratios when EPS < 0."""
    if dps is not None and dps > 0.0 and eps is not None:
        ratio = eps / dps
        return ratio if math.isfinite(ratio) else None
    return None


def _open_text(path: Path) -> TextIO:
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8")
    return path.open("r", encoding="utf-8")


class BaseAdapter(ABC):
    """Abstract base adapter for loading fundamental time-series universes."""

    @abstractmethod
    def load_universe(
        self,
        as_of_period: str | None = None,
    ) -> tuple[list[FinancialPoint], dict[str, Any]]:
        """Load universe points as of `as_of_period` without look-ahead bias."""


class PitJsonlAdapter(BaseAdapter):
    """Read-only Point-in-Time adapter for `kr_fundamentals_pit.jsonl.gz`.

    Guarantees strict zero look-ahead bias:
      - Reads exclusively from `record["snapshots"][effective_snapshot_year]`.
      - Never reads top-level `act_dps` or any snapshot year > effective_snapshot_year.
      - Filters fiscal years strictly to `yr <= int(effective_snapshot_year)`.
      - Nulls ROE and flags `equity_negative=True` whenever `equity[yr] <= 0`.
    """

    def __init__(
        self,
        path: str | Path,
        allow_stale: bool = False,
        sector_map: dict[str, str] | None = None,
    ) -> None:
        self.path = Path(path)
        self.allow_stale = allow_stale
        self.sector_map = {normalize_ticker(k): v for k, v in (sector_map or {}).items()}

    def load_universe(
        self,
        as_of_period: str | None = None,
    ) -> tuple[list[FinancialPoint], dict[str, Any]]:
        if not self.path.exists():
            raise FileNotFoundError(f"PIT data file not found: {self.path}")

        records: list[dict[str, Any]] = []
        all_snapshot_years: set[int] = set()

        with _open_text(self.path) as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                records.append(rec)
                snaps = rec.get("snapshots") or {}
                for yr_str in snaps.keys():
                    try:
                        all_snapshot_years.add(int(yr_str))
                    except (TypeError, ValueError):
                        continue

        if not all_snapshot_years:
            raise ValueError("PIT dataset contains no valid snapshot years.")

        min_year = min(all_snapshot_years)
        max_year = max(all_snapshot_years)

        is_stale = False
        if as_of_period is None:
            effective_year_int = max_year
        else:
            req_year, req_q = parse_period_key(as_of_period)
            if req_q != 0:
                raise ValueError(
                    f"PIT annual snapshots do not support quarterly as_of_period: {as_of_period!r}"
                )
            if req_year < min_year:
                raise ValueError(
                    f"as_of_period {as_of_period!r} is earlier than earliest snapshot {min_year}; "
                    "refusing to fall back to a later snapshot."
                )
            if req_year > max_year:
                if not self.allow_stale:
                    raise ValueError(
                        f"as_of_period {as_of_period!r} exceeds latest snapshot {max_year}; "
                        "pass allow_stale=True to allow stale snapshot fallback."
                    )
                effective_year_int = max_year
                is_stale = True
            else:
                effective_year_int = req_year

        effective_snapshot_year = str(effective_year_int)
        points: list[FinancialPoint] = []
        loaded_tickers: set[str] = set()

        for rec in records:
            ticker = normalize_ticker(rec.get("ticker", ""))
            if not ticker:
                continue
            snaps = rec.get("snapshots") or {}
            # Strict PIT: ONLY read snapshot == effective_snapshot_year (or earlier if stale allowed)
            snap: dict[str, Any] | None = None
            if effective_snapshot_year in snaps:
                snap = snaps[effective_snapshot_year]
            elif self.allow_stale:
                earlier_years = [
                    int(y) for y in snaps.keys()
                    if str(y).isdigit() and int(y) <= effective_year_int
                ]
                if earlier_years:
                    snap = snaps[str(max(earlier_years))]
            if not isinstance(snap, dict):
                continue

            name = str(rec.get("name") or ticker)
            sector = self.sector_map.get(ticker) or str(rec.get("path") or "unknown")

            roe_map = snap.get("roe") or {}
            eps_map = snap.get("eps_reported") or {}
            dps_map = snap.get("dps_common") or {}
            equity_map = snap.get("equity") or {}

            fiscal_years: set[int] = set()
            for m in (roe_map, eps_map, dps_map, equity_map):
                if isinstance(m, dict):
                    for yr_str in m.keys():
                        if str(yr_str).isdigit():
                            yr_int = int(yr_str)
                            # Strictly filter fiscal years <= effective_snapshot_year
                            if yr_int <= effective_year_int:
                                fiscal_years.add(yr_int)

            for yr_int in sorted(fiscal_years):
                yr_key = str(yr_int)
                eq_val = _safe_float(equity_map.get(yr_key))
                equity_negative = eq_val is not None and eq_val <= 0.0

                raw_roe = _safe_float(roe_map.get(yr_key))
                if equity_negative:
                    # Guard against fake positive ROE when both net income and equity are negative
                    roe_pct: float | None = None
                elif raw_roe is not None:
                    # Standardize PIT decimal ROE (e.g. 0.085) to percentage points (8.5)
                    roe_pct = raw_roe * 100.0
                else:
                    roe_pct = None

                eps = _safe_float(eps_map.get(yr_key))
                dps = _safe_float(dps_map.get(yr_key))
                coverage = compute_coverage(eps, dps)

                points.append(
                    FinancialPoint(
                        ticker=ticker,
                        name=name,
                        sector=sector,
                        period=yr_key,
                        roe=roe_pct,
                        eps=eps,
                        dps=dps,
                        coverage=coverage,
                        equity_negative=equity_negative,
                    )
                )
            loaded_tickers.add(ticker)

        metadata = {
            "source": "pit",
            "as_of_period": as_of_period or effective_snapshot_year,
            "effective_snapshot_year": effective_snapshot_year,
            "is_stale": is_stale,
            "ticker_count": len(loaded_tickers),
            "point_count": len(points),
        }
        return points, metadata


class TabularAdapter(BaseAdapter):
    """Adapter for CSV or JSONL tabular datasets (quarterly n=20..40 or annual)."""

    def __init__(
        self,
        path: str | Path,
        roe_is_decimal: bool = False,
        sector_map: dict[str, str] | None = None,
        file_format: str | None = None,
    ) -> None:
        self.path = Path(path)
        self.roe_is_decimal = roe_is_decimal
        self.sector_map = {normalize_ticker(k): v for k, v in (sector_map or {}).items()}
        if file_format is not None and file_format.lower() not in {"csv", "jsonl"}:
            raise ValueError(f"Unsupported file_format: {file_format!r} (expected 'csv' or 'jsonl')")
        self.file_format = file_format.lower() if file_format is not None else None

    def _resolved_format(self) -> str:
        if self.file_format is not None:
            return self.file_format
        suffixes = [s.lower() for s in self.path.suffixes]
        return "csv" if ".csv" in suffixes else "jsonl"

    def _iter_rows(self) -> list[dict[str, Any]]:
        is_csv = self._resolved_format() == "csv"
        rows: list[dict[str, Any]] = []
        with _open_text(self.path) as fh:
            if is_csv:
                reader = csv.DictReader(fh)
                for row in reader:
                    rows.append(dict(row))
            else:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    rows.append(json.loads(line))
        return rows

    def load_universe(
        self,
        as_of_period: str | None = None,
    ) -> tuple[list[FinancialPoint], dict[str, Any]]:
        if not self.path.exists():
            raise FileNotFoundError(f"Tabular data file not found: {self.path}")

        as_of_key = parse_period_key(as_of_period) if as_of_period is not None else None
        raw_rows = self._iter_rows()

        deduped: dict[tuple[str, str], FinancialPoint] = {}
        latest_period_key: tuple[int, int] | None = None
        latest_period_str: str | None = None

        for row in raw_rows:
            ticker_raw = row.get("ticker")
            period_raw = row.get("period")
            if not ticker_raw or not period_raw:
                continue

            p_key = parse_period_key(str(period_raw))
            if as_of_key is not None and p_key > as_of_key:
                continue
            y, q = p_key
            period = f"{y}" if q == 0 else f"{y}Q{q}"

            ticker = normalize_ticker(str(ticker_raw))
            name = str(row.get("name") or ticker)
            sector = self.sector_map.get(ticker) or str(row.get("sector") or "unknown")

            eq_val = _safe_float(row.get("equity"))
            eq_neg_flag = row.get("equity_negative")
            if isinstance(eq_neg_flag, str):
                eq_neg_flag = eq_neg_flag.strip().lower() in {"true", "1", "yes"}
            equity_negative = bool(eq_neg_flag) or (eq_val is not None and eq_val <= 0.0)

            raw_roe = _safe_float(row.get("roe"))
            if equity_negative:
                roe_pct: float | None = None
            elif raw_roe is not None:
                roe_pct = raw_roe * 100.0 if self.roe_is_decimal else raw_roe
            else:
                roe_pct = None

            eps = _safe_float(row.get("eps"))
            dps = _safe_float(row.get("dps"))
            coverage = compute_coverage(eps, dps)
            if coverage is None and eps is None and dps is None:
                coverage = _safe_float(row.get("coverage"))

            # Deduplicate (ticker, period) using last-row-wins semantics
            deduped[(ticker, period)] = FinancialPoint(
                ticker=ticker,
                name=name,
                sector=sector,
                period=period,
                roe=roe_pct,
                eps=eps,
                dps=dps,
                coverage=coverage,
                equity_negative=equity_negative,
            )
            if latest_period_key is None or p_key > latest_period_key:
                latest_period_key = p_key
                latest_period_str = period

        points = sorted(deduped.values(), key=lambda pt: (pt.ticker, parse_period_key(pt.period)))
        loaded_tickers = {pt.ticker for pt in points}
        source_kind = self._resolved_format()
        metadata = {
            "source": source_kind,
            "as_of_period": as_of_period or latest_period_str or "",
            "effective_snapshot_year": latest_period_str or (as_of_period or ""),
            "is_stale": False,
            "ticker_count": len(loaded_tickers),
            "point_count": len(points),
        }
        return points, metadata
