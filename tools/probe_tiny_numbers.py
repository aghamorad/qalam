#!/usr/bin/env python3
"""Where are a book's tiny numeric lines, and what are they?

Written to settle one question: does the extracted text carry a footnote
*reference* number in the body, so a noteref could be anchored to it? A
reference is a small numeric run in the body, so the probe lists every line that
is nothing but digits, sits below body size, and reports where on the page it
lands.

On the book this was written for the answer came back folios: of 327 tiny
numeric lines, 314 sat at the foot of the page and incremented with the page
itself (p16 = ۱۴, p17 = ۱۵, p18 = ۱۶). Anchoring a noteref to those would have
pointed at a guess - which is why the renderer emits none.

  python tools/probe_tiny_numbers.py FILE.pdf --body-only
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from persian_ebook.extract import extract_pdf          # noqa: E402

DIGITS = re.compile(r"^[۰-۹0-9]{1,3}$")
TOP, FOOT = 0.12, 0.88


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--show", type=int, default=50, help="rows to print")
    a = ap.parse_args()

    doc = extract_pdf(a.pdf, use_ocr=False)
    body = doc.body_size()
    print(f"{doc.path.name}  body={body:.2f}")

    rows = []
    for p in doc.pages:
        for l in p.lines:
            t = l.text.strip()
            if not t or not DIGITS.match(t):
                continue
            if not l.size or l.size >= body * 0.8:
                continue
            frac = l.bbox[1] / p.height if p.height else 0.0
            where = "top" if frac < TOP else "foot" if frac > FOOT else "mid"
            rows.append((p.number, t, round(l.size, 1), round(frac, 2), where))

    foot = sum(1 for r in rows if r[4] == "foot")
    top = sum(1 for r in rows if r[4] == "top")
    print(f"  tiny numeric lines {len(rows)} of {len(doc.lines)} lines")
    print(f"    top(<{TOP:.0%})={top}  mid={len(rows) - top - foot}  foot(>{FOOT:.0%})={foot}")
    print("\n  page     txt   size   pos  where")
    for r in rows[:a.show]:
        print(f"  p{r[0]:>4}  {r[1]:>5}  {r[2]:>4}  {r[3]:>5}  {r[4]}")


if __name__ == "__main__":
    main()
