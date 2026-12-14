#!/usr/bin/env python3
"""Unit tests for scripts/check_pii_secrets.py."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_pii_secrets as gate  # noqa: E402


def _default_allowlist() -> dict:
    return gate.load_allowlist(SCRIPTS_DIR / "pii_allowlist.json")


def test_detects_personal_email_and_respects_allowlist() -> None:
    al = _default_allowlist()
    bad_email = "realperson" + "@" + "gmail.com"
    ok_noreply = "328919994+khs0221" + "@" + "users.noreply.github.com"
    ok_rfc = "demo" + "@" + "example.com"

    findings = gate.scan_text(f"contact: {bad_email}\n{ok_noreply}\n{ok_rfc}\n", "sample.md", al)
    assert len(findings) == 1
    assert findings[0].rule == "personal_email"
    assert bad_email not in findings[0].masked_value


def test_detects_kr_mobile_phone() -> None:
    al = _default_allowlist()
    fake_phone = "010-" + "9876-" + "5432"
    findings = gate.scan_text(f"phone={fake_phone}\n", "note.md", al)
    assert len(findings) == 1
    assert findings[0].rule == "kr_mobile_phone"
    assert fake_phone not in findings[0].masked_value


def test_detects_google_drive_url_but_allows_colab_github_url() -> None:
    al = _default_allowlist()
    bad_drive = "https://drive.google.com/file/d/" + "AbCdEfGhIjKlMnOpQrSt12345" + "/view"
    bad_sheet = "https://docs.google.com/spreadsheets/d/" + "XyZ1234567890AbCdEfGhIjK" + "/edit"
    ok_colab = "https://colab.research.google.com/github/khs0221/Common_Everything/blob/main/demo.ipynb"

    findings = gate.scan_text(f"{bad_drive}\n{bad_sheet}\n{ok_colab}\n", "README.md", al)
    assert [f.rule for f in findings] == ["google_drive_url", "google_drive_url"]


def test_detects_all_api_keys_and_tokens_and_masks_output(tmp_path: Path, capsys) -> None:
    al = _default_allowlist()
    fake_google = "AIza" + "A" * 35
    fake_ghp = "ghp_" + "B" * 36
    fake_sk = "sk-proj-" + "C" * 24
    fake_ant = "sk-ant-" + "D" * 24
    fake_tg = "123456789:" + "E" * 35
    fake_priv = "-----BEGIN " + "RSA PRIVATE KEY-----"
    fake_dart_unquoted = "DART_API_KEY=" + "a1b2c3d4" * 5

    target = tmp_path / "leak.py"
    target.write_text(
        "\n".join([fake_google, fake_ghp, fake_sk, fake_ant, fake_tg, fake_priv, fake_dart_unquoted]) + "\n",
        encoding="utf-8",
    )

    findings = gate.scan_file(target, tmp_path, al)
    assert len(findings) == 7
    assert all(f.rule == "api_key_or_token" for f in findings)

    rc = gate.main(["--root", str(tmp_path), "--allowlist", str(SCRIPTS_DIR / "pii_allowlist.json")])
    assert rc == 1
    captured = capsys.readouterr()
    assert "api_key_or_token" in captured.err
    # Raw secrets (including private key header) MUST NEVER be echoed to stdout or stderr
    for secret in (fake_google, fake_ghp, fake_sk, fake_ant, fake_tg, fake_priv, "a1b2c3d4" * 5):
        assert secret not in captured.err
        assert secret not in captured.out


def test_api_key_never_bypassed_by_local_path_allowlist() -> None:
    al = _default_allowlist()
    fake_google = "AIza" + "Z" * 35
    # Even inside an allowlisted local_abs_path file or line, api_key_or_token MUST fire
    findings_glob = gate.scan_text(
        f'key = "{fake_google}"\n',
        "meeting-recorder/tests/test_privacy_cleanup.py",
        al,
    )
    assert [f.rule for f in findings_glob] == ["api_key_or_token"]

    findings_line = gate.scan_text(
        f"dividend-backtest/data/kr_fundamentals_pit.jsonl.gz {fake_google}\n",
        "demo.py",
        al,
    )
    assert [f.rule for f in findings_line] == ["api_key_or_token"]


def test_local_abs_path_allows_dummy_names_but_blocks_real_and_antigravity() -> None:
    al = _default_allowlist()
    ok_lines = [
        r"C:\Users\minsu\Documents\test.txt",
        "/Users/yourname/project",
        "/home/user/work",
    ]
    bad_real = "/" + "home" + "/" + "realdev" + "/secret.py"
    bad_ag = "/" + "home" + "/" + "anti" + "gravity" + "/workspace/a.py"
    bad_lower_win = "c:\\users\\" + "RealDev" + "\\Desktop\\x.py"

    findings_ok = gate.scan_text("\n".join(ok_lines) + "\n", "doc.md", al)
    assert findings_ok == []

    findings_bad = gate.scan_text(f"{bad_real}\n{bad_ag}\n{bad_lower_win}\n", "doc.md", al)
    assert len(findings_bad) == 3
    assert all(f.rule == "local_abs_path" for f in findings_bad)


def test_ipynb_json_escaped_windows_path_and_outputs_detection(tmp_path: Path) -> None:
    al = _default_allowlist()
    nb_path = tmp_path / "sample.ipynb"
    win_path = "C:\\Users\\" + "realperson" + "\\Desktop\\portfolio.xlsx"
    fake_key_in_output = "AIza" + "Q" * 35
    bad_path_in_trace = "/" + "Users" + "/" + "leakuser" + "/run.py"

    nb = {
        "cells": [
            {
                "cell_type": "code",
                "metadata": {},
                "source": [
                    'p = "',
                    win_path.replace("\\", "\\\\"),
                    '"\n',
                ],
                "outputs": [
                    {
                        "output_type": "stream",
                        "name": "stdout",
                        "text": [f"token={fake_key_in_output}\n"],
                    },
                    {
                        "output_type": "error",
                        "ename": "RuntimeError",
                        "evalue": f"failed at {bad_path_in_trace}",
                        "traceback": [f'File "{bad_path_in_trace}", line 1'],
                    },
                ],
            }
        ],
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    nb_path.write_text(json.dumps(nb, ensure_ascii=False), encoding="utf-8")

    findings = gate.scan_file(nb_path, tmp_path, al)
    rules = [f.rule for f in findings]
    locations = [f.location for f in findings]
    assert "local_abs_path" in rules
    assert "api_key_or_token" in rules
    assert any(loc.startswith("cell[0]:") for loc in locations)
    assert any(loc.startswith("cell[0].output[0]:") for loc in locations)
    assert any(loc.startswith("cell[0].output[1]:") for loc in locations)


def test_repo_root_passes_pii_secret_gate() -> None:
    rc = gate.main(["--root", str(REPO_ROOT), "--allowlist", str(SCRIPTS_DIR / "pii_allowlist.json")])
    assert rc == 0
