"""Command line entry point.

    python -m persian_ebook.cli book.pdf [-o out.epub] [--pages 20] ...

Kept deliberately thin: everything it does is a call into convert.convert, so
the GUI and the CLI cannot drift apart in behaviour.
"""

import argparse
import sys
from pathlib import Path

from .convert import convert
from .fonts import discover

# How much a page's own text layer and a fresh OCR of the same page have to
# agree, as character-bigram overlap. There is no threshold that makes a bad
# layer look good: below the middle line the two readings are not the same text,
# and between the middle and the top line something on the page is being read
# differently by one of them.
_AGREE_OK = 0.85
_AGREE_SUSPECT = 0.60


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="qalam",
        description="تبدیل پی‌دی‌اف فارسی به ایپاب (کیندل و آی‌پد)")
    p.add_argument("source", type=Path, nargs="?", help="PDF ورودی")
    p.add_argument("-o", "--out", type=Path, default=None,
                   help="مسیر فایل خروجی")
    p.add_argument("--format", choices=("epub", "mobi", "both"), default="epub",
                   help="قالب خروجی: epub، mobi یا both")
    p.add_argument("--title", default="", help="عنوان کتاب")
    p.add_argument("--author", default="", help="نام نویسنده")
    p.add_argument("--font", default="", help="نام خانوادگی قلم (مثلاً Vazirmatn)")
    p.add_argument("--pages", type=int, default=None,
                   help="فقط این تعداد صفحه اول را بخوان")
    p.add_argument("--no-notes", action="store_true",
                   help="پانوشت‌ها را نادیده بگیر")
    p.add_argument("--no-ocr", action="store_true",
                   help="صفحه‌های بدون لایه متن را با OCR نخوان")
    p.add_argument("--check-layer", type=int, default=0, metavar="N",
                   help="N صفحه را دوباره OCR کن و با لایه متن بسنج، بعد بیرون بیا")
    p.add_argument("--preview", action="store_true",
                   help="یک فایل HTML برای دیدن در مرورگر هم بساز")
    p.add_argument("--list-fonts", action="store_true",
                   help="قلم‌های فارسی این دستگاه را نشان بده و بیرون بیا")
    return p


def check_layer_report(source: Path, count: int) -> int:
    """Re-OCR `count` pages and print how far each one's layer agrees with it.

    This is the diagnostic `docs/EXTRACTION_AND_OCR.md` asks for: every cheaper
    test of a layer can be satisfied by a layer that is quietly wrong, and the
    only thing that cannot is the text. It prints rather than returning, because
    the number means nothing without the per-page spread around it.
    """
    from .extract import check_layer

    try:
        samples = check_layer(source, sample=count)
    except Exception as exc:                      # noqa: BLE001
        print(f"خطا: {exc}", file=sys.stderr)
        return 1

    if not samples:
        print("هیچ صفحه‌ای با لایه متن قابل بررسی پیدا نشد.")
        return 1

    print(f"سنجش لایه متن با OCR مجدد ({len(samples)} صفحه):")
    for s in samples:
        if s.note:
            print(f"  ص{s.page:<6} خوانده نشد — {s.note}")
            continue
        if s.agreement >= _AGREE_OK:
            verdict = "سالم"
        elif s.agreement >= _AGREE_SUSPECT:
            verdict = "مشکوک"
        else:
            verdict = "ناسازگار"
        print(f"  ص{s.page:<6} توافق {s.agreement * 100:5.1f}٪"
              f"   لایه {s.layer_chars:>5} نویسه"
              f"   OCR {s.ocr_chars:>5} نویسه   {verdict}")

    scored = [s for s in samples if not s.note]
    if scored:
        worst = min(s.agreement for s in scored)
        if worst >= _AGREE_OK:
            print("\nلایه متن با OCR مجدد می‌خواند؛ جای نگرانی نیست.")
        else:
            print(f"\nکمترین توافق {worst * 100:.1f}٪ است. صفحه‌های «ناسازگار» را "
                  "دستی ببینید؛ ممکن است لایه متن با صفحه یکی نباشد.")
    return 0


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    if args.list_fonts:
        choices = discover()
        if not choices:
            print("هیچ قلم فارسی پیدا نشد.")
            return 1
        for i, c in enumerate(choices[:40]):
            faces = sum(1 for k in ("regular", "bold", "italic", "bold_italic")
                        if getattr(c, k, None))
            print(f"{i:3d}  {c.label:<44} {faces} وزن   "
                  f"پوشش عربی {c.arabic_coverage}")
        return 0

    if args.source is None:
        build_parser().print_help()
        return 2

    if not args.source.exists():
        print(f"فایل پیدا نشد: {args.source}", file=sys.stderr)
        return 2

    if args.check_layer:
        return check_layer_report(args.source, args.check_layer)

    def progress(frac, msg):
        bar = "#" * int(frac * 24)
        print(f"\r  [{bar:<24}] {frac * 100:3.0f}%  {msg}",
              end="", file=sys.stderr, flush=True)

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
            want_preview=args.preview,
            output_format=args.format,
            progress=progress,
        )
    except Exception as exc:                      # noqa: BLE001
        print(f"\nخطا: {exc}", file=sys.stderr)
        return 1

    print("\r" + " " * 60 + "\r", end="", file=sys.stderr)
    print(result.report())
    if result.preview_path:
        print(f"  preview      {result.preview_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
