#!/usr/bin/env python3
"""Command-line interface for Corporate SPC Lite."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

_PKG_DIR = Path(__file__).resolve().parent
if str(_PKG_DIR) not in sys.path:
    sys.path.insert(0, str(_PKG_DIR))

from adapters import (  # noqa: E402
    PitJsonlAdapter,
    TabularAdapter,
    normalize_ticker,
)
from metrics import (  # noqa: E402
    DEFAULT_COVERAGE_LSL,
    DEFAULT_ROE_LSL,
    diagnose_ticker,
)
from report import render_html_report  # noqa: E402

DEFAULT_PIT_TICKERS: tuple[str, ...] = (
    "033780",  # KT&G (HTML '&' escaping + steady general)
    "005930",  # 삼성전자 (cyclical general)
    "005380",  # 현대차 (general)
    "029780",  # 삼성카드 (financial_holding -> market_fallback + partial n=4 ROE)
    "105560",  # KB금융 (bank + partial n=4 ROE / valid Coverage)
)

DEFAULT_PIT_PATH = _PKG_DIR.parent / "dividend-backtest" / "data" / "kr_fundamentals_pit.jsonl.gz"
DEFAULT_OUTPUT_PATH = _PKG_DIR / "output" / "spc_report.html"


def load_watchlist_tickers(path: Path) -> list[str]:
    """Load ordered normalized tickers from a watchlist JSON array (docs/data/watchlist.json)."""
    if not path.is_file():
        raise FileNotFoundError(f"Watchlist file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("Watchlist JSON must be an array of stock objects or ticker strings.")
    tickers: list[str] = []
    for item in data:
        if isinstance(item, str) and item.strip():
            tickers.append(normalize_ticker(item))
        elif isinstance(item, dict):
            raw = item.get("dart_stock_code") or item.get("stock_code") or item.get("ticker")
            if raw is not None and str(raw).strip():
                tickers.append(normalize_ticker(str(raw)))
    return tickers


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Corporate SPC Lite — Fundamental Time-Series SPC Diagnostic Report Generator"
    )
    parser.add_argument(
        "--source",
        choices=("pit", "csv", "jsonl"),
        default="pit",
        help="Input data source format (default: pit)",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Path to input file (defaults to dividend-backtest/data/kr_fundamentals_pit.jsonl.gz for pit)",
    )
    parser.add_argument(
        "--tickers",
        type=str,
        default=None,
        help="Comma-separated ticker list (defaults to 5 PIT sample tickers for pit, or all tickers for csv/jsonl)",
    )
    parser.add_argument(
        "--from-watchlist",
        dest="from_watchlist",
        type=Path,
        default=None,
        help="Optional watchlist JSON path (e.g. docs/data/watchlist.json) to diagnose its tickers",
    )
    parser.add_argument(
        "--as-of",
        dest="as_of",
        type=str,
        default=None,
        help="Strict point-in-time cutoff period (e.g. 2024 or 2024Q4)",
    )
    parser.add_argument(
        "--allow-stale",
        action="store_true",
        help="Allow falling back to latest available PIT snapshot when --as-of exceeds max snapshot year",
    )
    parser.add_argument(
        "--roe-decimal",
        action="store_true",
        help="Interpret ROE column in csv/jsonl input as decimal (e.g. 0.085 -> 8.5%%)",
    )
    parser.add_argument(
        "--roe-lsl",
        type=float,
        default=DEFAULT_ROE_LSL,
        help=f"ROE lower specification limit in %% (default: {DEFAULT_ROE_LSL})",
    )
    parser.add_argument(
        "--coverage-lsl",
        type=float,
        default=DEFAULT_COVERAGE_LSL,
        help=f"Dividend coverage lower specification limit in x (default: {DEFAULT_COVERAGE_LSL})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help="Output HTML report path",
    )
    parser.add_argument(
        "--json-output",
        type=Path,
        default=None,
        help="Optional path to also export JSON diagnostics (strict allow_nan=False)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    input_path: Path
    if args.input is not None:
        input_path = args.input
    elif args.source == "pit":
        input_path = DEFAULT_PIT_PATH
    else:
        parser.error("--input is required when --source is csv or jsonl")

    if args.source == "pit":
        adapter = PitJsonlAdapter(input_path, allow_stale=args.allow_stale)
    else:
        adapter = TabularAdapter(
            input_path,
            roe_is_decimal=args.roe_decimal,
            file_format=args.source,
        )

    try:
        universe, metadata = adapter.load_universe(as_of_period=args.as_of)
    except (FileNotFoundError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    available_tickers = sorted({pt.ticker for pt in universe})
    available_set = set(available_tickers)

    if args.tickers:
        requested = [
            normalize_ticker(tok)
            for tok in args.tickers.split(",")
            if tok.strip()
        ]
    elif args.from_watchlist is not None:
        try:
            requested = load_watchlist_tickers(args.from_watchlist)
        except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 1
    elif args.source == "pit":
        requested = list(DEFAULT_PIT_TICKERS)
    else:
        requested = available_tickers

    valid_tickers: list[str] = []
    seen: set[str] = set()
    for t in requested:
        if t in seen:
            continue
        seen.add(t)
        if t not in available_set:
            print(f"[WARN] Unknown ticker skipped: {t}", file=sys.stderr)
            continue
        valid_tickers.append(t)

    if not valid_tickers:
        print("[ERROR] No valid tickers remaining to diagnose.", file=sys.stderr)
        return 1

    results = [
        diagnose_ticker(
            universe,
            t,
            roe_lsl=args.roe_lsl,
            coverage_lsl=args.coverage_lsl,
        )
        for t in valid_tickers
    ]

    html_content = render_html_report(results, metadata=metadata)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(html_content, encoding="utf-8")

    if args.json_output is not None:
        args.json_output.parent.mkdir(parents=True, exist_ok=True)
        args.json_output.write_text(
            json.dumps(
                {"metadata": metadata, "results": results},
                ensure_ascii=False,
                indent=2,
                allow_nan=False,
            ),
            encoding="utf-8",
        )

    for res in results:
        print(
            f"{res['ticker']} {res['name']} | {res['signal']} | {res['completeness']} | "
            f"ROE={res['roe']['spc']['latest_value']} | COV={res['coverage']['spc']['latest_value']}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
