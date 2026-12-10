"""Inline JS syntax and script-escape safety tests for 04 and 05 mobile HTML reports."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
NB_04_PATH = REPO_ROOT / "dividend-backtest" / "notebooks" / "colab_screener.ipynb"
NB_05_PATH = REPO_ROOT / "dividend-backtest" / "notebooks" / "colab_qualitative_ai_monitor.ipynb"


def _safe_json_for_script(obj) -> str:
    return (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _node_check_js(js_code: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    proc = subprocess.run(
        [node, "--input-type=commonjs", "-c"],
        input=js_code,
        text=True,
        capture_output=True,
    )
    assert proc.returncode == 0, f"JS syntax error:\n{proc.stderr}"


def test_safe_json_for_script_blocks_script_breakout():
    evil = {"note": "</script><img src=x onerror=alert(1)>", "comment": "<!--x-->", "sep": "a\u2028b\u2029c"}
    encoded = _safe_json_for_script(evil)
    assert "</script>" not in encoded.lower()
    assert "<!--" not in encoded
    assert "\u2028" not in encoded
    assert "\u2029" not in encoded
    assert json.loads(encoded) == evil
    _node_check_js(f"const DATA = ({encoded});\n")


def test_nb04_and_nb05_embedded_script_syntax():
    for nb_path in (NB_04_PATH, NB_05_PATH):
        nb = json.loads(nb_path.read_text(encoding="utf-8-sig"))
        full_src = "\n".join(
            "".join(c.get("source", [])) if isinstance(c.get("source"), list) else str(c.get("source", ""))
            for c in nb.get("cells", [])
            if c.get("cell_type") == "code"
        )
        assert "<script>" in full_src, f"No <script> block found in {nb_path.name}"
        for m in re.finditer(r"<script>\s*(.*?)\s*</script>", full_src, re.S):
            body = m.group(1)
            sanitized = re.sub(r"__[A-Z0-9_]+__", "({})", body)
            if "{" in sanitized and ("const " in sanitized or "function " in sanitized):
                if re.search(r"\{[a-zA-Z_][a-zA-Z0-9_]*\}", sanitized):
                    continue
                _node_check_js(sanitized)
