#!/usr/bin/env python3
"""Dump every span of the given pages, with its size and box.

The last resort when a structure decision is in doubt: not "which block did
Qalam make" but "what did the extractor actually see". Used to show that the
point size on this kind of PDF is per-line geometry jitter - one paragraph
spanning 6.0 to 10.9pt - which is why a size threshold alone promoted hundreds
of body lines to headings.

  python tools/probe_page_spans.py FILE.pdf --pages 18 15
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from persian_ebook.extract import extract_pdf          # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--pages", type=int, nargs="+", default=[1],
                    help="1-based page numbers as a reader would count them")
    a = ap.parse_args()

    doc = extract_pdf(a.pdf, use_ocr=False)
    print(f"{doc.path.name}  {len(doc.pages)} pages read")
    for number in a.pages:
        page = next((p for p in doc.pages if p.number == number), None)
        if page is None:
            print(f"\n======== page {number}: not in this document ========")
            continue
        print(f"\n======== page {page.number}  "
              f"({page.width:.0f}x{page.height:.0f}) ========")
        for l in page.lines:
            if not l.text.strip():
                continue
            bits = " | ".join(f"{s.size:.1f}:{s.text!r}" for s in l.spans)
            print(f"  y={l.bbox[1]:7.1f}-{l.bbox[3]:7.1f}  {bits}")


if __name__ == "__main__":
    main()
