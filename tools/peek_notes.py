#!/usr/bin/env python3
"""Unpack an EPUB and write a one-page XHTML showing a footnote group in place.

The point is to see the notes the way a reader will, with the book's own
stylesheet: the rule that opens the group, the note numbers hanging into the
margin, the prose resuming below. Nothing else in the toolchain renders the real
markup, so this is what a screenshot of "is the footnote typography right" is
taken from.

It unpacks beside the working directory so the chapter's `../style/book.css`
still resolves - a peek written anywhere else loses the stylesheet and shows
unstyled HTML, which is worse than useless for judging type.

  python tools/peek_notes.py book.epub --work out/peek
  python tools/peek_notes.py book.epub --chapter ch005.xhtml
"""
import argparse
import sys
import zipfile
from pathlib import Path

HEAD = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"
      xml:lang="fa" lang="fa" dir="rtl">
  <head>
    <meta charset="utf-8"/>
    <title>peek</title>
    <link rel="stylesheet" type="text/css" href="../style/book.css"/>
  </head>
  <body dir="rtl">
    <section epub:type="chapter">
      <h3>پانوشت — چه شکلی شد</h3>
{body}
    </section>
  </body>
</html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("epub")
    ap.add_argument("--chapter", help="a document in OEBPS/text/, default: first with a note")
    ap.add_argument("--work", default="out/peek", help="where to unpack")
    ap.add_argument("--lead", type=int, default=1,
                    help="body paragraphs to keep above the rule")
    ap.add_argument("--show", type=int, default=2,
                    help="how many notes of the group to show")
    a = ap.parse_args()

    work = Path(a.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(a.epub) as zf:
        zf.extractall(work)

    texts = sorted((work / "OEBPS" / "text").glob("ch*.xhtml"))
    if not texts:
        raise SystemExit(f"no chapter documents under {work}/OEBPS/text")

    if a.chapter:
        target = next((p for p in texts if p.name == a.chapter), None)
        if target is None:
            raise SystemExit(f"{a.chapter} is not in {a.epub}")
    else:
        target = next((p for p in texts
                       if "footnote-sep" in p.read_text(encoding="utf-8")), None)
        if target is None:
            raise SystemExit(f"{a.epub} holds no footnote at all")

    lines = target.read_text(encoding="utf-8").splitlines()
    rule = next(i for i, l in enumerate(lines) if "footnote-sep" in l)
    notes = [l for l in lines[rule + 1:] if l.strip().startswith("<aside")][:a.show]
    body = "\n".join(lines[max(0, rule - a.lead):rule] + lines[rule:rule + 1 + len(notes)])

    out = target.with_name("_peek.xhtml")
    out.write_text(HEAD.format(body=body), encoding="utf-8")
    print(f"{out}\n  from {target.name}, {len(notes)} note(s) shown")


if __name__ == "__main__":
    main()
