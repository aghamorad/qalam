"""Blocks -> XHTML and CSS for a right-to-left book.

Nothing here knows what a PDF is. It takes the block list structure.py built and
writes the markup an EPUB reader will open, which keeps the two halves of the
problem separable: structure decides *what* a paragraph is, this decides how it
looks.

The RTL requirements are not cosmetic and are easy to get subtly wrong:

  * the reading direction has to be declared on the document AND in the OPF
    spine - the spine is what makes a reader lay pages out right-to-left and
    turn to the next page on a leftward swipe;
  * `dir="rtl"` on the body is what makes the bidi algorithm put a trailing
    full stop on the left, where a Persian reader expects it;
  * text-align: justify is safe in Persian but `text-align: start` is what
    keeps the last line flush right, so the two are used together.

The markup is written as XML, not as loose HTML: XHTML in an EPUB is parsed by
a real XML parser, and an unclosed tag or a bare `&` fails the whole book.
"""

import html
from urllib.parse import quote
import re
from dataclasses import dataclass, field
from pathlib import Path

from .structure import Block, Structure

LANG_TAG = "fa-IR"


@dataclass
class RenderOptions:
    title: str = ""
    author: str = ""
    language: str = LANG_TAG
    font_family: str = ""          # CSS family name; empty = leave it to the reader
    base_size: float = 1.0         # em
    line_height: float = 1.85
    justify: bool = True
    indent_paragraphs: bool = True
    paragraph_style: str = "auto"   # "auto" | "indent" | "space"
    keep_notes: bool = True
    chapter_break_at: int = 1      # heading level that starts a new file


@dataclass
class Chapter:
    title: str
    blocks: list[Block]
    level: int = 1
    meta: dict = field(default_factory=dict)


def esc(text: str) -> str:
    """XML-escape, keeping the characters that carry meaning in Persian text."""
    return html.escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", text), quote=True)


def runs_html(block: Block) -> str:
    """The block's spans as inline markup, preserving emphasis.

    Bold and italic come from the span's font name, never from the font's own
    style bits - the legacy Persian faces set those wrongly (B Nazanin Bold
    advertises the italic trait), so the name is the only honest signal.
    """
    out = []
    for text, bold, italic, sup in block.runs():
        if not text:
            continue
        piece = esc(text)
        if bold:
            piece = f"<strong>{piece}</strong>"
        if italic:
            piece = f"<em>{piece}</em>"
        if sup:
            piece = f"<sup>{piece}</sup>"
        out.append(piece)
    return "".join(out)


def _clean(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text).strip()


def block_xhtml(block: Block, opts: RenderOptions) -> str:
    inner = runs_html(block)
    kind = block.kind

    if kind == "rule":
        return "      <hr/>"
    if kind == "table":
        rows = block.meta.get("rows") or []
        if not rows:
            return ""
        spans = block.meta.get("spans") or []
        caption = _clean(block.meta.get("caption") or "")
        cap_html = f"<caption>{esc(caption)}</caption>" if caption else ""
        trs = []
        for r_i, row in enumerate(rows):
            tag = "th" if r_i == 0 else "td"
            cells = []
            for k, cell in enumerate(row):
                attrs = ""
                if r_i < len(spans) and k < len(spans[r_i]):
                    rs, cs = spans[r_i][k]
                    if rs > 1:
                        attrs += f' rowspan="{rs}"'
                    if cs > 1:
                        attrs += f' colspan="{cs}"'
                cells.append(f"<{tag}{attrs}>{esc(str(cell))}</{tag}>")
            trs.append(f"        <tr>{''.join(cells)}</tr>")
        return f"      <table dir=\"rtl\">{cap_html}\n" + "\n".join(trs) + "\n      </table>"
    if kind == "code":
        code = "".join(s.text for s in block.spans).rstrip("\n")
        if not code:
            return ""
        return f'      <pre dir="ltr"><code>{esc(code)}</code></pre>'
    if kind == "figure":
        rel_src = block.meta.get("rel_src") or ""
        caption = _clean(block.meta.get("caption") or block.text)
        if not rel_src:
            return f'      <p class="caption">{esc(caption)}</p>' if caption else ""
        img_prefix = "../" if opts.chapter_break_at >= 0 else ""
        src = f"{img_prefix}{quote(rel_src)}" if not rel_src.startswith("data:") else rel_src
        cls = ' class="ornament"' if block.meta.get("label") == "ornament" else ""
        cap = f"\n        <figcaption>{esc(caption)}</figcaption>" if caption else ""
        return (f'      <figure{cls}>\n        <img src="{esc(src)}" alt="{esc(caption)}"/>'
                f'{cap}\n      </figure>')
    if not _clean(block.text):
        return ""

    if kind.startswith("h"):
        level = max(1, min(6, block.level or int(kind[1:] or 3)))
        aid = f' id="{block.anchor}"' if block.anchor else ""
        return f"      <h{level}{aid}>{inner}</h{level}>"
    if kind == "note":
        # A footnote, not a styled box. `epub:type` and the doc-footnote role are
        # what a reading system keys on to announce it as a note rather than as
        # prose, and the id makes it addressable. There is deliberately no
        # noteref in the body: this book's text layer carries no reference digit
        # at the point of reference, so an anchor would point at a guess.
        number = block.meta.get("note", block.page)
        return (f'      <aside class="note" epub:type="footnote"'
                f' role="doc-footnote" id="fn{number}">{inner}</aside>')
    if kind == "poem":
        pairs = block.meta.get("pairs")
        if pairs:
            rows = "".join(
                f'\n        <div class="beyt"><span>{esc(r)}</span><span>{esc(l)}</span></div>'
                for r, l in pairs
            )
            return f'      <div class="poem">{rows}\n      </div>'
        lines = [_clean(s) for s in "".join(s.text for s in block.spans).split("\n")]
        body = "".join(f"\n        <span class=\"verse\">{esc(l)}</span><br/>"
                       for l in lines if l)
        return f'      <div class="poem">{body}\n      </div>'
    if kind == "caption":
        return f'      <p class="caption">{inner}</p>'
    # Paragraph appearance is the stylesheet's job, not each block's. Setting it
    # inline per paragraph transcribed where the glyphs sat on the page - a
    # different indent and a different leading-derived margin on nearly every
    # one - which is not typesetting, and left the stylesheet unreachable.
    if kind == "p":
        cls = ' class="gap"' if block.meta.get("gap") else ""
        return f"      <p{cls}>{inner}</p>"
    return f"      <p>{inner}</p>"


# Descend a heading level only while the book is still effectively undivided:
# this much of it sitting in one file means the level found nothing useful.
_UNDIVIDED_SHARE = 0.6


def _largest_share(chapters: list[Chapter]) -> float:
    if not chapters:
        return 1.0
    total = sum(len(c.blocks) for c in chapters) or 1
    return max(len(c.blocks) for c in chapters) / total


def split_chapters(blocks: list[Block], level: int = 1) -> list[Chapter]:
    """Cut the block list into chapters at headings of the given level.

    A book whose top level cuts only once - a play whose h1 is the title and
    whose acts are h2 - would otherwise become one enormous file with a
    one-entry table of contents, so the cut descends a level at a time until it
    actually divides the text. A book with no headings at all stays in one piece:
    that still reads, it just costs the reader the contents list.

    The test is how much text the biggest chapter still holds, not how many
    chapters there are. Counting was the bug: a book with one h1 splits into a
    trivial front-matter chapter plus the whole book, which is already two
    chapters, so the descent stopped on the first level and the whole book went
    into one file.
    """
    levels = sorted({int(b.kind[1]) for b in blocks
                     if b.kind.startswith("h") and b.kind[1:].isdigit()})
    if not levels:
        return [Chapter(title="", blocks=list(blocks), level=0)]

    candidates = [l for l in levels if l >= level] or [levels[-1]]
    chapters = _cut(blocks, candidates[0])
    for cut in candidates[1:]:
        if _largest_share(chapters) < _UNDIVIDED_SHARE:
            break
        chapters = _cut(blocks, cut)
    return chapters


def _cut(blocks: list[Block], cut: int) -> list[Chapter]:
    chapters: list[Chapter] = []
    current = Chapter(title="", blocks=[], level=cut)
    for b in blocks:
        if b.kind == f"h{cut}":
            if current.blocks or current.title:
                chapters.append(current)
            current = Chapter(title=_clean(b.text), blocks=[b], level=cut)
        else:
            current.blocks.append(b)
    if current.blocks or current.title:
        chapters.append(current)
    # Discard the front-matter chapter if it holds nothing but a running head.
    if chapters and not chapters[0].title and len(chapters[0].blocks) <= 1:
        chapters.pop(0)
    return chapters


def assign_anchors(chapters: list[Chapter]) -> list[tuple[int, str, int, str]]:
    """Id every heading and return the book's outline.

    Each entry is (level, title, chapter number from 1, anchor), in reading
    order. The anchors have to be handed out here rather than inside
    block_xhtml because the table of contents is written before any chapter
    document is, and it needs to know where each heading will land.
    """
    outline: list[tuple[int, str, int, str]] = []
    for cno, chapter in enumerate(chapters, start=1):
        for b in chapter.blocks:
            if not (b.kind.startswith("h") and b.kind[1:].isdigit()):
                continue
            title = _clean(b.text)
            if not title:
                b.anchor = ""
                continue
            b.anchor = f"h{len(outline) + 1}"
            outline.append((int(b.kind[1]), title, cno, b.anchor))
    return outline


def outline_tree(entries: list[tuple[int, str, int, str]]):
    """Nest a flat outline by heading level.

    Returns a list of ((level, title, cno, anchor), children) pairs. A heading
    deeper than its predecessor becomes its child; a heading at the same depth
    or shallower closes back up.
    """
    root: list = []
    stack: list = []
    for entry in entries:
        node = (entry, [])
        while stack and stack[-1][0][0] >= entry[0]:
            stack.pop()
        (stack[-1][1] if stack else root).append(node)
        stack.append(node)
    return root


def toc_html(nodes, href_for, indent: int = 0) -> str:
    pad = "  " * indent
    if not nodes:
        return ""
    out = [f"{pad}<ol>"]
    for (level, title, cno, anchor), children in nodes:
        out.append(f'{pad}  <li><a href="{esc(href_for(cno, anchor))}">'
                   f"{esc(title)}</a>")
        if children:
            out.append(toc_html(children, href_for, indent + 2))
        out.append(f"{pad}  </li>")
    out.append(f"{pad}</ol>")
    return "\n".join(out)


def css(opts: RenderOptions, embed_faces: str = "",
        paragraph_style: str = "indent") -> str:
    family = f'"{opts.font_family}", ' if opts.font_family else ""
    align = "justify" if opts.justify else "start"

    # Resolve paragraph convention: explicit user override beats auto-detection.
    mode = opts.paragraph_style if opts.paragraph_style in ("indent", "space") else paragraph_style
    if not opts.indent_paragraphs:
        para = "    text-indent: 0;\n    margin: 0;\n"
        between = "  margin-top: 0;\n"
        first = ""
    elif mode == "space":
        para = "    text-indent: 0;\n    margin: 0;\n"
        between = "  margin-top: 0.62em;\n"
        first = ""
    else:
        para = "    margin: 0;\n    text-indent: 1.6em;\n"
        between = "  margin-top: 0;\n"
        first = "    text-indent: 0;\n"
    return f"""@charset "utf-8";

{embed_faces}html, body {{
  writing-mode: horizontal-tb;
}}

body {{
  font-family: {family}serif;
  font-size: {opts.base_size:.2f}em;
  line-height: {opts.line_height};
  text-align: {align};
  margin: 0 5%;
  -webkit-hyphens: none;
  hyphens: none;
}}

p {{
{para}    text-align: {align};
}}

p + p, aside + p, div + p {{
{between}}}

p.gap {{
  margin-top: 1.35em;
}}

p:first-of-type, h1 + p, h2 + p, h3 + p {{
{first}}}

h1, h2, h3, h4, h5, h6 {{
  text-align: center;
  line-height: 1.5;
  margin: 1.6em 0 0.9em;
  page-break-after: avoid;
  break-after: avoid;
}}

h1 {{ font-size: 1.7em; margin-top: 1.2em; }}
h2 {{ font-size: 1.4em; }}
h3 {{ font-size: 1.18em; }}
h4 {{ font-size: 1.06em; }}

/* The short rule that opens a footnote block, as a printed page carries it.
   Inline-end auto holds it against the inline-start edge, which is the right
   on this page direction. */
hr.footnote-sep {{
  border: 0;
  border-top: 0.07em solid currentColor;
  width: 28%;
  margin-block: 1.5em 0.7em;
  margin-inline-end: auto;
  opacity: 0.55;
}}

/* Footnote type: smaller, tighter, and set full measure - the rule above does
   the separating, so a second vertical border would be two marks for one job. */
.note {{
  font-size: 0.85em;
  line-height: 1.5;
  margin: 0.5em 0;
  /* Hanging indent, as a printed footnote sets its number: the first line sits
     flush and the number hangs into the margin, the rest clears under it. */
  padding-inline-start: 1.5em;
  text-indent: -1.5em;
  opacity: 0.9;
}}

.note + .note {{
  margin-top: 0.6em;
}}


.poem {{
  text-align: center;
  margin: 1.1em 0;
  line-height: 2.05;
}}

.poem .verse {{ display: inline-block; }}
.poem .beyt {{
  display: flex;
  justify-content: space-between;
  gap: 1.5em;
  margin: 0.25em 1.2em;
}}
.poem .beyt span {{
  width: 48%;
  text-align: center;
}}

table {{
  width: 100%;
  border-collapse: collapse;
  margin: 1.2em auto;
  font-size: 0.94em;
}}
table caption {{
  caption-side: top;
  font-size: 0.92em;
  opacity: 0.85;
  margin-bottom: 0.45em;
}}
th, td {{
  border: 1px solid rgba(128, 128, 128, 0.45);
  padding: 0.45em 0.65em;
  text-align: center;
  vertical-align: middle;
}}
th {{
  font-weight: bold;
  background: rgba(19, 64, 68, 0.08);
}}

pre {{
  text-align: left;
  background: rgba(128, 128, 128, 0.12);
  padding: 0.8em 1em;
  border-radius: 6px;
  overflow-x: auto;
  font-size: 0.88em;
  line-height: 1.5;
}}

figure {{
  text-align: center;
  margin: 1.4em 0;
}}
figure img {{ max-width: 100%; height: auto; }}
figure.ornament img {{ max-height: 2.2em; }}
figcaption {{
  font-size: 0.88em;
  opacity: 0.82;
  margin-top: 0.45em;
}}

.caption {{
  font-size: 0.9em;
  text-align: center;
  margin: 0.6em 0 1em;
  opacity: 0.8;
}}

hr {{
  border: 0;
  border-top: 0.08em solid currentColor;
  width: 30%;
  margin: 1.6em auto;
  opacity: 0.4;
}}

strong {{ font-weight: bold; }}
em {{ font-style: italic; }}

.titlepage {{
  text-align: center;
  margin-top: 18%;
  page-break-after: always;
}}

.titlepage p,
.titlepage .book-title,
.titlepage .book-author {{
  text-align: center;
  text-indent: 0;
}}
.titlepage .book-title {{ font-size: 2em; line-height: 1.5; }}
.titlepage .book-author {{ font-size: 1.15em; margin-top: 2.2em; opacity: 0.85; }}
"""


def titlepage_html(opts: RenderOptions) -> str:
    if not (opts.title or opts.author):
        return ""
    parts = ['    <section class="titlepage" epub:type="titlepage">']
    if opts.title:
        parts.append(f'      <p class="book-title">{esc(opts.title)}</p>')
    if opts.author:
        parts.append(f'      <p class="book-author">{esc(opts.author)}</p>')
    parts.append("    </section>")
    return "\n".join(parts)


def chapter_xhtml(chapter: Chapter, opts: RenderOptions, embed_faces: str = "",
                  standalone: bool = True) -> str:
    """One EPUB content document. `standalone=False` returns the fragment, for
    the browser preview where everything shares one stylesheet."""
    # A printed footnote is introduced by a short rule. The rule belongs to the
    # group, not to each note, so it goes in before the first note after body
    # text - which is also what separates a note group from the prose that
    # resumes below it on pages that carry more than one.
    parts: list[str] = []
    previous = ""
    for block in chapter.blocks:
        xhtml = block_xhtml(block, opts)
        if not xhtml:
            continue
        if block.kind == "note" and previous != "note":
            parts.append('      <hr class="footnote-sep"/>')
        parts.append(xhtml)
        previous = block.kind
    body = "\n".join(parts)
    head = ""
    if standalone:
        head = f"""  <head>
    <meta charset="utf-8"/>
    <title>{esc(chapter.title or opts.title or "—")}</title>
    <link rel="stylesheet" type="text/css" href="../style/book.css"/>
  </head>
"""
    return f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"
      xml:lang="{opts.language}" lang="{opts.language}" dir="rtl">
{head}  <body dir="rtl">
    <section epub:type="chapter">
{body}
    </section>
  </body>
</html>
"""


def preview_html(structure: Structure, opts: RenderOptions,
                 font_files: dict | None = None,
                 asset_bytes: dict[str, bytes] | None = None) -> str:
    """A single self-contained HTML file of the whole book, for looking at in a
    browser. This is the only way to see whether the typography is right before
    it is sealed inside an EPUB, so it gets the same CSS the EPUB gets - and the
    font has to be inlined, since a preview has no font directory to point at.
    """
    import base64
    from dataclasses import replace as dc_replace

    def inline(path):
        mime = {"otf": "font/otf", "ttc": "font/collection"}.get(
            path.suffix.lstrip(".").lower(), "font/ttf")
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{data}"

    faces = font_faces_css(font_files or {}, opts.font_family or "Persian Book",
                           inline)
    assign_anchors(split_chapters(structure.blocks, opts.chapter_break_at))
    preview_opts = dc_replace(opts, chapter_break_at=-1)
    parts_list: list[str] = []
    previous = ""
    assets = asset_bytes or {}
    for b in structure.blocks:
        if b.kind == "figure":
            rel = b.meta.get("rel_src") or ""
            raw = assets.get(rel)
            if raw:
                ext = Path(rel).suffix.lstrip(".").lower() or "png"
                if ext == "jpg":
                    ext = "jpeg"
                b_copy = type(b)(
                    kind=b.kind, spans=b.spans, page=b.page, level=b.level,
                    anchor=b.anchor,
                    meta={**b.meta, "rel_src": f"data:image/{ext};base64,{base64.b64encode(raw).decode('ascii')}"},
                )
                xhtml = block_xhtml(b_copy, preview_opts)
            else:
                xhtml = block_xhtml(b, preview_opts)
        else:
            xhtml = block_xhtml(b, preview_opts)
        if not xhtml:
            continue
        if b.kind == "note" and previous != "note":
            parts_list.append('      <hr class="footnote-sep"/>')
        parts_list.append(xhtml)
        previous = b.kind
    parts = "\n".join(parts_list)
    title_page = titlepage_html(opts)
    if title_page:
        parts = title_page + "\n" + parts
    return f"""<!DOCTYPE html>
<html lang="{opts.language}" dir="rtl">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{esc(opts.title or "preview")}</title>
<style>
{css(opts, faces, structure.paragraph_style)}
body {{ max-width: 38em; margin: 0 auto; padding: 2.5em 1.25em 6em; color: #1b2224; background: #fbfaf7; }}
@media (prefers-color-scheme: dark) {{
  body {{ color: #e9eeef; background: #14191a; }}
  th {{ background: rgba(45, 212, 191, 0.12); }}
}}
</style>
</head>
<body dir="rtl">
{parts}
</body>
</html>
"""


def font_faces_css(font_files: dict, family: str, href_for) -> str:
    """@font-face rules for the faces that were found.

    The URL is supplied by the caller because the same CSS has to work in two
    places with different layouts: inside the EPUB, where the fonts sit in a
    sibling directory, and in the browser preview, where they have to be inlined
    as data URIs to be readable at all.
    """
    style_of = {"regular": "normal", "bold": "normal",
                "italic": "italic", "bold_italic": "italic"}
    blocks = []
    for key, path in font_files.items():
        if not path:
            continue
        weight = "bold" if "bold" in key else "normal"
        fmt = {"ttf": "truetype", "otf": "opentype", "ttc": "collection"}.get(
            path.suffix.lstrip(".").lower(), "truetype")
        blocks.append(
            f"@font-face {{\n"
            f"  font-family: \"{family}\";\n"
            f"  font-style: {style_of.get(key, 'normal')};\n"
            f"  font-weight: {weight};\n"
            f"  src: url(\"{href_for(path)}\") format(\"{fmt}\");\n"
            f"}}")
    return "\n".join(blocks) + ("\n\n" if blocks else "")
