#!/usr/bin/env python3
"""Static analysis (pyflakes) & PII gate for dividend-backtest notebooks."""
import glob
import json
import os
import re
import sys
from pyflakes import api as pyflakes_api
from pyflakes import reporter as pyflakes_reporter

PII_PATTERNS = {
    "api_or_bot_token": re.compile(
        r"(AIza[0-9A-Za-z\-_]{35}|ghp_[0-9A-Za-z]{36}|sk-[0-9A-Za-z]{20,}|\b\d{8,10}:[A-Za-z0-9_-]{35}\b)"
    ),
    "google_drive_or_sheet_id": re.compile(
        r"(docs\.google\.com/spreadsheets/d/[A-Za-z0-9_-]{20,}|drive\.google\.com/(?:file/d|drive/folders)/[A-Za-z0-9_-]{20,})"
    ),
    "family_or_account_info": re.compile(r"(가족계좌|실계좌|계좌번호|\d{3}-\d{2,4}-\d{4,6})"),
    "personal_asset_krw": re.compile(r"(총\s*평가자산|보유\s*평가액|실제\s*자산)\s*[:：]?\s*[\d,\.]+\s*(억|만\s*원|원)"),
}


class CollectingReporter(pyflakes_reporter.Reporter):
    def __init__(self):
        self.errors = []

    def unexpectedError(self, filename, msg):
        self.errors.append(f"{filename}: {msg}")

    def syntaxError(self, filename, msg, lineno, offset, text):
        self.errors.append(f"{filename}:{lineno}: SyntaxError: {msg}")

    def flake(self, message):
        msg_str = str(message)
        if "undefined name" in msg_str or "referenced before assignment" in msg_str:
            self.errors.append(msg_str)


def extract_code(nb_path: str) -> str:
    with open(nb_path, "r", encoding="utf-8") as f:
        nb = json.load(f)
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


def main() -> int:
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    nbs = sorted(glob.glob(os.path.join(repo_root, "dividend-backtest", "notebooks", "*.ipynb")))
    if not nbs:
        print("No notebooks found.")
        return 1

    all_errors = []
    for nb_path in nbs:
        rel = os.path.relpath(nb_path, repo_root)
        code = extract_code(nb_path)
        rep = CollectingReporter()
        pyflakes_api.check(code, rel, reporter=rep)
        all_errors.extend(rep.errors)

        for pname, pat in PII_PATTERNS.items():
            for m in pat.finditer(code):
                if "11111" in m.group(0):
                    continue
                all_errors.append(f"{rel}: PII match [{pname}]: {m.group(0)[:40]}")

    if all_errors:
        print("[FAIL] Notebook lint / PII check failed:")
        for e in all_errors:
            print("  -", e)
        return 1

    print(f"[PASS] Checked {len(nbs)} notebooks: 0 undefined names, 0 syntax errors, 0 PII matches.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
