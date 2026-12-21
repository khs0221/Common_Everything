#!/usr/bin/env python3
"""Static analysis (pyflakes), metadata hygiene, and PII gate for dividend-backtest notebooks."""
import argparse
import glob
import json
import os
import re
import sys
from pyflakes import api as pyflakes_api
from pyflakes import reporter as pyflakes_reporter

PII_PATTERNS = {
    "api_or_bot_token": re.compile(
        r"(AIza[0-9A-Za-z\-_]{35}|ghp_[0-9A-Za-z]{36}|gho_[0-9A-Za-z]{36}"
        r"|github_pat_[0-9A-Za-z_]{20,}|sk-proj-[0-9A-Za-z\-_]{20,}|sk-ant-[0-9A-Za-z\-_]{20,}"
        r"|sk-[0-9A-Za-z]{20,}|\b\d{8,10}:[A-Za-z0-9_-]{35}\b)"
    ),
    "opendart_hex_key": re.compile(
        r"(?i)(?:dart[_-]?api[_-]?key|crtfc[_-]?key|opendart[_-]?key)\s*[:=]\s*['\"][0-9a-f]{40}['\"]"
    ),
    "google_drive_or_sheet_url": re.compile(
        r"(docs\.google\.com/spreadsheets/d/[A-Za-z0-9_-]{20,}"
        r"|drive\.google\.com/(?:file/d|drive/folders)/[A-Za-z0-9_-]{20,})"
    ),
    "raw_drive_or_sheet_id": re.compile(
        r"(?i)(?:sheet|spreadsheet|drive|folder|file)[_-]?id\s*[:=]\s*['\"](?=[A-Za-z0-9_-]*[A-Za-z])(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{25,60}['\"]"
    ),
    "family_or_account_info": re.compile(r"(가족계좌|실계좌|계좌번호|\d{3}-\d{2,4}-\d{4,6})"),
    "personal_asset_krw": re.compile(
        r"(?:총\s*평가자산|보유\s*평가액|실제\s*자산|실제\s*투자금|내\s*평가액|내\s*보유자산|실계좌\s*잔고|개인\s*평가액|보유\s*원금|실보유액)\s*[:：]?\s*[\d,\.]+\s*(?:억|만\s*원|원)"
    ),
    "colab_user_metadata": re.compile(r'("displayName"|"userId"|"executionInfo")'),
    "private_or_anon_link": re.compile(r"([a-z0-9-]+\.pages\.dev|survival-log|stock-tracker)", re.I),
}

TEST_TEXT_EXTS = (".py", ".json", ".csv", ".md")


class CollectingReporter(pyflakes_reporter.Reporter):
    def __init__(self, strict_flakes: bool = False):
        self.errors = []
        self.strict_flakes = strict_flakes

    def unexpectedError(self, filename, msg):
        self.errors.append(f"{filename}: {msg}")

    def syntaxError(self, filename, msg, lineno, offset, text):
        self.errors.append(f"{filename}:{lineno}: SyntaxError: {msg}")

    def flake(self, message):
        msg_str = str(message)
        if self.strict_flakes or "undefined name" in msg_str or "referenced before assignment" in msg_str:
            self.errors.append(msg_str)


def _cell_source_text(cell: dict) -> str:
    src = cell.get("source", [])
    if isinstance(src, str):
        return src
    return "".join(src)


def extract_code(nb: dict) -> str:
    lines = []
    for idx, cell in enumerate(nb.get("cells", [])):
        if cell.get("cell_type") != "code":
            continue
        lines.append(f"# === CELL {idx} ===")
        src = cell.get("source", [])
        if isinstance(src, str):
            src = src.splitlines(True)
        for line in src:
            st = line.lstrip()
            if st.startswith("!") or st.startswith("%"):
                lines.append("# [MAGIC] " + line.rstrip("\n"))
            else:
                lines.append(line.rstrip("\n"))
        lines.append("")
    return "\n".join(lines) + "\n"


def check_notebook(nb_path: str, rel: str, strict_flakes: bool = False) -> list[str]:
    errors = []
    with open(nb_path, "r", encoding="utf-8-sig") as f:
        nb = json.load(f)

    # 1. Static analysis on code cells
    code = extract_code(nb)
    rep = CollectingReporter(strict_flakes=strict_flakes)
    pyflakes_api.check(code, rel, reporter=rep)
    errors.extend(rep.errors)

    # 2. Structural metadata & output hygiene checks
    top_md = nb.get("metadata", {})
    top_md_str = json.dumps(top_md, ensure_ascii=False)
    for key in ("displayName", "userId", "executionInfo"):
        if f'"{key}"' in top_md_str:
            errors.append(f"{rel}: Notebook metadata contains forbidden key [{key}]")

    for idx, cell in enumerate(nb.get("cells", [])):
        cell_type = cell.get("cell_type", "")
        cell_md = cell.get("metadata", {})
        if isinstance(cell_md, dict) and "executionInfo" in cell_md:
            errors.append(f"{rel}: Cell {idx} contains metadata.executionInfo (strip before commit)")
        cell_md_str = json.dumps(cell_md, ensure_ascii=False)
        for key in ("displayName", "userId"):
            if f'"{key}"' in cell_md_str:
                errors.append(f"{rel}: Cell {idx} metadata contains forbidden key [{key}]")

        if cell_type == "code" and cell.get("outputs"):
            errors.append(f"{rel}: Cell {idx} has non-empty outputs ({len(cell['outputs'])} items; clear outputs before commit)")

        # Scan both code and markdown cell text for PII / forbidden links
        cell_text = _cell_source_text(cell)
        for pname, pat in PII_PATTERNS.items():
            if pname == "colab_user_metadata":
                continue
            for m in pat.finditer(cell_text):
                errors.append(f"{rel}: Cell {idx} ({cell_type}) PII/Link match [{pname}]: {m.group(0)[:50]}")

    return errors


def check_test_files(repo_root: str) -> tuple[int, list[str]]:
    errors = []
    tests_dir = os.path.join(repo_root, "dividend-backtest", "tests")
    if not os.path.isdir(tests_dir):
        return 0, errors

    scanned = 0
    for root, _, files in os.walk(tests_dir):
        for fname in sorted(files):
            if not fname.endswith(TEST_TEXT_EXTS):
                continue
            fpath = os.path.join(root, fname)
            rel = os.path.relpath(fpath, repo_root)
            scanned += 1
            with open(fpath, "r", encoding="utf-8-sig") as f:
                text = f.read()
            for pname, pat in PII_PATTERNS.items():
                if pname == "colab_user_metadata":
                    continue
                for m in pat.finditer(text):
                    errors.append(f"{rel}: Test file PII/Link match [{pname}]: {m.group(0)[:50]}")
    return scanned, errors


def check_doc_files(repo_root: str) -> tuple[int, list[str]]:
    errors = []
    doc_paths = []
    readme_path = os.path.join(repo_root, "dividend-backtest", "README.md")
    if os.path.isfile(readme_path):
        doc_paths.append(readme_path)
    docs_dir = os.path.join(repo_root, "dividend-backtest", "docs")
    if os.path.isdir(docs_dir):
        doc_paths.extend(sorted(glob.glob(os.path.join(docs_dir, "**", "*.md"), recursive=True)))

    for fpath in doc_paths:
        rel = os.path.relpath(fpath, repo_root)
        with open(fpath, "r", encoding="utf-8-sig") as f:
            text = f.read()
        for pname, pat in PII_PATTERNS.items():
            if pname == "colab_user_metadata":
                continue
            for m in pat.finditer(text):
                errors.append(f"{rel}: Doc file PII/Link match [{pname}]: {m.group(0)[:50]}")
    return len(doc_paths), errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Lint, metadata hygiene, and PII gate for dividend-backtest.")
    parser.add_argument(
        "--strict-flakes",
        action="store_true",
        help="Fail on all pyflakes warnings (unused imports/variables, redefinitions, etc.).",
    )
    args = parser.parse_args()

    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    nbs = sorted(
        glob.glob(os.path.join(repo_root, "dividend-backtest", "notebooks", "**", "*.ipynb"), recursive=True)
    )
    if not nbs:
        print("No notebooks found.")
        return 1

    all_errors = []
    for nb_path in nbs:
        rel = os.path.relpath(nb_path, repo_root)
        all_errors.extend(check_notebook(nb_path, rel, strict_flakes=args.strict_flakes))

    test_count, test_errors = check_test_files(repo_root)
    all_errors.extend(test_errors)

    doc_count, doc_errors = check_doc_files(repo_root)
    all_errors.extend(doc_errors)

    if all_errors:
        print("[FAIL] Notebook lint / PII / metadata check failed:")
        for e in all_errors:
            print("  -", e)
        return 1

    mode_lbl = "strict-flakes" if args.strict_flakes else "standard"
    print(
        f"[PASS] Checked {len(nbs)} notebooks + {test_count} test files + {doc_count} docs ({mode_lbl}): "
        f"0 undefined names, 0 syntax errors, 0 executionInfo/outputs, 0 PII/link matches."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
