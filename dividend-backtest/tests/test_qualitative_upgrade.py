"""Unit tests for 05 qualitative monitor and 22 promise-vs-action upgrades (synthetic tickers only)."""
import ast
import json
import os
import re
import sys
import types
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
NB_05_PATH = REPO_ROOT / "dividend-backtest" / "notebooks" / "colab_qualitative_ai_monitor.ipynb"
NB_22_PATH = REPO_ROOT / "dividend-backtest" / "notebooks" / "colab_10y_promise_vs_action.ipynb"


def _load_nb_symbols(nb_path: Path, func_names: set[str], assign_names: set[str] | None = None, extra_ns: dict | None = None) -> dict:
    nb = json.loads(nb_path.read_text(encoding="utf-8-sig"))
    ns = {"os": os, "re": re, "json": json, "pd": pd, "Path": Path}
    if extra_ns:
        ns.update(extra_ns)
    assign_names = assign_names or set()
    for c in nb.get("cells", []):
        if c.get("cell_type") != "code":
            continue
        src = "".join(c.get("source", []))
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in func_names:
                exec(compile(ast.Module(body=[node], type_ignores=[]), f"<{nb_path.name}:{node.name}>", "exec"), ns)
            elif isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id in assign_names:
                        exec(compile(ast.Module(body=[node], type_ignores=[]), f"<{nb_path.name}:{tgt.id}>", "exec"), ns)
    missing = func_names - set(ns.keys())
    assert not missing, f"Missing functions in {nb_path.name}: {missing}"
    return ns


def test_nb05_select_quota_disclosures_caps_and_periodic_guarantee():
    ns = _load_nb_symbols(NB_05_PATH, {"select_quota_disclosures"})
    select_fn = ns["select_quota_disclosures"]

    matched = [
        # 5 dividend/return docs (should be capped at 3)
        (1, "20261110", "주주환원/배당", "현금배당결정 1", "r01"),
        (1, "20261010", "주주환원/배당", "현금배당결정 2", "r02"),
        (1, "20260910", "주주환원/배당", "자기주식취득 3", "r03"),
        (1, "20260810", "주주환원/배당", "자기주식소각 4", "r04"),
        (1, "20260710", "주주환원/배당", "기업가치 제고 5", "r05"),
        # 4 capital allocation docs (should be capped at 3)
        (1, "20261105", "자본배분(신호⑦)", "유상증자 결정 1", "c01"),
        (1, "20261005", "자본배분(신호⑦)", "전환사채 발행 2", "c02"),
        (1, "20260905", "자본배분(신호⑦)", "물적분할 결정 3", "c03"),
        (1, "20260805", "자본배분(신호⑦)", "특수관계인 거래 4", "c04"),
        # 2 IR docs
        (2, "20261101", "IR/공정공시", "기업설명회(IR) 개최", "i01"),
        (2, "20261001", "IR/공정공시", "영업(잠정)실적", "i02"),
        # 1 periodic report (lowest priority=3, must still be guaranteed >= 1)
        (3, "20261114", "정기보고서", "분기보고서 (2026.09)", "p01"),
    ]
    picked = select_fn(matched, max_total=8)
    assert len(picked) == 8
    cats = [x[2] for x in picked]
    assert cats.count("정기보고서") >= 1
    assert cats.count("주주환원/배당") <= 3
    assert cats.count("자본배분(신호⑦)") <= 3
    assert cats.count("IR/공정공시") == 1


def test_nb05_run_deterministic_pre_audit_whitelist_and_levels():
    ns = _load_nb_symbols(
        NB_05_PATH,
        {"run_deterministic_pre_audit"},
        assign_names={
            "PRE_AUDIT_WHITELIST_RE",
            "PRE_AUDIT_ROUTINE_RPT_RE",
            "PRE_AUDIT_SUB_RE",
            "PRE_AUDIT_HIGH_RE",
            "PRE_AUDIT_WATCH_RE",
        },
    )
    pre_audit = ns["run_deterministic_pre_audit"]

    # Financial bonds / ELW / routine RPT must be whitelisted -> 없음
    fin_docs = [
        {"title": "신종자본증권 발행결정 (조건부자본증권)", "ref": "f01"},
        {"title": "후순위채 및 은행채 발행", "ref": "f02"},
        {"title": "ELW 유상증자 관련 파생상품 공시", "ref": "f03"},
        {"title": "특수관계인과의 상품·용역 거래 및 임대차 계약", "ref": "f04"},
    ]
    res_fin = pre_audit(fin_docs)
    assert res_fin["rule_level"] == "없음"
    assert res_fin["triggers"] == []

    # Subsidiary high-risk or parent dilution -> 관찰-룰주의
    sub_docs = [
        {"title": "자회사의 주요경영사항(물적분할 결정)", "ref": "s01"},
        {"title": "전환사채권 발행결정", "ref": "s02"},
    ]
    res_sub = pre_audit(sub_docs)
    assert res_sub["rule_level"] == "관찰-룰주의"
    assert len(res_sub["triggers"]) == 2
    assert res_sub["source_ref"] == "s01"

    # Parent direct high-risk -> 재검토-룰경보
    high_docs = [
        {"title": "회사분할결정(물적분할)", "ref": "h01"},
    ]
    res_high = pre_audit(high_docs)
    assert res_high["rule_level"] == "재검토-룰경보"
    assert res_high["evidence_quote"] == "회사분할결정(물적분할)"
    assert res_high["source_ref"] == "h01"


def test_nb05_migrate_qual_record_legacy_checkpoint():
    ns = _load_nb_symbols(
        NB_05_PATH,
        {"_norm_sig", "_calc_evidence_coverage", "_parse_red_team_score", "_migrate_qual_record"},
    )
    migrate = ns["_migrate_qual_record"]

    legacy = {
        "ticker": "900001",
        "name": "합성구버전",
        "role": "보유중",
        "n_dart": 2,
        "ai": {
            "overall_grade": "유지",
            "signal_5_div_cut": {"status": "없음", "summary": "정상"},
            "signal_6_return_policy": None,
            "signal_7_capital_alloc": "정상",
            "ir_key_points": None,
            "analyst_comment": None,
            "_model": "gemini-2.5-flash-lite",
        },
        "pre_audit": None,
    }
    out = migrate(legacy)
    assert out["ticker"] == "900001"
    assert out["pre_audit"]["rule_level"] == "없음"
    assert out["ai"]["red_team_risk"] == ""
    assert out["ai"]["red_team_score"] is None
    assert out["ai"]["signal_5_div_cut"]["evidence_quote"] == ""
    assert out["ai"]["evidence_coverage"] == "0/3"


def test_nb05_compute_concentration_xray_equal_weight_and_exclusions():
    ns = _load_nb_symbols(
        NB_05_PATH,
        {"compute_concentration_xray"},
        assign_names={"TICKER_TO_GROUP"},
    )
    xray_fn = ns["compute_concentration_xray"]

    # Case 1: 3 synthetic tickers all uncategorized -> >=50% but must NOT trigger alert
    res_uncat = xray_fn(
        [{"ticker": "900001"}, {"ticker": "900002"}, {"ticker": "900003"}],
        upstream_ctx={"screener": {}},
    )
    assert res_uncat["total_count"] == 3
    assert res_uncat["alerts"] == []

    # Case 2: 2 of 3 in same named sector ("은행") -> 66.7% triggers sector alert
    res_conc = xray_fn(
        [{"ticker": "900001"}, {"ticker": "900002"}, {"ticker": "900003"}],
        upstream_ctx={
            "screener": {
                "900001": {"sector": "은행"},
                "900002": {"sector": "은행"},
                "900003": {"sector": "자동차"},
            }
        },
    )
    assert len(res_conc["alerts"]) == 1
    assert "은행" in res_conc["alerts"][0]


def test_nb22_elw_filter_raw_count_fallback_and_secrets_loader(monkeypatch):
    # 1) Test Cell 1 load_dart_api_key fallback: Colab Secrets fails -> env fallback
    ns1 = _load_nb_symbols(NB_22_PATH, {"load_dart_api_key"})
    load_key = ns1["load_dart_api_key"]
    monkeypatch.setenv("DART_API_KEY", "SYNTHETIC_ENV_KEY_123")
    assert load_key() == "SYNTHETIC_ENV_KEY_123"

    # Simulate google.colab.userdata returning a secret
    fake_colab = types.ModuleType("google.colab")
    fake_userdata = types.ModuleType("google.colab.userdata")
    fake_userdata.get = lambda name: "SYNTHETIC_SECRET_456" if name == "DART_API_KEY" else ""
    fake_colab.userdata = fake_userdata
    monkeypatch.setitem(sys.modules, "google.colab", fake_colab)
    monkeypatch.setitem(sys.modules, "google.colab.userdata", fake_userdata)
    assert load_key() == "SYNTHETIC_SECRET_456"

    # 2) Test Cell 2 fetch_10y_disclosures ELW filter + raw_count preserving fallback + data_truncated
    dart_called = {"n": 0}

    def fake_http_get(url, timeout=8, retries=3):
        # Return 30 items per page, 29 ELW noise + 1 real dividend disclosure, all in 2026
        items = [
            {"datetime": "2026-11-01", "title": f"ELW 제{i}호 상장폐지", "disclosureId": f"e{i}"}
            for i in range(29)
        ]
        items.append({"datetime": "2026-11-02", "title": "현금배당결정", "disclosureId": "d1"})
        return json.dumps(items).encode("utf-8")

    def fake_dart_bi(code, api_key=None, min_year=2017, corp_map=None):
        dart_called["n"] += 1
        return [{"date": "2020-03-01", "year": 2020, "title": "현금배당결정", "id": "r2020"}]

    # Case A: No DART_API_KEY -> ELW filtered out, raw_count=30 >= 1*30, data_truncated=True
    ns2a = _load_nb_symbols(
        NB_22_PATH,
        {"fetch_10y_disclosures"},
        assign_names={"ELW_NOISE_RE"},
        extra_ns={
            "HIST_START_YEAR": 2017,
            "MAX_DISC_PAGES": 1,
            "DART_API_KEY": "",
            "DART_CORP_MAP": {},
            "http_get": fake_http_get,
            "fetch_dart_10y_disclosures_bi": fake_dart_bi,
        },
    )
    discs_a, meta_a = ns2a["fetch_10y_disclosures"]("900001", min_year=2017, max_pages=1, return_meta=True)
    assert len(discs_a) == 1 and discs_a[0]["title"] == "현금배당결정"
    assert meta_a["raw_count"] == 30
    assert meta_a["dart_used"] is False
    assert meta_a["data_truncated"] is True

    # Case B: DART_API_KEY present -> raw_count=30 triggers OpenDART B/I fallback despite ELW filtering
    ns2b = _load_nb_symbols(
        NB_22_PATH,
        {"fetch_10y_disclosures"},
        assign_names={"ELW_NOISE_RE"},
        extra_ns={
            "HIST_START_YEAR": 2017,
            "MAX_DISC_PAGES": 1,
            "DART_API_KEY": "SYNTHETIC_KEY",
            "DART_CORP_MAP": {"900001": "00999999"},
            "http_get": fake_http_get,
            "fetch_dart_10y_disclosures_bi": fake_dart_bi,
        },
    )
    discs_b, meta_b = ns2b["fetch_10y_disclosures"]("900001", min_year=2017, max_pages=1, return_meta=True)
    assert dart_called["n"] == 1
    assert meta_b["dart_used"] is True
    assert meta_b["data_truncated"] is False
    assert len(discs_b) == 1 and discs_b[0]["year"] == 2020
