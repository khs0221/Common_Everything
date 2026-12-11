"""핵심 노트북(04·05·21·22) 내부 정의 함수 호출 시 미정의 키워드 인자 사용을 막는 AST 회귀 테스트."""
import ast
import json
from pathlib import Path

import pytest

NB_DIR = Path(__file__).resolve().parents[1] / "notebooks"
CORE = [
    "colab_screener.ipynb",
    "colab_qualitative_ai_monitor.ipynb",
    "colab_even_if_not_screener.ipynb",
    "colab_10y_promise_vs_action.ipynb",
]


def _code(nb: dict) -> str:
    out = []
    for cell in nb.get("cells", []):
        if cell.get("cell_type") != "code":
            continue
        src = cell.get("source", [])
        if isinstance(src, str):
            src = src.splitlines(True)
        for line in src:
            st = line.lstrip()
            out.append("# [MAGIC]" if st.startswith(("!", "%")) else line.rstrip("\n"))
        out.append("")
    return "\n".join(out)


def find_kwarg_mismatches(code: str):
    """노트북 내 def로 정의된 함수(이름이 한 번만 정의된 것)에 대해 시그니처에 없는 kwarg 호출을 찾는다."""
    tree = ast.parse(code)
    sigs, dup = {}, set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if n.name in sigs:
                dup.add(n.name)
            a = n.args
            names = {x.arg for x in a.args + a.kwonlyargs + a.posonlyargs}
            sigs[n.name] = (names, a.kwarg is not None)
    bad = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            f = n.func.id
            if f in sigs and f not in dup:
                names, has_kw = sigs[f]
                if has_kw:
                    continue
                for kw in n.keywords:
                    if kw.arg is not None and kw.arg not in names:
                        bad.append((f, kw.arg, n.lineno))
    return bad


def test_detector_catches_known_bug():
    code = "def _safe_json_for_script(obj):\n    return obj\n_safe_json_for_script({}, ensure_ascii=False)\n"
    assert find_kwarg_mismatches(code) == [("_safe_json_for_script", "ensure_ascii", 3)]


@pytest.mark.parametrize("fname", CORE)
def test_no_undefined_kwargs_in_core_notebooks(fname):
    nb = json.loads((NB_DIR / fname).read_text(encoding="utf-8"))
    assert find_kwarg_mismatches(_code(nb)) == []
