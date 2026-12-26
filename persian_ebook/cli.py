"""Command line entry point for Qalam — Persian OCR & Converter.

    qalam book.pdf --format epub,docx,md
    qalam scan.png --format docx,md
    qalam --status
    qalam --download-models
    qalam --tail-log
    qalam --uninstall-data [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import APP_DISPLAY_NAME, __version__, ketab_engine, paths
from .convert import VALID_ENGINES, VALID_PARA_STYLES, convert
from .fonts import discover

_AGREE_OK = 0.85
_AGREE_SUSPECT = 0.60


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="qalam",
        description=f"{APP_DISPLAY_NAME} (v{__version__})",
    )
    p.add_argument("source", type=Path, nargs="?", help="Input PDF or image")
    p.add_argument("-o", "--out", type=Path, default=None, help="Output file or folder")
    p.add_argument(
        "--format",
        default="epub,docx,md",
        help="Comma-separated formats: epub,docx,md,html,pdf,mobi or all (default: epub,docx,md)",
    )
    p.add_argument(
        "--engine",
        choices=VALID_ENGINES,
        default="auto",
        help="OCR engine: auto (default), ketab, none, tesseract",
    )
    p.add_argument(
        "--paragraph-style",
        choices=VALID_PARA_STYLES,
        default="auto",
        help="Paragraph layout: auto (match book), indent (RTL first-line), or space (gap between paragraphs)",
    )
    p.add_argument("--title", default="", help="Document title")
    p.add_argument("--author", default="", help="Author name")
    p.add_argument("--font", default="", help="Persian font family (e.g. Vazirmatn)")
    p.add_argument("--pages", type=int, default=None, help="Read only the first N pages")
    p.add_argument("--no-notes", action="store_true", help="Drop footnotes")
    p.add_argument("--no-ocr", action="store_true", help="Shortcut for --engine none")
    p.add_argument("--check-layer", type=int, default=0, metavar="N",
                   help="Re-OCR N pages with Tesseract and score layer agreement")
    p.add_argument("--preview", action="store_true", help="Also write an HTML preview")
    p.add_argument("--list-fonts", action="store_true", help="List Persian fonts and exit")
    p.add_argument("--status", action="store_true", help="Show storage, models, and health status")
    p.add_argument("--download-models", action="store_true",
                   help="Download Ketab OCR ONNX models into Qalam App Support")
    p.add_argument("--tail-log", action="store_true", help="Print the last 80 log lines")
    p.add_argument("--uninstall-data", action="store_true",
                   help="Move all Qalam data/caches/preferences to ~/.Trash")
    p.add_argument("--include-app", action="store_true",
                   help="With --uninstall-data, also move Qalam.app to ~/.Trash")
    p.add_argument("--dry-run", action="store_true",
                   help="With --uninstall-data, list paths without moving them")
    p.add_argument("--version", action="version", version=f"{APP_DISPLAY_NAME} v{__version__}")
    return p


def print_status() -> int:
    storage = paths.storage_report()
    models = ketab_engine.models_status()
    print(f"{APP_DISPLAY_NAME} v{__version__}")
    print(f"  data dir      {storage['data_dir']}  ({storage['total_human']})")
    print(f"  models dir    {storage['models_dir']}  ({storage['models_human']})")
    print(f"  log file      {storage['log_file']}  ({storage['logs_human']})")
    print(f"  cache dir     {storage['cache_dir']}  ({storage['cache_human']})")
    print(
        f"  ketab-ocr     {'available' if ketab_engine.is_available() else 'missing'} "
        f"({models['installed_count']}/{models['total_count']} files ready, {models['total_human']})"
    )
    for item in models["files"]:
        mark = "ok" if item["installed"] else "missing"
        print(f"    [{mark:7s}] {item['file']:20s} {item['human']:>8s}  {item['label']}")
    if storage["legacy_leftovers"]:
        print("  legacy paths:")
        for p in storage["legacy_leftovers"]:
            print(f"    {p}")
    else:
        print("  legacy paths  none")
    return 0


def check_layer_report(source: Path, count: int) -> int:
    from .extract import check_layer

    try:
        samples = check_layer(source, sample=count)
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if not samples:
        print("No pages with a usable text layer were found.")
        return 1
    print(f"Layer agreement ({len(samples)} pages):")
    for s in samples:
        if s.note:
            print(f"  p{s.page:<5} unread — {s.note}")
            continue
        verdict = "ok" if s.agreement >= _AGREE_OK else ("suspect" if s.agreement >= _AGREE_SUSPECT else "mismatch")
        print(f"  p{s.page:<5} {s.agreement * 100:5.1f}%  layer={s.layer_chars:>5}  ocr={s.ocr_chars:>5}  {verdict}")
    if not any(not s.note and s.ocr_chars > 0 for s in samples):
        print("No sampled page could be compared.", file=sys.stderr)
        return 1
    return 0


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    if args.status:
        try:
            return print_status()
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"Cannot inspect Qalam storage: {exc}", file=sys.stderr)
            return 1

    if args.tail_log:
        content = paths.tail_log(80)
        print(content if content else "(log is empty)")
        return 0

    if args.download_models:
        def dl_prog(frac: float, msg: str):
            print(f"\r  {frac * 100:3.0f}%  {msg}", end="", file=sys.stderr, flush=True)
        try:
            dest = ketab_engine.ensure_models(progress=dl_prog)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"\nModel download stopped: {exc}", file=sys.stderr)
            return 1
        print(f"\nReady: {dest}")
        return 0

    if args.uninstall_data:
        try:
            moved = paths.clear_app_data(
                include_legacy=True,
                include_app=args.include_app,
                dry_run=args.dry_run,
            )
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"Cleanup stopped: {exc}", file=sys.stderr)
            return 1
        if not moved:
            print("No recognized Qalam entries to remove; unrecognized files are left untouched.")
            return 0
        for src, dst in moved:
            if args.dry_run:
                print(f"  [dry-run] would move to Trash: {src}")
            else:
                print(f"  moved to Trash: {src} -> {dst}")
        return 0

    if args.list_fonts:
        choices = discover()
        if not choices:
            print("No Persian fonts found.")
            return 1
        for i, c in enumerate(choices[:40]):
            faces = sum(1 for k in ("regular", "bold", "italic", "bold_italic") if getattr(c, k, None))
            print(f"{i:3d}  {c.label:<44} {faces} face(s)  arabic={c.arabic_coverage}")
        return 0

    if args.source is None:
        build_parser().print_help()
        return 2

    if not args.source.exists():
        print(f"File not found: {args.source}", file=sys.stderr)
        return 2

    if args.check_layer:
        return check_layer_report(args.source, args.check_layer)

    def progress(frac: float, msg: str):
        bar = "#" * int(frac * 24)
        print(f"\r  [{bar:<24}] {frac * 100:3.0f}%  {msg}", end="", file=sys.stderr, flush=True)

    try:
        result = convert(
            args.source,
            out_path=args.out,
            title=args.title,
            author=args.author,
            font_name=args.font,
            max_pages=args.pages,
            keep_notes=not args.no_notes,
            use_ocr=not args.no_ocr,
            ocr_engine="none" if args.no_ocr else args.engine,
            paragraph_style=args.paragraph_style,
            want_preview=args.preview,
            output_format=args.format,
            progress=progress,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"\nError: {exc}", file=sys.stderr)
        return 1

    print("\r" + " " * 72 + "\r", end="", file=sys.stderr)
    print(result.report())
    if result.preview_path:
        print(f"  preview      {result.preview_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
