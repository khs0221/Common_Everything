"""Unit tests for ISA return-type classification and DART tax-free (감액배당) body detection."""
import ast
import io
import json
import re
import threading
import zipfile
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
NB_PATH = REPO_ROOT / "dividend-backtest" / "notebooks" / "colab_screener.ipynb"


def _load_screener_symbols(names: set[str], extra_ns: dict | None = None) -> dict:
    nb = json.loads(NB_PATH.read_text(encoding="utf-8-sig"))
    ns = {"re": re, "io": io, "json": json, "zipfile": zipfile, "pd": pd, "Path": Path}
    if extra_ns:
        ns.update(extra_ns)
    found = set()
    for cell in nb.get("cells", []):
        if cell.get("cell_type") != "code":
            continue
        src = "".join(cell.get("source", []))
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in names:
                mod = ast.Module(body=[node], type_ignores=[])
                exec(compile(mod, f"<colab_screener:{node.name}>", "exec"), ns)
                found.add(node.name)
            elif isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id in names:
                        mod = ast.Module(body=[node], type_ignores=[])
                        exec(compile(mod, f"<colab_screener:{tgt.id}>", "exec"), ns)
                        found.add(tgt.id)
    missing = names - found
    assert not missing, f"Missing symbols in colab_screener.ipynb: {missing}"
    return ns


def _make_zip_bytes(xml_text: str, filename: str = "doc.xml") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(filename, xml_text.encode("utf-8"))
    return buf.getvalue()


def test_classify_return_type_cases():
    ns = _load_screener_symbols({"classify_return_type"})
    fn = ns["classify_return_type"]

    # 순수 현금배당 중심 (생산적금융 ISA 우선)
    assert fn(0.064, 0.0018, 0.0658) == "배당중심"
    assert fn(0.063, 0.0, 0.063) == "배당중심"
    # 배당 + 자사주 소각 병행형
    assert fn(0.036, 0.017, 0.053) == "병행형"
    assert fn(0.030, 0.022, 0.052) == "병행형"
    # 소각 비중 60% 이상 또는 총환원형 트랙
    assert fn(0.010, 0.040, 0.050) == "소각중심"
    assert fn(0.0, 0.055, 0.055, is_tr_track=True) == "소각중심"
    assert fn(None, 0.03, 0.03) == "소각중심"


def test_extract_taxfree_hit_from_zip():
    ns = _load_screener_symbols({"_TAXFREE_DIV_BODY_RE", "_extract_taxfree_hit_from_zip"})
    fn = ns["_extract_taxfree_hit_from_zip"]

    hit_xml = "<doc><p>제3호 의안: 자본준비금 감액 및 이익잉여금 전입의 건 (비과세 배당 재원)</p></doc>"
    miss_xml = "<doc><p>제1호 의안: 현금배당 결의의 건 (주당 1,000원, 이익잉여금 재원)</p></doc>"
    assert fn(_make_zip_bytes(hit_xml)) is True
    assert fn(_make_zip_bytes(miss_xml)) is False
    assert fn(b"not-a-zip") is False


def test_fetch_dart_taxfree_div_check_title_and_body(tmp_path):
    class _FakeResp:
        def __init__(self, status_code: int, content: bytes):
            self.status_code = status_code
            self.content = content

    class _FakeSess:
        def __init__(self, xml_text: str):
            self.xml_text = xml_text
            self.calls = 0

        def get(self, url, params=None, timeout=20):
            self.calls += 1
            return _FakeResp(200, _make_zip_bytes(self.xml_text))

    sess_hit = _FakeSess("<doc>본 배당은 자본준비금 감소로 인한 감액배당(비과세)입니다.</doc>")
    extra = {
        "CACHE_DIR": tmp_path,
        "DART_LOCK": threading.Lock(),
        "DART_CALLS": {"count": 0, "cache_hits": 0, "limit_hit": False},
        "DART_BASE": "https://opendart.fss.or.kr/api",
        "DART_API_KEY": "DUMMY_KEY",
        "_weekly_cache_bucket": lambda: "2026W52",
        "_get_http_session": lambda: sess_hit,
    }
    ns = _load_screener_symbols(
        {"_TAXFREE_DIV_BODY_RE", "_extract_taxfree_hit_from_zip", "fetch_dart_taxfree_div_check"},
        extra_ns=extra,
    )
    fn = ns["fetch_dart_taxfree_div_check"]

    # 1) 제목에서 이미 감지된 경우 HTTP 호출 0회
    res_title = fn("00123456", {"taxfree_div_date": "20260310", "taxfree_div_nm": "자본준비금 감액 결정"})
    assert res_title["status"] == "감액(비과세)"
    assert sess_hit.calls == 0

    # 2) 본문에서 감액배당 감지 + 캐시 저장 후 재호출 시 캐시 적중
    ev_body = {"taxfree_div_date": "", "taxfree_check_rcepts": [("20260315000001", "20260315", "현금·현물배당결정")]}
    res_body = fn("00123456", ev_body)
    assert res_body["status"] == "감액(비과세)"
    assert sess_hit.calls == 1
    res_cached = fn("00123456", ev_body)
    assert res_cached["status"] == "감액(비과세)"
    assert sess_hit.calls == 1

    # 3) 본문에 감액배당 근거가 없으면 일반(과세)
    sess_norm = _FakeSess("<doc>정기 현금배당 주당 500원 결의</doc>")
    ns["_get_http_session"] = lambda: sess_norm
    res_norm = fn("00999999", ev_body)
    assert res_norm["status"] == "일반(과세)"
    assert sess_norm.calls == 1


def test_sync_screener_into_master_dashboard_preserves_other_tabs(tmp_path: Path):
    import sys
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import build_master_reports as bmr

    raw_dir = tmp_path / "raw"
    out_dir = tmp_path / "out"
    raw_dir.mkdir()
    (raw_dir / "screener_mobile_latest.html").write_text("<html><body>OLD SCREENER</body></html>", encoding="utf-8")
    pb_fname = bmr.OPERATIONAL_SPECS[0].filenames[0]
    (raw_dir / pb_fname).write_text("<html><body><!-- Card 1 -->PLAYBOOK KEEP</body></html>", encoding="utf-8")
    bmr.build_both_master_reports(search_dirs=[raw_dir], output_dir=out_dir, built_at="2026-12-23 12:00 KST")

    master_file = out_dir / "01_실전_통합_대시보드.html"
    assert master_file.exists()

    ns = _load_screener_symbols({"sync_screener_into_master_dashboard"})
    sync_fn = ns["sync_screener_into_master_dashboard"]

    new_html = "<html><body>NEW SCREENER </script> 순소각률 배당과세</body></html>"
    updated = sync_fn(
        [master_file, tmp_path / "nonexistent_dashboard.html"],
        new_html,
        built_at_str="2026-12-26 00:15 KST",
    )
    assert updated == [str(master_file)]

    res_html = master_file.read_text(encoding="utf-8")
    assert "<span>생성: 2026-12-26 00:15 KST</span>" in res_html
    m = re.search(r'<script id="REPORT_PAYLOADS" type="application/json">(.*?)</script>', res_html, re.S)
    assert m is not None
    payloads = json.loads(m.group(1))
    assert payloads["screener"] == new_html
    assert "PLAYBOOK KEEP" in payloads["playbook"]
