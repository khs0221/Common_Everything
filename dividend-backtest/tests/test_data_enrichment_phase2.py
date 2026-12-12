"""Unit tests for Phase 2 optional official API integrations and price cache gap protection."""
import ast
import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
NB_04_PATH = REPO_ROOT / "dividend-backtest" / "notebooks" / "colab_screener.ipynb"


def _load_nb04_funcs(func_names: set[str], extra_ns: dict | None = None) -> dict:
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
    ns = {
        "re": re,
        "math": math,
        "pd": pd,
        "datetime": datetime,
        "timedelta": timedelta,
        "timezone": timezone,
        "_KST_TZ": timezone(timedelta(hours=9)),
        "_HEADERS": {"User-Agent": "test"},
        "_EXCLUDE_RE": re.compile(r"(ETF|ETN|리츠|스팩|SPAC)"),
    }
    if extra_ns:
        ns.update(extra_ns)
    exec(compile(mod, str(NB_04_PATH), "exec"), ns)
    return ns


class _FakeResp:
    def __init__(self, status_code=200, json_data=None, text=""):
        self.status_code = status_code
        self._json = json_data
        self.text = text or (json.dumps(json_data) if json_data is not None else "")

    def json(self):
        return self._json


def test_krx_market_list_schema_and_unit_conversion():
    calls = []

    def fake_get(url, params=None, headers=None, timeout=15, max_retries=2):
        calls.append((url, params, headers))
        # First date empty (holiday), second date returns rows
        if len(calls) == 1:
            return _FakeResp(200, {"OutBlock_1": []})
        return _FakeResp(200, {
            "OutBlock_1": [
                {"ISU_CD": "005930", "ISU_NM": "삼성전자", "TDD_CLSPRC": "70,000", "MKTCAP": "400000000000000"},
                {"ISU_CD": "005935", "ISU_NM": "삼성전자우", "TDD_CLSPRC": "58,000", "MKTCAP": "50000000000000"},
                {"ISU_CD": "123450", "ISU_NM": "테스트스팩1호", "TDD_CLSPRC": "2,000", "MKTCAP": "10000000000"},
            ]
        })

    ns = _load_nb04_funcs({"_num", "fetch_krx_market_list"}, {"_http_get_retry": fake_get})
    df = ns["fetch_krx_market_list"]("KOSPI", "sample_krx_key")

    assert len(df) == 3
    assert "data-dbg.krx.co.kr/svc/apis/sto/stk_bydd_trd" in calls[0][0]
    assert calls[0][2]["AUTH_KEY"] == "sample_krx_key"
    row_sec = df[df["ticker"] == "005930"].iloc[0]
    assert row_sec["mcap_eok"] == 4000000.0
    assert row_sec["close"] == 70000.0
    assert bool(row_sec["is_pref"]) is False
    assert bool(df[df["ticker"] == "005935"].iloc[0]["is_pref"]) is True
    assert bool(df[df["ticker"] == "123450"].iloc[0]["excluded"]) is True


def test_ecos_kr10y_parsing_and_key_masking(capsys):
    def fake_ok(url, headers=None, timeout=12, max_retries=2):
        return _FakeResp(200, {
            "StatisticSearch": {
                "row": [
                    {"TIME": "20261210", "DATA_VALUE": "3.12"},
                    {"TIME": "20261211", "DATA_VALUE": "3.15"},
                ]
            }
        })

    ns = _load_nb04_funcs({"_num", "fetch_ecos_kr10y"}, {"_http_get_retry": fake_ok})
    assert abs(ns["fetch_ecos_kr10y"]("MY_SECRET_ECOS") - 0.0315) < 1e-9

    # Error masking test
    def fake_err(url, headers=None, timeout=12, max_retries=2):
        raise RuntimeError(f"failed on {url}")

    ns_err = _load_nb04_funcs({"_num", "fetch_ecos_kr10y"}, {"_http_get_retry": fake_err})
    assert ns_err["fetch_ecos_kr10y"]("MY_SECRET_ECOS") is None
    captured = capsys.readouterr().out
    assert "MY_SECRET_ECOS" not in captured


def test_fsc_dividend_schedule_unquote_xml_and_cycle():
    seen_keys = []

    def fake_fsc(url, params=None, headers=None, timeout=15, max_retries=2):
        seen_keys.append(params["serviceKey"])
        return _FakeResp(200, {
            "response": {
                "body": {
                    "items": {
                        "item": [
                            {"dvdnBasDt": "20260331", "cashDvdnPayDt": "20260515", "scrsItmsKcdNm": "보통주", "stckGenrDvdnAmt": "361"},
                            {"dvdnBasDt": "20260630", "cashDvdnPayDt": "20260815", "scrsItmsKcdNm": "보통주", "stckGenrDvdnAmt": "361"},
                            {"dvdnBasDt": "20260930", "cashDvdnPayDt": "20261115", "scrsItmsKcdNm": "보통주", "stckGenrDvdnAmt": "361"},
                            {"dvdnBasDt": "20261231", "cashDvdnPayDt": "20270415", "scrsItmsKcdNm": "보통주", "stckGenrDvdnAmt": "361"},
                            {"dvdnBasDt": "20261231", "cashDvdnPayDt": "20270415", "scrsItmsKcdNm": "우선주", "stckGenrDvdnAmt": "362"},
                        ]
                    }
                }
            }
        })

    ns = _load_nb04_funcs({"_num", "fetch_fsc_dividend_schedule"}, {"_http_get_retry": fake_fsc})
    res = ns["fetch_fsc_dividend_schedule"]("1301110006246", "005930", "abc%2Bdef%3D")
    assert seen_keys[0] == "abc+def="
    assert res["div_cycle"] == "분기배당"
    assert res["latest_bas_dt"] == "20261231"
    assert res["pref_dps"] == 362.0

    # XML error guard
    ns_xml = _load_nb04_funcs(
        {"_num", "fetch_fsc_dividend_schedule"},
        {"_http_get_retry": lambda *a, **kw: _FakeResp(200, text="<OpenAPI_ServiceResponse><errMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</errMsg></OpenAPI_ServiceResponse>")},
    )
    assert ns_xml["fetch_fsc_dividend_schedule"]("1301110006246", "005930", "bad")["latest_bas_dt"] == ""


def test_price_cache_overlap_gap_detection():
    ns = _load_nb04_funcs({"merge_daily_price_with_gap_check"})
    merge = ns["merge_daily_price_with_gap_check"]

    idx_old = pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"])
    df_old = pd.DataFrame({"open": 100.0, "high": 102.0, "low": 99.0, "close": 100.0, "volume": 1000.0}, index=idx_old)

    # 1) Normal incremental merge (no split gap)
    idx_new = pd.to_datetime(["2026-12-03", "2026-12-04", "2026-12-05"])
    df_new = pd.DataFrame({"open": 100.0, "high": 103.0, "low": 99.0, "close": [100.0, 100.2, 101.0], "volume": 1200.0}, index=idx_new)
    merged, need_full = merge(df_old, df_new)
    assert need_full is False
    assert len(merged) == 5

    # 2) 5:1 stock split gap (>0.5% mismatch on overlapping date) -> need_full=True
    df_split = pd.DataFrame({"open": 20.0, "high": 21.0, "low": 19.8, "close": [20.0, 20.1, 20.5], "volume": 5000.0}, index=idx_new)
    _, need_full_split = merge(df_old, df_split)
    assert need_full_split is True


def test_fsc_dividend_schedule_empty_string_items_guard():
    ns = _load_nb04_funcs(
        {"_num", "fetch_fsc_dividend_schedule"},
        {"_http_get_retry": lambda *a, **kw: _FakeResp(200, {"response": {"body": {"items": ""}}})},
    )
    res = ns["fetch_fsc_dividend_schedule"]("1301110006246", "005930", "valid_key")
    assert res["latest_bas_dt"] == ""
    assert res["div_cycle"] == ""
