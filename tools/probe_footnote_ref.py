#!/usr/bin/env python3
"""Can a footnote's *reference* be located in the body text?

For every page the marker rule calls a footnote, look back over the body lines
above it for a small numeric run - that is what a superscript reference would
look like in the text layer, and it is the only thing a `noteref` anchor could
honestly be built from.

On the book this was written for: none. 41 of 46 note pages carried no small
numeric run at all, and the five that did were ordinary years in running prose
(۸۵, ۹, ۷۰, ۵). The renderer therefore emits a typed footnote with an id and no
noteref, because a reference that is not in the text cannot be linked to without
inventing it.

  python tools/probe_footnote_ref.py FILE.pdf
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from persian_ebook import structure                     # noqa: E402
from persian_ebook.extract import extract_pdf           # noqa: E402

DIGITS = re.compile(r"^[۰-۹0-9]{1,3}$")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--ratio", type=float, default=0.88,
                    help="span size must be below this share of its line's size")
    a = ap.parse_args()

    doc = extract_pdf(a.pdf, use_ocr=False)
    st = structure.build(doc)
    notes = [b for b in st.blocks if b.kind == "note"]
    print(f"{doc.path.name}  blocks={len(st.blocks)}  body={st.body_size:.2f}")
    print(f"  note blocks={len(notes)}  pages={sorted({b.page for b in notes})}\n")

    found = 0
    for b in notes:
        page = doc.pages[b.page]
        m = re.match(r"[۰-۹0-9]{1,2}", b.text.strip())
        want = m.group(0) if m else None
        hits = []
        for l in page.lines:
            if not l.text.strip():
                continue
            for sp in l.spans:
                t = sp.text.strip()
                if (DIGITS.match(t) and l.size
                        and sp.size < l.size * a.ratio):
                    hits.append((t, round(sp.size, 1), round(l.size, 1),
                                 l.text.strip()[:45]))
        found += bool(hits)
        print(f"  p{page.number:>3}  note#{want!r:>6}  refs={len(hits)}")
        for h in hits[:4]:
            print(f"        {h[0]:>4}  {h[1]} vs {h[2]}  :: {h[3]!r}")
    print(f"\n  note pages with any small-numeric body run: {found}/{len(notes)}")


if __name__ == "__main__":
    main()
