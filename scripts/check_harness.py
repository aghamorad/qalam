#!/usr/bin/env python3
"""Lightweight dependency-free harness & drift check for Qalam."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ERRORS: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        ERRORS.append(msg)


def main() -> int:
    init_text = (ROOT / "persian_ebook" / "__init__.py").read_text(encoding="utf-8")
    ver_m = re.search(r'__version__\s*=\s*"([^"]+)"', init_text)
    check(ver_m is not None, "Missing __version__ in persian_ebook/__init__.py")
    version = ver_m.group(1) if ver_m else ""

    gui_text = (ROOT / "persian_ebook" / "gui.py").read_text(encoding="utf-8")
    check("Made by Morad" in gui_text and "ساختهٔ مراد" in gui_text, "Missing Made by Morad credit in gui.py")
    check("QSettings(" not in gui_text, "Legacy QSettings scatter found in gui.py")
    check("rant-game" not in gui_text.lower() and "/RANT" not in gui_text, "RANT must never be linked in UI")
    check("Qalam — Persian OCR & Converter" in init_text, "Display name missing in __init__.py")

    upd_text = (ROOT / "persian_ebook" / "updates.py").read_text(encoding="utf-8")
    check("SHA256SUMS.txt" in upd_text, "Updater must enforce SHA256SUMS.txt")
    check("ALLOWED_HOSTS" in upd_text, "Updater must restrict HTTPS hosts")
    check(not re.search(r'(?m)^\s*.*\brm\s+-', upd_text), "Updater must move to Trash, never rm")

    exporters_text = (ROOT / "persian_ebook" / "exporters.py").read_text(encoding="utf-8")
    exp_tree = ast.parse(exporters_text)
    exp_body = exporters_text.splitlines()[exp_tree.body[0].end_lineno:] if isinstance(exp_tree.body[0], ast.Expr) else exporters_text.splitlines()
    check("Made by Morad" not in "\n".join(exp_body), "Document exporters must never stamp Made by Morad")
    check("<w:bidi/>" in exporters_text and "<w:bidiVisual/>" in exporters_text, "DOCX exporter missing RTL tags")

    spec_text = (ROOT / "Qalam.spec").read_text(encoding="utf-8")
    check("Qalam — Persian OCR & Converter" in spec_text, "Qalam.spec CFBundleDisplayName mismatch")

    uninstall = ROOT / "tools" / "uninstall.sh"
    check(uninstall.is_file(), "Missing tools/uninstall.sh")
    if uninstall.is_file():
        r = subprocess.run(["sh", "-n", str(uninstall)], capture_output=True, text=True)
        check(r.returncode == 0, f"uninstall.sh syntax error: {r.stderr}")
        ut = "\n".join(line for line in uninstall.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#"))
        check(not re.search(r"\brm\s", ut), "uninstall.sh must use ~/.Trash, never rm")

    # Syntax check all Python files & block hardcoded /Users/<name> paths.
    user_path_re = re.compile(r"/Users/[A-Za-z0-9_.-]+/")
    for py in sorted(ROOT.rglob("*.py")):
        if ".venv" in py.parts or "__pycache__" in py.parts:
            continue
        src = py.read_text(encoding="utf-8")
        try:
            ast.parse(src, filename=str(py))
        except SyntaxError as exc:
            check(False, f"Syntax error in {py.relative_to(ROOT)}: {exc}")
        if py.parts[-1] != "check_harness.py":
            check(not user_path_re.search(src), f"Hardcoded /Users/... path in {py.relative_to(ROOT)}")

    for doc in ("PRODUCT.md", "DESIGN.md", "HANDOFF.md", "docs/failures/001-legacy-ocr-and-leftover-paths.md"):
        check((ROOT / doc).is_file(), f"Missing {doc}")

    if ERRORS:
        print(f"HARNESS FAIL ({len(ERRORS)} issue(s)) for Qalam v{version}:")
        for err in ERRORS:
            print(f"  - {err}")
        return 1
    print(f"HARNESS PASS (Qalam v{version})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
