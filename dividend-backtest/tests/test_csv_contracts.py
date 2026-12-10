"""CSV Schema Contract, BOM/ticker normalization, and run_mode isolation tests across 04, 05, 21, 22 notebooks."""
import ast
import csv
import datetime
import io
import json
import os
import re
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
NB_DIR = REPO_ROOT / "dividend-backtest" / "notebooks"

ALLOWED_QUAD_21 = {
    "PASS_PROVEN",
    "PASS_FREE_OPT",
    "WATCH_VALUE_TRAP",
    "WATCH_TRAP",
    "AVOID_HOPE",
    "REJECT_HOPE",
}


def _exec_nb_funcs(nb_name: str, func_names: set[str], extra_ns: dict | None = None) -> dict:
    nb = json.loads((NB_DIR / nb_name).read_text(encoding="utf-8-sig"))
    ns = {"os": os, "re": re, "csv": csv, "json": json, "pd": pd, "Path": Path, "datetime": datetime}
    if extra_ns:
        ns.update(extra_ns)
    found = set()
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
                mod = ast.Module(body=[node], type_ignores=[])
                exec(compile(mod, f"<{nb_name}:{node.name}>", "exec"), ns)
                found.add(node.name)
    missing = func_names - found
    assert not missing, f"Missing functions in {nb_name}: {missing}"
    return ns


def test_bom_utf8_sig_strips_first_column():
    raw = "\ufeffcode,name,grade\n5930,삼성전자,PASS\n".encode("utf-8")
    df = pd.read_csv(io.BytesIO(raw), dtype=str, encoding="utf-8-sig")
    df.columns = [c.lstrip("\ufeff").strip() for c in df.columns]
    assert list(df.columns) == ["code", "name", "grade"]
    assert df.loc[0, "code"].zfill(6) == "005930"


def test_quad_21_enum_contract():
    assert {"WATCH_TRAP", "REJECT_HOPE", "AVOID_HOPE", "PASS_PROVEN", "PASS_FREE_OPT", "WATCH_VALUE_TRAP"} == ALLOWED_QUAD_21


def test_core_notebooks_valid_json_and_utf8():
    core_nbs = [
        "colab_screener.ipynb",
        "colab_qualitative_ai_monitor.ipynb",
        "colab_even_if_not_screener.ipynb",
        "colab_10y_promise_vs_action.ipynb",
    ]
    for name in core_nbs:
        path = NB_DIR / name
        assert path.is_file(), f"Missing core notebook: {name}"
        nb = json.loads(path.read_text(encoding="utf-8-sig"))
        assert isinstance(nb.get("cells"), list) and len(nb["cells"]) > 0


def test_nb05_load_pipeline_candidate_tickers_code_col_and_bom(tmp_path):
    ns = _exec_nb_funcs("colab_qualitative_ai_monitor.ipynb", {"load_pipeline_candidate_tickers"})
    loader = ns["load_pipeline_candidate_tickers"]
    csv_p = tmp_path / "even_if_not_latest.csv"
    csv_p.write_text("\ufeffcode,name,group\n5930,합성A,보유\n105560,합성B,관심\n900001,합성C,후보\n", encoding="utf-8-sig")
    added, src = loader([csv_p], existing_roles={}, max_candidates=5)
    assert src == csv_p
    assert added == [("005930", "보유중"), ("105560", "관심"), ("900001", "스크리너후보")]


def test_nb21_export_run_mode_isolation(tmp_path):
    extra = {
        "_dt_21": datetime.datetime,
        "_KST_21": datetime.timezone(datetime.timedelta(hours=9)),
        "WACC_HURDLE": 0.095,
        "SECTOR_WACC_RATES": {"DEFAULT": 0.095},
    }
    ns = _exec_nb_funcs(
        "colab_even_if_not_screener.ipynb",
        {"_kst_today_str", "_update_pipeline_manifest_21", "export_even_if_not_outputs"},
        extra_ns=extra,
    )
    export_fn = ns["export_even_if_not_outputs"]
    out_dir = tmp_path / "even_if_not"
    sample_rec = [{"group": "샘플", "name": "합성A", "code": "900001", "quad": "PASS_PROVEN", "floor_score": 80}]

    # Non-canonical FALLBACK_SAMPLE must not create canonical summary/latest CSVs
    j_path, csv_path, cand_path = export_fn(sample_rec, str(out_dir), run_mode="FALLBACK_SAMPLE")
    assert Path(csv_path).name == "even_if_not_sample.csv"
    assert Path(cand_path).name == "even_if_not_candidates_sample.csv"
    assert not (out_dir / "even_if_not_summary.csv").exists()
    assert not (out_dir / "even_if_not_latest.csv").exists()

    # Canonical AUTO_PIPELINE writes canonical summary/latest/candidates + as_of + manifest
    j2, csv2, cand2 = export_fn(sample_rec, str(out_dir), run_mode="AUTO_PIPELINE")
    assert Path(csv2).name == "even_if_not_summary.csv"
    assert (out_dir / "even_if_not_latest.csv").exists()
    df = pd.read_csv(csv2, encoding="utf-8-sig")
    assert "as_of" in df.columns and len(str(df.loc[0, "as_of"])) == 10
    mf = json.loads((tmp_path / "pipeline_manifest.json").read_text(encoding="utf-8"))
    assert mf["stages"]["21_even_if_not"]["run_mode"] == "AUTO_PIPELINE"


def test_nb22_export_run_mode_isolation(tmp_path):
    extra = {
        "_dt_22": datetime.datetime,
        "_KST_22": datetime.timezone(datetime.timedelta(hours=9)),
        "HIST_START_YEAR": 2017,
    }
    ns = _exec_nb_funcs(
        "colab_10y_promise_vs_action.ipynb",
        {"_kst_today_str", "_update_pipeline_manifest_22", "export_promise_outputs"},
        extra_ns=extra,
    )
    export_fn = ns["export_promise_outputs"]
    out_dir = tmp_path / "promise_vs_action"
    sample_rec = [{"group": "샘플", "name": "합성A", "code": "900001", "grade": "WALK_THE_TALK", "price_track": {"ret_pct": 12.0, "mdd_pct": -15.0}}]

    j_path, csv_path = export_fn(sample_rec, str(out_dir), run_mode="FALLBACK_SAMPLE")
    assert Path(csv_path).name == "promise_vs_action_sample.csv"
    assert not (out_dir / "promise_vs_action_summary.csv").exists()

    j2, csv2 = export_fn(sample_rec, str(out_dir), run_mode="AUTO_PIPELINE")
    assert Path(csv2).name == "promise_vs_action_summary.csv"
    assert (out_dir / "promise_vs_action_latest.csv").exists()
    df = pd.read_csv(csv2, encoding="utf-8-sig")
    assert "as_of" in df.columns and len(str(df.loc[0, "as_of"])) == 10
    mf = json.loads((tmp_path / "pipeline_manifest.json").read_text(encoding="utf-8"))
    assert mf["stages"]["22_promise_vs_action"]["run_mode"] == "AUTO_PIPELINE"
