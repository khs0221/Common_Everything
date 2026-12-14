#!/usr/bin/env python3
"""Repo-wide PII & secret leak gate.

Scans tracked/workspace text and notebook files (including notebook cell outputs,
attachments, and metadata) for personal emails, Korean mobile numbers, Google
Drive/Docs private URLs, API keys/tokens, and local absolute paths containing
real usernames. Always masks matched values in stdout/stderr output.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCAN_EXTENSIONS = frozenset({".py", ".md", ".json", ".yml", ".yaml", ".js", ".html", ".ipynb"})
SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"})

DEFAULT_ALLOWLIST_PATH = Path(__file__).resolve().parent / "pii_allowlist.json"

EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+\-])([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})(?![A-Za-z0-9.\-])")
KR_MOBILE_RE = re.compile(r"(?<!\d)(01[016789][-\s.]?\d{3,4}[-\s.]?\d{4})(?!\d)")
GDRIVE_URL_RE = re.compile(
    r"(drive\.google\.com/(?:file/d|drive/folders)/[A-Za-z0-9_-]{15,}"
    r"|docs\.google\.com/(?:document|spreadsheets|presentation)/d/[A-Za-z0-9_-]{15,})",
    re.IGNORECASE,
)
API_KEY_OR_TOKEN_RE = re.compile(
    r"(AIza[0-9A-Za-z\-_]{35}"
    r"|ghp_[0-9A-Za-z]{36}"
    r"|gh[ousr]_[0-9A-Za-z]{36}"
    r"|github_pat_[0-9A-Za-z_]{20,}"
    r"|sk-proj-[0-9A-Za-z\-_]{20,}"
    r"|sk-ant-[0-9A-Za-z\-_]{20,}"
    r"|sk-[0-9A-Za-z]{20,}"
    r"|\b\d{8,10}:[A-Za-z0-9_-]{35}\b"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?i:(?:dart[_-]?api[_-]?key|crtfc[_-]?key|opendart[_-]?key))\s*[:=]\s*['\"]?[0-9a-fA-F]{40}['\"]?(?![0-9a-fA-F]))"
)
LOCAL_ABS_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\{1,2}Users\\{1,2}|/(?:Users|home)/)([^/\\\s\"'`<>|()\[\]]+)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Finding:
    file_path: str
    location: str
    rule: str
    masked_value: str


def mask_secret(value: str) -> str:
    """Mask sensitive matches so CI logs never echo raw secrets or PII."""
    text = (value or "").strip()
    if len(text) <= 8:
        return f"<redacted len={len(text)}>"
    return f"{text[:4]}...{text[-2:]} (len={len(text)})"


def load_allowlist(path: Path | None = None) -> dict[str, Any]:
    target = path or DEFAULT_ALLOWLIST_PATH
    if not target.exists():
        return {
            "allowed_email_domains": [],
            "allowed_path_usernames": [],
            "allowed_local_path_globs": [],
            "allowed_local_path_line_patterns": [],
        }
    with target.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Allowlist must be a JSON object: {target}")
    local_globs = data.get("allowed_local_path_globs")
    if local_globs is None:
        local_globs = data.get("allowed_path_globs") or []
    local_line_pats = data.get("allowed_local_path_line_patterns")
    if local_line_pats is None:
        local_line_pats = data.get("allowed_line_patterns") or []
    return {
        "allowed_email_domains": [str(x).lower() for x in data.get("allowed_email_domains") or []],
        "allowed_path_usernames": [str(x).lower() for x in data.get("allowed_path_usernames") or []],
        "allowed_local_path_globs": [str(x) for x in local_globs],
        "allowed_local_path_line_patterns": [re.compile(str(x)) for x in local_line_pats],
    }


def _is_local_path_glob_allowlisted(rel_path: str, allowlist: dict[str, Any]) -> bool:
    posix = rel_path.replace("\\", "/")
    return any(fnmatch.fnmatch(posix, pat) for pat in allowlist.get("allowed_local_path_globs", []))


def _is_local_path_line_allowlisted(line: str, allowlist: dict[str, Any]) -> bool:
    return any(pat.search(line) for pat in allowlist.get("allowed_local_path_line_patterns", []))


def scan_text(
    text: str,
    rel_path: str,
    allowlist: dict[str, Any],
    location_prefix: str = "L",
) -> list[Finding]:
    """Scan a decoded text block line-by-line and return masked PII/secret findings.

    Note: api_key_or_token is NEVER exempted by path globs or line patterns.
    """
    findings: list[Finding] = []
    allowed_domains = set(allowlist.get("allowed_email_domains") or [])
    allowed_usernames = set(allowlist.get("allowed_path_usernames") or [])
    skip_local_path_for_file = _is_local_path_glob_allowlisted(rel_path, allowlist)

    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        loc = f"{location_prefix}{lineno}"

        # 1. API keys & tokens (NEVER bypassed by allowlist globs or line patterns)
        for m in API_KEY_OR_TOKEN_RE.finditer(line):
            findings.append(Finding(rel_path, loc, "api_key_or_token", mask_secret(m.group(0))))

        # 2. Personal email
        for m in EMAIL_RE.finditer(line):
            email = m.group(1)
            domain = email.rsplit("@", 1)[-1].lower()
            if domain in allowed_domains or any(domain.endswith(f".{d}") for d in allowed_domains):
                continue
            findings.append(Finding(rel_path, loc, "personal_email", mask_secret(email)))

        # 3. Korean mobile phone
        for m in KR_MOBILE_RE.finditer(line):
            findings.append(Finding(rel_path, loc, "kr_mobile_phone", mask_secret(m.group(1))))

        # 4. Google Drive / Docs private URL
        for m in GDRIVE_URL_RE.finditer(line):
            findings.append(Finding(rel_path, loc, "google_drive_url", mask_secret(m.group(1))))

        # 5. Local absolute path with non-dummy username
        if skip_local_path_for_file or _is_local_path_line_allowlisted(line, allowlist):
            continue
        for m in LOCAL_ABS_PATH_RE.finditer(line):
            username = m.group(1).strip()
            if username.lower() in allowed_usernames:
                continue
            findings.append(Finding(rel_path, loc, "local_abs_path", mask_secret(m.group(0))))

    return findings


def _coerce_notebook_payload(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(str(x) for x in value)
    return ""


def _extract_output_texts(output: Any) -> list[str]:
    if not isinstance(output, dict):
        return []
    chunks: list[str] = []
    for key in ("text", "traceback", "evalue"):
        val = output.get(key)
        if key == "traceback" and isinstance(val, list):
            joined = "\n".join(str(x) for x in val)
        else:
            joined = _coerce_notebook_payload(val)
        if joined:
            chunks.append(joined)
    data = output.get("data")
    if isinstance(data, dict):
        for v in data.values():
            payload = _coerce_notebook_payload(v)
            if payload:
                chunks.append(payload)
    return chunks


def scan_notebook_file(path: Path, rel_path: str, allowlist: dict[str, Any]) -> list[Finding]:
    """Parse .ipynb JSON and scan cell sources, outputs, attachments, and metadata."""
    findings: list[Finding] = []
    raw_text = path.read_text(encoding="utf-8-sig", errors="replace")
    try:
        nb = json.loads(raw_text)
    except json.JSONDecodeError:
        return scan_text(raw_text, rel_path, allowlist, location_prefix="L")

    if not isinstance(nb, dict):
        return scan_text(raw_text, rel_path, allowlist, location_prefix="L")

    top_meta = nb.get("metadata")
    if top_meta:
        meta_str = json.dumps(top_meta, ensure_ascii=False, indent=2)
        findings.extend(scan_text(meta_str, rel_path, allowlist, location_prefix="metadata:L"))

    for idx, cell in enumerate(nb.get("cells") or []):
        if not isinstance(cell, dict):
            continue
        cell_text = _coerce_notebook_payload(cell.get("source", []))
        if cell_text:
            findings.extend(scan_text(cell_text, rel_path, allowlist, location_prefix=f"cell[{idx}]:L"))

        cell_meta = cell.get("metadata")
        if cell_meta:
            cmeta_str = json.dumps(cell_meta, ensure_ascii=False, indent=2)
            findings.extend(scan_text(cmeta_str, rel_path, allowlist, location_prefix=f"cell[{idx}].metadata:L"))

        for out_idx, output in enumerate(cell.get("outputs") or []):
            for chunk in _extract_output_texts(output):
                findings.extend(
                    scan_text(chunk, rel_path, allowlist, location_prefix=f"cell[{idx}].output[{out_idx}]:L")
                )

        attachments = cell.get("attachments")
        if attachments:
            att_str = json.dumps(attachments, ensure_ascii=False, indent=2)
            findings.extend(scan_text(att_str, rel_path, allowlist, location_prefix=f"cell[{idx}].attachments:L"))

    return findings


def scan_file(path: Path, root: Path, allowlist: dict[str, Any]) -> list[Finding]:
    rel_path = path.relative_to(root).as_posix()
    if path.suffix.lower() == ".ipynb":
        return scan_notebook_file(path, rel_path, allowlist)
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return scan_text(text, rel_path, allowlist, location_prefix="L")


def iter_target_files(root: Path) -> list[Path]:
    targets: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            if fpath.suffix.lower() in SCAN_EXTENSIONS:
                targets.append(fpath)
    return targets


def scan_repository(root: Path, allowlist_path: Path | None = None) -> tuple[int, list[Finding]]:
    allowlist = load_allowlist(allowlist_path)
    files = iter_target_files(root)
    all_findings: list[Finding] = []
    for fpath in files:
        all_findings.extend(scan_file(fpath, root, allowlist))
    return len(files), all_findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Repo-wide PII & secret leak gate")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Repository root directory to scan",
    )
    parser.add_argument(
        "--allowlist",
        type=Path,
        default=DEFAULT_ALLOWLIST_PATH,
        help="Path to pii_allowlist.json",
    )
    args = parser.parse_args(argv)

    scanned_count, findings = scan_repository(args.root.resolve(), args.allowlist)
    if findings:
        print(
            f"[FAIL] PII/secret gate found {len(findings)} issue(s) across {scanned_count} scanned file(s):",
            file=sys.stderr,
        )
        for f in findings:
            print(f"  - {f.file_path}:{f.location} [{f.rule}] {f.masked_value}", file=sys.stderr)
        return 1

    print(f"[PASS] PII/secret gate: {scanned_count} file(s) scanned, 0 findings.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
