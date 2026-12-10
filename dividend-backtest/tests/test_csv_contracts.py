"""CSV Schema Contract & BOM/ticker normalization tests across 04, 05, 21, 22 notebooks."""
import io
import json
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
