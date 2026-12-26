"""PDF -> structured lines, keeping the typography that structure detection needs.

Extraction is done by Apple's PDFKit, not PyMuPDF. This is not a preference.
PyMuPDF (and poppler) re-order Arabic-script content themselves and get it
wrong: a lam-alef ligature comes back transposed ('تلاش' -> 'تالش'), digit
runs inside an RTL line come out in visual order, and parentheses end up
mis-paired. The PDFs are fine - the glyphs' ToUnicode maps the ligature to
'لا' correctly - so there is nothing to repair in the file, only an extractor
to route around. PDFKit returns the logical order, correct digits, and correct
paren pairing on the same page.

A page that has no text layer, or whose layer cannot be used, is handed to
ocr.py and comes back as the same kind of lines - so a scanned book and a
born-digital one arrive at structure.py in one shape. See that module for the
engine contract; the only thing decided here is *which* pages need it.

This module still does NOT interpret. It reports what is on the page: per-span
font size, family, style flags, bounding box. Heading and footnote inference
happens in structure.py, working from this.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from Foundation import NSRange, NSURL
from Quartz import PDFDocument

from . import ocr

# PDFKit gives a font family plus a face name. The face is the honest signal:
# these legacy Persian fonts carry bogus OS/2 style bits (B Nazanin Bold
# advertises the italic trait), so traits cannot be trusted for weight.
BOLD_PAT = re.compile(r"(bold|black|heavy|semibold|demi)", re.I)
ITALIC_PAT = re.compile(r"(italic|oblique)", re.I)

# kPDFDisplayBoxMediaBox
MEDIA_BOX = 0

# Two line selections belong to the same visual line when their baselines sit
# within this many points of each other.
Y_TOLERANCE = 4.0

# PDFKit cuts a visual line into segments at font boundaries, which on these
# books happens *inside* words as often as between them, and the pieces of a word
# arrive with no separator at all - the word space survives only as a gap in the
# geometry. Measured on the Ibsen body text at size 12, the gap histogram over
# six pages has a clean valley at 1-2pt with 154 breaks at 0pt on the intra-word
# side and a cluster sitting on 3pt on the word-space side, so the threshold has
# to fall inside that valley rather than on top of the 3pt cluster.
SPACE_GAP_RATIO = 0.20
SPACE_GAP_FLOOR = 2.5

# A segment boundary next to one of these is a run split in the middle of a word
# or phrase, never a word gap: punctuation hugs what it follows in RTL just as it
# does in Latin, and a combining mark belongs to the letter before it.
TIGHT = set("«»()[]{}.,،؛؟!:;…") | set("ًٌٍَُِّْٰٕٓٔ")

# Unicode's "I could not decode this glyph", which a text layer should never
# contain - when it does, the extractor gave up mid-word and the text around it
# is not trustworthy either.
REPLACEMENT = "�"


def _is_private_use(ch: str) -> bool:
    cp = ord(ch)
    return (
        0xE000 <= cp <= 0xF8FF
        or 0xF0000 <= cp <= 0xFFFFD
        or 0x100000 <= cp <= 0x10FFFD
    )


def _private_use_codepoints(lines: list["Line"]) -> list[int]:
    """Unique private-use codepoints surfaced by the PDF text layer."""
    return sorted({
        ord(ch)
        for line in lines
        for ch in line.text
        if _is_private_use(ch)
    })


def _layer_defect(lines: list["Line"]) -> str:
    """Why this page's own text layer cannot be used, or "" if it can.

    Two defects, both meaning the same thing: the layer is present, so the page
    is not detected as scanned, and it is still not readable text. Private-use
    codepoints are glyphs the file never mapped to Unicode - a reader shows
    boxes - and U+FFFD is the extractor admitting it could not decode a glyph at
    all. Neither is repairable from inside the layer, which is what makes OCR
    the answer rather than a better guard.
    """
    if _private_use_codepoints(lines):
        return "private-use"
    if any(REPLACEMENT in l.text for l in lines):
        return "replacement"
    return ""


def _defect_detail(lines: list["Line"], kind: str) -> str:
    if kind == "private-use":
        cps = _private_use_codepoints(lines)
        sample = ", ".join(f"U+{cp:04X}" for cp in cps[:8])
        return f"{sample}{'…' if len(cps) > 8 else ''}"
    return "U+FFFD"


@dataclass
class Span:
    text: str
    size: float
    font: str
    flags: int
    bbox: tuple[float, float, float, float]

    @property
    def bold(self) -> bool:
        return bool(BOLD_PAT.search(self.font))

    @property
    def italic(self) -> bool:
        return bool(ITALIC_PAT.search(self.font))


@dataclass
class Line:
    spans: list[Span]
    page: int
    block: int
    bbox: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    page_width: float = 0.0
    page_height: float = 0.0

    @property
    def text(self) -> str:
        return "".join(s.text for s in self.spans)

    @property
    def stripped(self) -> str:
        return self.text.strip()

    @property
    def size(self) -> float:
        """Size of the bulk of the line, by character count - not the max, which
        a single superscript run would skew."""
        counts: Counter[float] = Counter()
        for s in self.spans:
            counts[round(s.size, 1)] += len(s.text)
        return counts.most_common(1)[0][0] if counts else 0.0

    @property
    def dominant(self) -> Span | None:
        return max(self.spans, key=lambda s: len(s.text), default=None)

    @property
    def bold(self) -> bool:
        s = self.dominant
        return bool(s and s.bold)

    @property
    def italic(self) -> bool:
        s = self.dominant
        return bool(s and s.italic)

    @property
    def char_count(self) -> int:
        return sum(len(s.text) for s in self.spans)

    @property
    def x_center(self) -> float:
        return (self.bbox[0] + self.bbox[2]) / 2.0

    @property
    def centered(self) -> bool:
        """Horizontal centering, used as a heading signal. Tolerance is loose
        because RTL justification is ragged on the right by design."""
        if not self.page_width or not self.bbox[2]:
            return False
        return abs(self.x_center - self.page_width / 2.0) < self.page_width * 0.06

    @property
    def font_names(self) -> set[str]:
        return {s.font for s in self.spans}


@dataclass
class Page:
    number: int
    width: float
    height: float
    lines: list[Line]
    defect: str = ""        # why the layer was unusable, "" if it was fine
    ocr: bool = False       # the lines came from OCR, not from the layer
    short_native: bool = False  # sparse valid text on a native (not scanned) leaf

    @property
    def text_chars(self) -> int:
        return sum(l.char_count for l in self.lines)

    @property
    def looks_scanned(self) -> bool:
        """A page with no usable text layer. PDFKit does not surface images, so
        the text layer itself is the signal - which is the one that matters."""
        return self.text_chars < 40 and not self.short_native

    @property
    def unreadable(self) -> bool:
        """Had no layer, or had one that could not be used. Stays true after OCR
        has read the page - the reader is owed the truth about the source."""
        return self.ocr or self.looks_scanned or bool(self.defect)


@dataclass
class Document:
    path: Path
    pages: list[Page]
    total_pages: int
    meta: dict = field(default_factory=dict)
    ocr_pages: int = 0
    ocr_engine: str = ""
    ocr_error: str = ""

    @property
    def lines(self) -> list[Line]:
        return [l for p in self.pages for l in p.lines]

    @property
    def scanned_pages(self) -> int:
        """Pages that arrived with no usable layer - counting the ones OCR then
        read, because the reader is owed the truth about the source even when
        the text is fine."""
        return sum(1 for p in self.pages if p.unreadable)

    @property
    def ocr_missing(self) -> int:
        return sum(1 for p in self.pages if p.unreadable and not p.ocr)

    def size_histogram(self) -> Counter:
        h: Counter[float] = Counter()
        for l in self.lines:
            h[l.size] += l.char_count
        return h

    def body_size(self) -> float:
        """The size carrying the most characters - the running text."""
        h = self.size_histogram()
        return h.most_common(1)[0][0] if h else 0.0

    def is_born_digital(self) -> bool:
        if not self.pages:
            return False
        return self.scanned_pages / len(self.pages) < 0.5

    def arabic_letters(self) -> tuple[int, int]:
        """(Arabic yeh/kaf, Persian yeh/kaf) over the whole layer.

        A text layer typed on an Arabic keyboard, or run through one, inverts
        the ratio that Persian prose always has. On the book this was measured
        against it was 871 against 83,848. Nothing downstream repairs this -
        normalization deliberately leaves the two letter pairs alone, because
        they are genuinely different characters - so the honest move is to say
        so rather than to silently correct a spelling.
        """
        text = "".join(l.text for l in self.lines)
        arabic = text.count("ي") + text.count("ى") + text.count("ك")
        persian = text.count("ی") + text.count("ک")
        return arabic, persian

    def summary(self) -> str:
        """Stats only. Never dumps book text, so it is safe to print anywhere."""
        if not self.pages:
            return f"{self.path.name}: no pages read"
        h = self.size_histogram()
        top = ", ".join(f"{s}->{n}" for s, n in h.most_common(5))
        read_how = ""
        if self.ocr_pages:
            read_how = f", {self.ocr_pages} by {Path(self.ocr_engine).name}"
        return (
            f"{self.path.name}: {self.total_pages} pages "
            f"({len(self.pages)} read{read_how}), "
            f"{'born-digital' if self.is_born_digital() else 'scanned'}, "
            f"body={self.body_size()}, "
            f"{len(self.lines)} lines, sizes[{top}]"
        )


def _page_meta(doc) -> dict:
    try:
        attrs = doc.documentAttributes() or {}
    except Exception:
        return {}
    out = {}
    for src, dst in (("Title", "title"), ("Author", "author"),
                     ("Subject", "subject")):
        v = attrs.get(src)
        if v:
            out[dst] = str(v)
    return out


def _line_bbox(page, loc: int, length: int, page_height: float):
    """Bounding box for a character range, converted to top-left origin so the
    geometry matches how a reader thinks about a page."""
    sel = page.selectionForRange_(NSRange(loc, length))
    if sel is None:
        return (0.0, 0.0, 0.0, 0.0)
    r = sel.boundsForPage_(page)
    if r is None or (r.size.width == 0 and r.size.height == 0):
        return (0.0, 0.0, 0.0, 0.0)
    top = page_height - (r.origin.y + r.size.height)
    bottom = page_height - r.origin.y
    return (float(r.origin.x), float(top),
            float(r.origin.x + r.size.width), float(bottom))


def _char_fonts(attr, n: int) -> list:
    """Per-character (size, face) from the run list. A run can span many lines,
    so the font has to be carried down to the character before lines are cut."""
    fonts: list = [None] * n

    def collect(attrs, r, _stop):
        f = attrs.get("NSFont")
        spec = (float(f.pointSize()) if f else 0.0,
                str(f.fontName()) if f else "")
        for i in range(max(0, int(r.location)),
                       min(int(r.location + r.length), n)):
            fonts[i] = spec

    attr.enumerateAttributesInRange_options_usingBlock_(NSRange(0, n), 0, collect)

    last = (0.0, "")
    for i in range(n):
        if fonts[i] is None:
            fonts[i] = last
        else:
            last = fonts[i]
    return fonts


def _segments(page, n: int) -> list[dict]:
    """One entry per line selection, with ranges contained in a wider selection
    already dropped.

    `selectionsByLine()` is the right line API - `string()`'s newlines separate
    runs, not visual lines. But it reports a decorated line several times over,
    a wide selection plus degenerate sub-ranges of it, so the contained ones are
    discarded here.
    """
    sel = page.selectionForRange_(NSRange(0, n))
    getter = getattr(sel, "selectionsByLine", None) if sel is not None else None
    if getter is None:
        return []

    by_line = getter()
    raw: list[dict] = []
    for i in range(by_line.count()):
        ln = by_line.objectAtIndex_(i)
        text = str(ln.string() or "")
        if not text.strip():
            continue
        r = ln.rangeAtIndex_onPage_(0, page)
        loc, length = int(r.location), int(r.length)
        if loc < 0 or loc >= n or length <= 0:
            continue
        b = ln.boundsForPage_(page)
        if b is None:
            continue
        raw.append({
            "loc": loc,
            "len": min(length, n - loc),
            "text": text,
            "x0": float(b.origin.x),
            "x1": float(b.origin.x + b.size.width),
            "y0": float(b.origin.y),
            "y1": float(b.origin.y + b.size.height),
        })

    keep = []
    for i, x in enumerate(raw):
        contained = any(
            j != i
            and o["loc"] <= x["loc"]
            and x["loc"] + x["len"] <= o["loc"] + o["len"]
            and (o["len"] > x["len"] or j < i)
            for j, o in enumerate(raw)
        )
        if not contained:
            keep.append(x)
    return keep


def _bands(segments: list[dict]) -> list[list[dict]]:
    """Group segments that share a baseline, then restore logical order.

    PDFKit hands the selections back in logical reading order, which grouping by
    baseline destroys - so each band is put back in ascending character order.
    Bands themselves run from the top of the page down.
    """
    ordered = sorted(segments, key=lambda s: -s["y1"])
    bands: list[list[dict]] = []
    cur: list[dict] = []
    for s in ordered:
        if cur and cur[0]["y1"] - s["y1"] > Y_TOLERANCE:
            bands.append(cur)
            cur = []
        cur.append(s)
    if cur:
        bands.append(cur)
    for band in bands:
        band.sort(key=lambda s: s["loc"])
    return bands


def _band_bbox(band: list[dict], page_height: float):
    x0 = min(s["x0"] for s in band)
    x1 = max(s["x1"] for s in band)
    y0 = min(s["y0"] for s in band)
    y1 = max(s["y1"] for s in band)
    return (x0, page_height - y1, x1, page_height - y0)


def _interval_gap(a, b) -> float:
    """Horizontal whitespace between two boxes; zero when they overlap."""
    return max(0.0, max(a[0], b[0]) - min(a[1], b[1]))


def _band_spans(band: list[dict], fonts: list, n: int, bbox) -> list[Span]:
    """Concatenate a band's segments into styled spans.

    PDFKit separates words within a selection with the same "\\n" it uses for
    run boundaries, so a dropped newline between two non-space characters has to
    come back as a space - otherwise 'نمایشنامه ای در پنج پرده' extracts as
    'نمایشنامهایدرپنجپرده'.
    """
    spans: list[Span] = []
    prev_box = None
    for seg in band:
        text = seg["text"]
        pairs: list[tuple[str, object]] = []
        for k, ch in enumerate(text):
            i = seg["loc"] + k
            spec = fonts[i] if 0 <= i < n else None
            if ch == "\n":
                prev = text[k - 1] if k else ""
                nxt = text[k + 1] if k + 1 < len(text) else ""
                if prev and nxt and not prev.isspace() and not nxt.isspace():
                    pairs.append((" ", pairs[-1][1] if pairs else spec))
                continue
            pairs.append((ch, spec))
        if not pairs:
            continue
        prev = spans[-1] if spans else None
        box = (seg["x0"], seg["x1"])
        if (prev is not None and prev_box is not None
                and not prev.text[-1].isspace() and not pairs[0][0].isspace()
                and prev.text[-1] not in TIGHT and pairs[0][0] not in TIGHT
                and _interval_gap(prev_box, box)
                > max(SPACE_GAP_FLOOR, prev.size * SPACE_GAP_RATIO)):
            spans.append(Span(text=" ", size=prev.size, font="", flags=0,
                              bbox=bbox))
        prev_box = box
        i = 0
        while i < len(pairs):
            spec = pairs[i][1] or (0.0, "")
            j = i + 1
            while j < len(pairs) and (pairs[j][1] or (0.0, "")) == spec:
                j += 1
            spans.append(Span(text="".join(c for c, _ in pairs[i:j]),
                              size=spec[0], font=spec[1], flags=0, bbox=bbox))
            i = j
    return spans


def _lines_by_newline(text: str, fonts: list, n: int, page, index: int,
                      width: float, height: float, block_ids: dict) -> list[Line]:
    """Fallback for pages where line selections are unavailable: cut on the
    newlines PDFKit emits between runs. Worse, but better than nothing."""
    lines: list[Line] = []
    offset = 0
    for raw in text.split("\n"):
        start, end = offset, offset + len(raw)
        offset = end + 1
        if not raw.strip():
            continue

        spans: list[Span] = []
        i = start
        while i < end:
            spec = fonts[i] if i < n else (0.0, "")
            j = i + 1
            while j < end and (fonts[j] if j < n else (0.0, "")) == spec:
                j += 1
            spans.append(Span(text=text[i:j], size=spec[0], font=spec[1],
                              flags=0, bbox=(0.0, 0.0, 0.0, 0.0)))
            i = j

        bbox = _line_bbox(page, start, end - start, height)
        for s in spans:
            s.bbox = bbox

        bkey = block_ids.setdefault((index, round(bbox[1], 1)), len(block_ids))
        lines.append(Line(spans=spans, page=index, block=bkey, bbox=bbox,
                          page_width=width, page_height=height))
    return lines


def _extract_page(page, index: int, block_ids: dict) -> Page:
    media = page.boundsForBox_(MEDIA_BOX)
    width = float(media.size.width) if media else 0.0
    height = float(media.size.height) if media else 0.0

    attr = page.attributedString()
    if attr is None:
        return Page(number=index, width=width, height=height, lines=[])
    n = attr.length()
    if n == 0:
        return Page(number=index, width=width, height=height, lines=[])

    fonts = _char_fonts(attr, n)

    lines: list[Line] = []
    for band in _bands(_segments(page, n)):
        bbox = _band_bbox(band, height)
        spans = _band_spans(band, fonts, n, bbox)
        if not "".join(s.text for s in spans).strip():
            continue
        bkey = block_ids.setdefault((index, round(bbox[1], 1)), len(block_ids))
        lines.append(Line(spans=spans, page=index, block=bkey, bbox=bbox,
                          page_width=width, page_height=height))

    if not lines:
        lines = _lines_by_newline(str(attr.string()), fonts, n, page, index,
                                  width, height, block_ids)

    return Page(number=index, width=width, height=height, lines=lines,
                defect=_layer_defect(lines))


def open_readable_pdf(path: Path):
    doc = PDFDocument.alloc().initWithURL_(NSURL.fileURLWithPath_(str(path)))
    if doc is None:
        raise ValueError(f"{path.name}: could not be opened")
    if doc.isLocked():
        raise ValueError(f"{path.name} is password protected")
    if not doc.allowsCopying():
        raise ValueError(f"{path.name}: this PDF does not permit copying its contents")
    return doc


def extract_pdf(path: str | Path, max_pages: int | None = None,
                sort: bool = False, use_ocr: bool = True,
                ocr_dpi: int = ocr.DPI, progress=None, *, probe_only: bool = False) -> Document:
    """Read a PDF into positioned lines.

    max_pages bounds the work - useful for probing a large book without paying
    to process all of it. `sort` is accepted for call compatibility; PDFKit
    already returns reading order, so it is ignored.

    A page that arrives with no usable text layer is read by OCR instead of
    being dropped - `use_ocr=False` keeps the old behaviour for a caller that
    wants it. `progress(done, total)` is called once per page OCR'd and once at
    the end, because on a scanned book that pass is the slow part by an order
    of magnitude.
    """
    del sort
    path = Path(path)
    doc = open_readable_pdf(path)

    total = int(doc.pageCount())
    limit = total if max_pages is None else min(max_pages, total)
    block_ids: dict = {}
    pages: list[Page] = []
    # Only the pages that need re-reading keep their PDFKit object, so a long
    # book is not held live twice over for the sake of the ones that do.
    pending: dict[int, object] = {}

    for i in range(limit):
        page = doc.pageAtIndex_(i)
        if page is None:
            raise RuntimeError(
                f"{path.name}: PDFKit returned no page object for page {i + 1}"
            )
        try:
            extracted = _extract_page(page, i, block_ids)
        except Exception as exc:
            raise RuntimeError(
                f"{path.name}: failed to extract page {i + 1}: {exc}"
            ) from exc
        pages.append(extracted)

    # A title leaf can be perfectly readable with fewer than forty characters.
    # Conversely a full-page scan may have only a selectable folio. Inspect the
    # actual page objects before using the sparse-text heuristic to request OCR.
    sparse = [p for p in pages if not p.defect and 0 < p.text_chars < 40]
    if sparse:
        import pypdfium2 as pdfium
        from ketab_ocr.book.source import _is_scan
        with pdfium.PdfDocument(str(path)) as raw:
            for leaf in sparse:
                raw_page = raw[leaf.number]
                try:
                    w, h = raw_page.get_size()
                    leaf.short_native = w > 0 and h > 0 and not _is_scan(raw_page, w * h)
                finally:
                    raw_page.close()
    if use_ocr:
        pending = {p.number: doc.pageAtIndex_(p.number) for p in pages if p.unreadable}

    if not use_ocr:
        if not probe_only:
            _refuse_boxed(pages)
        read, engine, problem = 0, "", ""
    elif pending:
        read, engine, problem = _ocr_pages(pending, pages, block_ids,
                                           ocr_dpi, progress)
    else:
        read, engine, problem = 0, "", ""

    return Document(path=path, pages=pages, total_pages=total,
                    meta=_page_meta(doc), ocr_pages=read, ocr_engine=engine,
                    ocr_error=problem)


# --------------------------------------------------------------------------
# OCR for the pages that need it.
#
# Everything below is the bridge between ocr.py's positioned text and the Line
# objects the rest of the program already understands. It lives here rather
# than in ocr.py so that module stays ignorant of the document model, and it
# runs after the whole file has been read because the point size of OCR'd text
# has to be estimated - and that estimate is calibrated against the pages which
# did have a layer.
# --------------------------------------------------------------------------

# A line's ink runs from the top of the ascenders to the bottom of the
# descenders, about a fifth taller than the nominal size it was set in. When the
# book has any born-digital pages the factor is measured from those; this is the
# fallback for a book with none.
_INK_TO_SIZE = 1 / 1.2


def _refuse_boxed(pages: list[Page]) -> None:
    """Fail, when OCR is unavailable, on a page whose layer is present but wrong.

    The distinction is deliberate. A page with no layer at all is the plate or
    the scan, and it was being dropped before any of this existed - with no OCR
    there is still nothing better to do than drop it now. A page whose layer
    exists and holds unmapped glyphs is different: dropping it loses real text
    and keeping it puts boxes in the reader's book, so the conversion stops and
    names the page instead of choosing either.
    """
    for page in pages:
        if not page.defect:
            continue
        raise ValueError(
            f"{page.number + 1}: text layer is not readable "
            f"({page.defect} {_defect_detail(page.lines, page.defect)}) and "
            "OCR did not replace this text; select a working OCR engine"
        )


def _size_scale(pages: list[Page], readings: dict[int, object]) -> float:
    """The factor that turns OCR ink height into an approximate point size.

    Tesseract reports where the ink is, not what size the type was set in, so
    something has to convert one into the other - and the sizes have to be
    roughly right or the heading detector will treat a caption as a chapter
    title. Where the book has pages with a real layer, the factor is measured
    from the book itself: the type size those pages are actually set in, over
    the median ink height of the pages that were OCR'd.

    Clamped, because the estimate is only as good as its premise. If the OCR'd
    pages are all photo plates then their median ink height belongs to captions,
    not to paragraphs, and an unclamped ratio would size the book's text against
    the wrong baseline - badly enough to invent headings.
    """
    heights = sorted(l.box[3] - l.box[1]
                     for reading in readings.values() for l in reading.lines)
    if not heights:
        return _INK_TO_SIZE
    ink = heights[len(heights) // 2]
    if ink <= 0:
        return _INK_TO_SIZE

    typeset: Counter[float] = Counter()
    for page in pages:
        if page.ocr or page.unreadable:
            continue
        for line in page.lines:
            typeset[line.size] += line.char_count
    if not typeset:
        return _INK_TO_SIZE
    return min(1.2, max(0.5, typeset.most_common(1)[0][0] / ink))


def _ocr_line(read, index: int, width: float, height: float, scale: float,
              block_ids: dict) -> Line:
    """One OCR line as a Line. There is no font to name, so no span is bold or
    italic - which is honest: the weight was never read, and inventing one would
    feed the heading detector a signal that is not there."""
    x0, y0, x1, y1 = read.box
    bbox = (x0, y0, x1, y1)
    span = Span(text=read.text, size=round(max(1.0, (y1 - y0) * scale), 1),
                font="", flags=0, bbox=bbox)
    bkey = block_ids.setdefault((index, round(y0, 1)), len(block_ids))
    return Line(spans=[span], page=index, block=bkey, bbox=bbox,
                page_width=width, page_height=height)


def _ocr_pages(pending: dict[int, object], pages: list[Page], block_ids: dict,
               dpi: int, progress=None) -> tuple[int, str, str]:
    """Read the pages that had no usable layer, in place. Returns (pages read,
    engine, what went wrong if nothing could be read)."""
    total = len(pending)
    engine = ocr.find_tesseract()
    if engine is None:
        _refuse_boxed(pages)
        return 0, "", "tesseract-missing"

    by_index = {p.number: p for p in pages}
    readings: dict[int, object] = {}
    failed = 0
    for done, index in enumerate(sorted(pending)):
        if progress:
            progress(done, total)
        try:
            readings[index] = ocr.read_page(pending[index], dpi=dpi)
        except ocr.OcrError:
            failed += 1
    if progress:
        progress(total, total)

    scale = _size_scale(pages, readings)
    read = 0
    for index in sorted(readings):
        reading = readings[index]
        if not reading.lines:
            continue
        page = by_index[index]
        page.lines = [_ocr_line(l, index, page.width, page.height, scale,
                                block_ids) for l in reading.lines]
        page.ocr = True
        read += 1

    return read, engine, ("ocr-failed" if failed and not read else "")


@dataclass
class LayerSample:
    page: int                 # 1-based, the way a reader counts
    agreement: float
    layer_chars: int
    ocr_chars: int
    note: str = ""


def check_layer(path: str | Path, sample: int = 5, dpi: int = ocr.DPI,
                min_chars: int = 200) -> list[LayerSample]:
    """Re-OCR sample pages that already have a layer and compare the readings.

    docs/EXTRACTION_AND_OCR.md calls this the only honest test of an incoming
    layer, and it is right: any heuristic for "is this layer any good" can be
    satisfied by a layer that is quietly wrong, and the only thing that cannot
    is the text itself. It stays a diagnostic rather than a pipeline step
    because it doubles the cost of every page it looks at.
    """
    path = Path(path)
    engine = ocr.find_tesseract()
    if engine is None:
        raise ValueError("tesseract is not installed")
    doc = open_readable_pdf(path)

    block_ids: dict = {}
    candidates: list[tuple[int, object, Page]] = []
    for i in range(int(doc.pageCount())):
        page = doc.pageAtIndex_(i)
        if page is None:
            continue
        got = _extract_page(page, i, block_ids)
        if got.unreadable or got.text_chars < min_chars:
            continue
        candidates.append((i, page, got))
    if not candidates:
        return []

    step = max(1, len(candidates) // max(1, sample))
    out: list[LayerSample] = []
    for index, page, got in candidates[::step][:sample]:
        layer_text = " ".join(l.text for l in got.lines)
        try:
            read = ocr.read_page(page, dpi=dpi)
        except ocr.OcrError as exc:
            out.append(LayerSample(index + 1, 0.0, len(layer_text), 0, str(exc)))
            continue
        ocr_text = " ".join(l.text for l in read.lines)
        out.append(LayerSample(
            page=index + 1,
            agreement=ocr.similarity(layer_text, ocr_text),
            layer_chars=len(layer_text),
            ocr_chars=len(ocr_text),
        ))
    return out
