"""Score a built EPUB for the fault the user is complaining about.

    python measure_epub.py <book.epub>

Paragraphs that end mid-sentence are fragments: the segmenter cut a flowing text
at a page or a line-jitter boundary instead of at a real paragraph end. Inline
`text-indent`/`margin-top` on a <p> means the geometry of the PDF was transcribed
rather than set as type.
"""
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

END_OK = ".!?؟…»:"
_p = re.compile(r"<p\b[^>]*>(.*?)</p>", re.S)
_style = re.compile(r'<p\b[^>]*\bstyle="([^"]*)"')
_tag = re.compile(r"<[^>]+>")


def main(path):
    z = zipfile.ZipFile(path)
    names = [n for n in z.namelist() if n.endswith((".xhtml", ".html"))
             and "text/" in n]
    total = styled = 0
    mid = 0
    tiny = 0
    indents = Counter()
    margins = Counter()
    for n in sorted(names):
        src = z.read(n).decode("utf-8", "replace")
        for m in _p.finditer(src):
            body = _tag.sub("", m.group(1)).strip()
            if len(body) < 2:
                continue
            total += 1
            if len(body) < 40:
                tiny += 1
            if not body.rstrip().endswith(tuple(END_OK)):
                mid += 1
        for st in _style.findall(src):
            styled += 1
            for prop, box in (("text-indent", indents), ("margin-top", margins)):
                r = re.search(prop + r":\s*([\d.]+)em", st)
                if r:
                    box[r.group(1)] += 1
    print(f"{path}")
    print(f"  chapter files          {len(names)}")
    print(f"  paragraphs             {total}")
    print(f"    ending mid-sentence  {mid:5}  ({100*mid/total:.1f}%)")
    print(f"    shorter than 40 char {tiny:5}  ({100*tiny/total:.1f}%)")
    print(f"  <p> with inline style  {styled:5}  ({100*styled/total:.1f}%)")
    if indents:
        print("  text-indent values: " + ", ".join(
            f"{v}em x{n}" for v, n in indents.most_common(8)))
    if margins:
        print("  margin-top  values: " + ", ".join(
            f"{v}em x{n}" for v, n in margins.most_common(8)))


if __name__ == "__main__":
    for a in sys.argv[1:]:
        main(Path(a))
