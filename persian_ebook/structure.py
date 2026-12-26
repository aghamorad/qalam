"""Lines -> blocks: headings, paragraphs, poetry, footnotes.

This is where extraction stops reporting and starts interpreting. The signals
are deliberately few and boring, because every RTL PDF is laid out a little
differently and a clever rule that fires on one book will wreck another:

  size tiers    the load-bearing signal. A page's sizes cluster hard, and every
                cluster above the body size is a heading level. Weight is NOT
                reliable here - these legacy Persian fonts set the bold flag on
                ordinary body text (verified on the Mostazmi article, where the
                whole body carries it), so bold only breaks ties.
  markers       conventional section labels and numbered headings catch
                body-sized headings that typography alone cannot distinguish.
  geometry      vertical gaps separate paragraphs; geometry is deliberately
                not asked to infer more than the PDF consistently tells us.
  repetition    a line that recurs at the same height across many pages is a
                running head or a folio, and belongs in the bin, not the EPUB.

Nothing here reads the whole book at once, and the output is a block list that
render.py can walk without knowing anything about PDFs.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .extract import Document, Line, Span

# A line is a heading candidate if it carries a size at least this much larger
# than the body text.
#
# The ratio is high because on a scanned book the text layer's point size is not
# a design decision, it is per-line measurement jitter. Measured on TarikhShafahi
# (547pp, OCR layer): one body paragraph reports 6.0, 6.4, 6.8, 7.2, 7.9 ... down
# the same column, and book-wide the line counts by size decay smoothly from the
# body size with no mode and no gap above it - 965 lines at 1.01x, 214 at 1.12x,
# 123 at 1.14x, ... So a low ratio does not find a heading tier, it slices a tail
# off the noise. At 1.12 this book produced 578 "headings", 524 of them ordinary
# 84-98 character prose lines mid-page; the genuine titles begin at 1.45x. 1.35
# sits in the empty band between the two, and still admits the 1.42x and 1.83x
# headings of a born-digital book, where sizes are exact and mean something.
HEADING_RATIO = 1.35

# A heading is a label, not a sentence. Body prose lines on the book above run
# 84-98 characters; nothing that long is a heading whatever its size says.
HEADING_MAX_CHARS = 80

# And a lower bound, for the same reason read the other way: a one- or two-character
# line is a stray folio digit, a bullet, or OCR debris. No book titles a chapter "و".
HEADING_MIN_CHARS = 3

# The note area is found by walking up from the foot of the page while the gaps
# stay within this multiple of the page's median leading; the first wider gap is
# the top of the block. A page with too few lines to have a median leading is
# measured against this multiple of the body size instead.
NOTE_GAP_RATIO = 2.0
NOTE_SEPARATION_RATIO = 2.5

# The note number is what decides it, not the point size. On TarikhShafahi the
# OCR layer's size is per-line jitter, so it does not separate a note from the
# body: the note continuation at the foot of page 18 measures 0.74x while the
# fourth line of an ordinary paragraph on page 65 measures 0.78x. Measured over
# the book, accepting a foot-of-page block on size alone took 110 blocks of
# which some 60 were body prose - interview questions, plate captions, a page
# whose every line the OCR happened to record small. The number is read off the
# top line, and it costs the note continuations whose number stayed on the
# previous page; that is the cheaper error, because an undetected note still
# reads as text while a false one mangles the paragraph it lands in.
#
# "۱." and "۱ " are both used in this book. The space form is held to a single
# digit so that a line opening on a year ("۱۳۶۸ در دانشگاه...") is not a note.
NOTE_MARKER = re.compile(
    r"^(?:[۰-۹0-9]{1,2}\s*[.\-–)]\s*|[۱-۹]\s+)\S")
NOTE_MARKER_MIN_CHARS = 12

# Below this much text the block is a fragment - a stray figure number, a caption
# tail - and not a note.
NOTE_MIN_CHARS = 30

# A note is a note *to a body above it on the same page*, so a page without one
# cannot have any. The plate pages of this book carry a caption or two of OCR
# noise and nothing else; the shortest page that really holds a note runs 18
# lines, against 5 on the noisiest plate page.
NOTE_MIN_PAGE_LINES = 10

# Repeated at this many pages, a line is a running head or a folio.
RUNNING_HEAD_MIN_PAGES = 3

# A page carrying this little of what a typical page carries is a photo plate.
PLATE_SHARE = 0.25

# Explicit heading markers, for the many books whose headings are body-sized.
HEADING_PATTERNS = [
    re.compile(r"^(فصل|بخش|گفتار|دفتر|پیشگفتار|پیش‌گفتار|مقدمه|دیباچه|ضمیمه|"
               r"کتابنامه|منابع|نمایه|پیوست|نتیجه)\b"),
    re.compile(r"^[۰-۹0-9]+[.‌\-–]\s*[^۰-۹0-9]"),
    re.compile(r"^[۰-۹0-9]+(\.[۰-۹0-9]+)+\s"),
    re.compile(r"^[۰-۹0-9]+\)\s"),
    re.compile(r"^(?:[IVXLC]+)\.\s"),
]

# A line that is nothing but a folio.
FOLIO = re.compile(r"^[۰-۹0-9]{1,4}$")

# RTL sentences end with one of these, which is a soft paragraph break.
SENTENCE_END = ".:!?؟!…»"

# `endswith` takes a *set* of endings as a tuple and never as a string: handing
# it the string above tests for that whole nine-character literal, which no line
# has ever ended with, so the sentence-end rule below never fired once on a
# 547-page book.
SENTENCE_ENDS = tuple(SENTENCE_END)

# A paragraph break is marked one of two ways and a book uses one of them
# throughout: a first-line indent, or a little extra space between paragraphs.
# Which one is measured per book rather than assumed - see
# `_document_paragraph_style`.
PARAGRAPH_INDENT_EM = 1.0

# How much more than the page's normal leading the gap before a line has to be
# to count as a paragraph break. The two populations are well separated on a
# real book: on TarikhShafahi (547pp) 8,272 consecutive line pairs sat below
# 1.75x the page's median gap and 1,616 above 2.75x, with a nearly empty valley
# between them. The old threshold was 1.6x, which is inside the first population
# - it opened a new paragraph at ordinary leading jitter and cut 56% of the
# book's paragraphs in half.
PARAGRAPH_GAP_RATIO = 2.2

# And a gap this much larger again is a section break rather than a paragraph
# one, worth a little air of its own.
SECTION_GAP_RATIO = 5.0

# A size change marks a paragraph break only when it is a change of type size,
# not the jitter between two lines of one paragraph. The old tolerance was `max(
# 0.6, body * 0.08)` - 0.6pt at this book's body size - which sits inside the
# noise: TarikhShafahi's line sizes are one bell 6.2-7.5pt wide, and the rule
# fired 568 times on it, every one a mid-paragraph sentence ending. 1.5pt, or
# 18% of the body, clears that whole bell while staying below the smallest step
# between two real type sizes.
SIZE_BREAK_PT = 1.5
SIZE_BREAK_RATIO = 0.18


@dataclass
class Block:
    kind: str                     # h1 h2 h3 p poem note caption rule
    spans: list[Span]
    page: int
    level: int = 0
    # Filled in by the renderer, which owns the ids the table of contents
    # points at; structure detection has no opinion about them.
    anchor: str = ""
    meta: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return " ".join("".join(s.text for s in self.spans).split())

    @property
    def char_count(self) -> int:
        return sum(len(s.text) for s in self.spans)

    def runs(self) -> list[tuple[str, bool, bool, bool]]:
        """Adjacent spans collapsed into (text, bold, italic, superscript)."""
        out: list[list] = []
        for s in self.spans:
            key = (bool(s.bold), bool(s.italic), False)
            if out and out[-1][0] == key:
                out[-1][1] += s.text
            else:
                out.append([key, s.text])
        return [(t, k[0], k[1], k[2]) for k, t in out]


@dataclass
class Structure:
    blocks: list[Block]
    body_size: float
    stats: dict = field(default_factory=dict)
    # "indent" or "space": how this book marks a paragraph break. Measured from
    # the pages, not assumed - see `_document_paragraph_style`.
    paragraph_style: str = "indent"

    def outline(self) -> list[tuple[int, str, str]]:
        """(level, kind, text) for every heading - the cheap way to eyeball a
        book's structure without reading it."""
        return [(b.level, b.kind, b.text) for b in self.blocks
                if b.kind.startswith("h") or b.kind == "caption"]

    def counts(self) -> Counter:
        return Counter(b.kind for b in self.blocks)


def _is_persian_digits(s: str) -> bool:
    return bool(s) and all("۰" <= c <= "۹" or "0" <= c <= "9" or c in ". "
                           for c in s)


def _heading_level(size: float, tiers: list[float]) -> int:
    """Map a size onto a heading level by rank among the heading tiers."""
    for i, t in enumerate(tiers):
        if abs(size - t) < 0.05:
            return min(i + 1, 3)
    return 3


def _size_tiers(doc: Document) -> list[float]:
    """Distinct sizes above the body size, largest first, capped at three."""
    body = doc.body_size()
    hist = doc.size_histogram()
    # Only sizes carrying real text count - a stray oversized glyph is not a tier.
    big = sorted((s for s, n in hist.items()
                  if s >= body * HEADING_RATIO and n >= 8), reverse=True)
    # Collapse near-identical sizes (45.0 and 45.2 are one tier).
    out: list[float] = []
    for s in big:
        if not out or abs(out[-1] - s) > 0.6:
            out.append(s)
    return out[:3]


# Bracket and pipe furniture that OCR glues onto a running head, alongside the
# folio, so that the same chapter's head does not look like a new one per page.
_HEAD_FURNITURE = str.maketrans({c: " " for c in "[]()«»|/\\"})

# The bands at the top and bottom of a page where a running head or folio lives.
_HEAD_TOP = 0.13
_HEAD_BOTTOM = 0.86


def _head_key(text: str) -> str:
    """A running head reduced to the part that identifies its chapter.

    On the book this was tuned against the raw lines are
    '][ تاریخ شفاهی سیاست خارجی جمهوری اسلامی ایران', ']0 تاریخ شفاهی ...',
    '1 تاریخ شفاهی ...' - one running head, three spellings, because the OCR
    layer welds a different piece of the folio onto it each page. Digits and
    bracket furniture come off so those compare equal.
    """
    t = text.translate(_HEAD_FURNITURE)
    t = re.sub(r"[۰-۹0-9]+", " ", t)
    return " ".join(t.split())


def _can_have_header(lines: list[Line]) -> bool:
    # Do not discard the only meaningful line on a leaf as page furniture.
    meaningful = (ln for ln in lines if ln.stripped and not FOLIO.fullmatch(ln.stripped))
    return next(meaningful, None) is not None and next(meaningful, None) is not None


def _running_heads(doc: Document) -> tuple[set[str], dict[int, str], str]:
    """Find the running heads, and the chapters they name.

    Returns (keys to drop, {page: chapter title}, the book's own title). A
    running head is dropped
    everywhere it appears - it is furniture, not prose. But a running head that
    *changes* is the most honest chapter marker a Persian interview book offers:
    each interview carries its own title across the top of every page it
    occupies, so the pages between two changes are exactly one chapter. The
    size-based heading rule cannot see this at all, which is why a book like this
    came out as a single 547-page block with 578 pieces of false structure in it.
    """
    pages = max(1, len(doc.pages))
    threshold = max(2, min(RUNNING_HEAD_MIN_PAGES, pages // 3))

    # Candidates: short lines in the head/foot band of their page.
    per_page: dict[int, list[tuple[str, str]]] = defaultdict(list)
    hits: dict[str, set[int]] = defaultdict(set)
    # A running head needs a body to run above. One-line plates or repeated
    # index cards may resemble numbered headers but that line is the content.
    has_body = {p.number for p in doc.pages if _can_have_header(p.lines)}
    for line in doc.lines:
        if line.page not in has_body:
            continue
        t = line.text.strip()
        if not t or len(t) > 90 or not line.page_height:
            continue
        y = line.bbox[1] / line.page_height
        if y > _HEAD_TOP and y < _HEAD_BOTTOM:
            continue
        key = _head_key(t)
        if not key:
            continue
        per_page[line.page].append((key, t))
        hits[key].add(line.page)

    recurring = {k for k, ps in hits.items() if len(ps) >= threshold}

    # The key on the most pages is the book's own title, repeated on every page
    # regardless of chapter. It names no chapter, so it is dropped as a marker
    # while still being dropped as furniture.
    book_title = max(recurring, key=lambda k: (len(hits[k]), len(k)),
                     default="")

    # Group the pages that carry the same head. The comparison drops spaces,
    # because OCR does not spell one head the same way twice: this book's heads
    # come back as 'دولت اصلاحات وادادگی را ...' and 'دولت اصلاحات واداد گی را ...'
    # on alternating pages, so an exact comparison re-opens the same chapter on
    # every page - nine identical h1s in a row, which is how a 12-chapter book
    # came out declaring 25.
    groups: list[tuple[int, list[str]]] = []   # (first page, spellings seen)
    for page in sorted(per_page):
        # Prefer the longest recurring key on the page: the chapter title, not
        # the stray fragment of folio that survived normalisation.
        keys = sorted({k for k, _ in per_page[page] if k in recurring},
                      key=len, reverse=True)
        chosen = next((k for k in keys if k != book_title and len(k) >= 8), "")
        if not chosen:
            continue
        form = chosen.replace(" ", "")
        if groups and groups[-1][1][0].replace(" ", "") == form:
            groups[-1][1].append(chosen)
        else:
            groups.append((page, [chosen]))

    # Title each chapter with its most complete spelling, not whichever variant
    # happened to land on the opening page.
    chapter_starts: dict[int, str] = {
        page: max(spellings, key=len) for page, spellings in groups
    }
    return recurring, chapter_starts, book_title


def _page_note_lines(lines: list[Line], body: float,
                     med_gap: float) -> set[int]:
    """Indices of the lines on one page that are footnotes.

    A footnote area is defined by where it sits and how it is set: a block of
    smaller type at the foot of the page, under a gap wider than ordinary
    leading. Both halves are needed on a scanned book. Size alone is not enough,
    because the OCR layer's point size is per-line jitter - one body paragraph
    reports 6.0, 6.4, 6.8, 7.2 down a single column, and across the book the
    jitter overlaps the notes. Position alone is not enough either, because the
    last lines of a page sit at the foot whatever they are.

    So the block is found from the foot upwards: start at the page's last line
    and climb while the gap to the line above stays within ordinary leading. The
    climb stops at the wider gap this design leaves between the body and its
    notes. That block is a note area when its first line carries a note number.

    Returns indices into `lines`. An empty set is the common answer.
    """
    if len(lines) < NOTE_MIN_PAGE_LINES:
        return set()
    # A folio at the foot of the page is small type sitting in the note area and
    # is not a note; the running heads are at the other end and cannot reach it.
    keep = [(i, l) for i, l in enumerate(lines)
            if l.bbox[2] > l.bbox[0] and l.text.strip()
            and not FOLIO.match(l.text.strip())]
    if len(keep) < 2:
        return set()

    # A page too short to have a median leading - two lines, one gap - is
    # measured against the body size instead, which is what the note has to be
    # set off from anyway.
    threshold = (med_gap * NOTE_GAP_RATIO if med_gap > 0
                 else body * NOTE_SEPARATION_RATIO)
    run = [keep[-1]]
    for k in range(len(keep) - 1, 0, -1):
        if _media_gap(keep[k - 1][1], keep[k][1]) > threshold:
            break
        run.append(keep[k - 1])
    # A page that is one block has no note area on it: either the whole page is
    # the body, or the whole page is set in the smaller type. Neither is a
    # footnote to anything above it.
    if len(run) == len(keep):
        return set()
    run.reverse()

    # The number is read off the top of the block.
    first = run[0][1].text.strip()
    text = "".join(l.text for _, l in run)
    if len(text.strip()) < NOTE_MIN_CHARS:
        return set()
    if not (len(first) >= NOTE_MARKER_MIN_CHARS
            and NOTE_MARKER.match(first) is not None):
        return set()
    return {i for i, _ in run}


def _typical_measure(lines: list[Line], body: float) -> float:
    """Width of a full body-text line on this page, for telling a label from a
    sentence. A heading stops short of the measure; body prose fills it."""
    widths = sorted(
        l.bbox[2] - l.bbox[0] for l in lines
        if l.bbox[2] > l.bbox[0] and abs(l.size - body) <= max(0.6, body * 0.08)
    )
    if not widths:
        return 0.0
    return widths[min(len(widths) - 1, int(len(widths) * 0.75))]


def _looks_like_heading(line: Line, body: float, tiers: list[float],
                        measure: float = 0.0) -> bool:
    """Is this line a heading rather than a line of prose?

    Two independent things have to agree, because on a scanned book neither is
    trustworthy on its own. Size alone promoted 524 prose lines on the book this
    was tuned against; shape alone would promote every short last line of a
    paragraph. Size decides *which* lines are candidates, shape vetoes the ones
    that are plainly sentences.
    """
    if line.char_count > HEADING_MAX_CHARS:
        return False
    t = line.text.strip()
    if len(t) < HEADING_MIN_CHARS:
        return False

    # A long line is prose no matter what the size says - the OCR layer's sizes
    # jitter, and a body line that jitters upward is still a body line.
    width = line.bbox[2] - line.bbox[0]
    short = bool(measure) and width < measure * 0.72

    if line.size >= body * HEADING_RATIO:
        # A genuine size jump, small enough to be a label. Requiring brevity as
        # well keeps the size rule from firing on a long line whose size drifted
        # up, which is the failure this whole function exists to avoid.
        return line.char_count <= HEADING_MAX_CHARS

    if _is_persian_digits(t):
        return False
    # Markers catch headings set at body size. They have to be short - a
    # numbered *footnote* ('۵- درباره افراد مصاحبهشونده ...') opens with a
    # marker exactly like a numbered heading does and runs the full measure.
    return short and any(p.match(t) for p in HEADING_PATTERNS)


def _media_gap(a: Line, b: Line) -> float:
    """Vertical whitespace between two consecutive lines."""
    return max(0.0, b.bbox[1] - a.bbox[3])


def _median_gap(lines: list[Line]) -> float:
    """Typical inter-line whitespace on one page.

    The old implementation required adjacent lines to share an extraction block
    id, but PDFKit gives visual lines distinct ids in normal prose. That made
    the baseline collapse to zero and blurred the distinction between ordinary
    leading and an actual paragraph gap.
    """
    gaps = []
    for a, b in zip(lines, lines[1:]):
        if a.page != b.page:
            continue
        gap = _media_gap(a, b)
        if gap < 0:
            continue
        # Large gaps are paragraph/section separators and should not define the
        # page's normal leading. Keep the robust middle of plausible line gaps.
        if gap <= max(a.size, b.size) * 1.25:
            gaps.append(gap)
    if not gaps:
        return 0.0
    gaps.sort()
    return gaps[len(gaps) // 2]


def _body_right_edge(lines: list[Line], body: float) -> float:
    """Typical RTL start edge for body text on a page.

    In an RTL paragraph the first-line indent moves the line's RIGHT edge left.
    Using the upper quartile of body-line right edges makes ordinary full-width
    lines define the margin while ignoring indented starts and short ornaments.
    """
    edges = sorted(
        l.bbox[2] for l in lines
        if l.bbox[2] > l.bbox[0] and abs(l.size - body) <= max(0.6, body * 0.08)
    )
    if not edges:
        return 0.0
    return edges[min(len(edges) - 1, int(len(edges) * 0.75))]


def _first_line_indent_em(line: Line, right_edge: float, body: float) -> float:
    """Estimated first-line indent in em, or zero when it is not significant."""
    if not right_edge or not body or not line.bbox[2]:
        return 0.0
    points = max(0.0, right_edge - line.bbox[2])
    # Sub-point/right-edge jitter is common in PDFs. A real paragraph indent is
    # normally visibly larger than that, so require roughly half an em.
    if points < max(4.0, body * 0.50):
        return 0.0
    return min(3.0, round(points / body, 2))


def _document_paragraph_style(doc: Document, body: float) -> str:
    """Whether this book marks paragraph breaks with an indent or with space.

    Both conventions are ordinary and applying the wrong one is plainly visible:
    a book set flush gets an indent on every paragraph, and a book that indents
    loses the only mark it had. So it is measured, not assumed.

    Only *definite* breaks count as evidence - a gap of at least 2.75x the
    page's normal leading, where the two distributions are cleanly separated.
    The default when a book is too short or too ragged to tell is "indent",
    which is the conventional setting and the safer failure.
    """
    indented = breaks = 0
    for page in doc.pages:
        lines = [l for l in page.lines]
        if len(lines) < 2:
            continue
        med_gap = _median_gap(lines)
        right_edge = _body_right_edge(lines, body)
        if med_gap <= 0 or not right_edge:
            continue
        for a, b in zip(lines, lines[1:]):
            if _media_gap(a, b) < med_gap * 2.75:
                continue
            breaks += 1
            if _first_line_indent_em(b, right_edge, body) >= 0.8:
                indented += 1
    if breaks < 20:
        return "indent"
    return "indent" if indented / breaks >= 0.75 else "space"


def _merge_spans(left: list[Span], right: list[Span]) -> list[Span]:
    """Join two span lists with a space, keeping style boundaries."""
    if not left:
        return list(right)
    if not right:
        return list(left)
    sep = Span(text=" ", size=left[-1].size, font="", flags=0, bbox=left[-1].bbox)
    return left + [sep] + right


def _fold_chapter_title_fragments(blocks: list[Block], book_title: str = "") -> int:
    """Downgrade a heading that is only a fragment of a title already in use.

    Two lineages of duplicate, one fix. A chapter opens with its title set large
    on the title page, and the running head that names the chapter is the same
    words plus the interviewee: emitting both listed every chapter in the
    contents a second time, under itself, in whatever spelling the layer gave
    that page. The book's own title does the same thing on the cover, where it is
    set across several big lines - 'تاریخ شفاهی', 'سیاست خارجی', 'جمهوری اسلامی
    ایران' - each of which the size rule reads as a heading.

    Either way the line is real text on a real page, so it becomes a paragraph
    rather than being deleted.
    """
    titles = ["".join(b.text.split()) for b in blocks if b.kind == "h1"]
    if book_title:
        titles.append("".join(book_title.split()))
    if not titles:
        return 0
    folded = 0
    for b in blocks:
        if b.kind not in ("h2", "h3"):
            continue
        t = "".join(b.text.split())
        if len(t) < 6:
            continue
        if any(t in title for title in titles):
            b.kind = "p"
            b.level = 0
            folded += 1
    return folded


def build(doc: Document, keep_notes: bool = True) -> Structure:
    body = doc.body_size()
    tiers = _size_tiers(doc)
    paragraph_style = _document_paragraph_style(doc, body)
    running, chapter_starts, book_title = _running_heads(doc)
    # Characters on a typical page, to tell a page of prose from a photo plate.
    char_counts = sorted(p.text_chars for p in doc.pages)
    median_chars = char_counts[len(char_counts) // 2] if char_counts else 0
    # A book whose chapters are named in its running heads already has a real
    # top level, so the size rule must not compete with it for h1.
    chaptered = bool(chapter_starts)

    blocks: list[Block] = []
    stats = Counter()
    # Lines accumulate here and the block is built once, in flush(). Adding the
    # first line at open time and then merging it again built every block's
    # opening line twice.
    pending: list[Line] = []
    pending_kind: str | None = None
    pending_page = 0
    pending_level = 0
    pending_meta: dict = {}
    # Book-wide footnote counter, so every note carries a unique id even when a
    # single page holds several.
    note_seq = 0

    def flush():
        nonlocal pending, pending_kind
        if pending_kind is not None and pending:
            spans: list[Span] = []
            for ln in pending:
                # Keep whitespace-only spans: on a page whose words are placed
                # individually they carry the word separators, and dropping them
                # glues the line into one long word.
                spans = _merge_spans(spans, [s for s in ln.spans if s.text])
            blocks.append(Block(kind=pending_kind, spans=spans,
                                page=pending_page, level=pending_level,
                                meta=dict(pending_meta)))
            stats[pending_kind] += 1
        pending = []
        pending_kind = None

    def open_block(kind: str, line: Line, level: int = 0,
                   meta: dict | None = None):
        nonlocal pending_kind, pending_page, pending_level, pending_meta
        flush()
        pending_kind = kind
        pending_page = line.page
        pending_level = level
        pending_meta = dict(meta or {})

    for page in doc.pages:
        if not page.lines:
            continue
        page_lines = [l for l in page.lines]
        med_gap = _median_gap(page_lines)
        right_edge = _body_right_edge(page_lines, body)
        measure = _typical_measure(page_lines, body)
        note_lines = _page_note_lines(page_lines, body, med_gap)
        # A photograph gets a caption, not prose. Whatever the text layer scraped
        # off a plate is caption fragments and folio debris, and the size rule
        # reads the larger ones as headings - this book's back section is 36
        # plates and it was supplying most of the junk left in the contents. The
        # text is kept; only its promotion to a heading is refused.
        plate = median_chars > 0 and page.text_chars < median_chars * PLATE_SHARE

        # A change of running head opens a chapter, named with the head itself -
        # a title the page already carries, which is why this beats guessing the
        # chapter from a font size that on this book is only measurement noise.
        chapter_title = chapter_starts.get(page.number)
        if chapter_title:
            flush()
            blocks.append(Block(
                kind="h1",
                spans=[Span(text=chapter_title, size=body, font="", flags=0,
                            bbox=(0.0, 0.0, 0.0, 0.0))],
                page=page.number, level=1, meta={"chapter": True}))
            stats["h1"] += 1
            stats["chapters"] += 1

        can_have_header = _can_have_header(page_lines)
        for idx, line in enumerate(page_lines):
            text = line.text.strip()
            if not text:
                continue
            y = line.bbox[1] / page.height if page.height else 0.5
            if (can_have_header and (y <= _HEAD_TOP or y >= _HEAD_BOTTOM)
                    and _head_key(text) in running):
                stats["dropped_running"] += 1
                continue
            if FOLIO.match(text) and page.height and (
                    line.bbox[1] > page.height * _HEAD_BOTTOM
                    or line.bbox[1] < page.height * _HEAD_TOP):
                stats["dropped_folio"] += 1
                continue

            # Detect notes independently of the keep/drop preference. Previously
            # keep_notes=False disabled note detection, so note text fell through
            # and was rendered as an ordinary paragraph instead of being removed.
            if idx in note_lines:
                if not keep_notes:
                    flush()
                    stats["dropped_notes"] += 1
                    continue
                # A page can carry more than one footnote. Each is a footnote in
                # its own right, so the block breaks at every marker too - one
                # aside per footnote is what lets each be addressed and announced
                # separately. The block also ends with the page, since the note
                # area is a property of one page.
                page_changed = bool(pending) and pending[-1].page != line.page
                if (pending_kind != "note" or not pending or page_changed
                        or NOTE_MARKER.match(text)):
                    note_seq += 1
                    open_block("note", line,
                               meta={"page": line.page, "note": note_seq})
                pending.append(line)
                continue

            if not plate and _looks_like_heading(line, body, tiers, measure):
                if line.size >= body * HEADING_RATIO:
                    level = _heading_level(line.size, tiers)
                else:
                    level = 3
                if chaptered:
                    level = min(level + 1, 3)
                open_block(f"h{level}", line, level=level)
                pending.append(line)
                flush()
                continue

            # Body text: start a paragraph, or continue the open one.
            # A page break is never itself a paragraph break - the text runs on,
            # and the line boxes are page-local, so a cross-page gap measures as
            # zero. That is the behaviour wanted, which is why nothing here
            # looks for it.
            previous = pending[-1] if pending else None
            indent_em = _first_line_indent_em(line, right_edge, body)
            previous_indent = (
                _first_line_indent_em(previous, right_edge, body)
                if previous is not None else 0.0
            )
            gap_ratio = 0.0
            if (previous is not None and previous.page == line.page
                    and med_gap > 0):
                gap_ratio = _media_gap(previous, line) / med_gap

            new_para = False
            if pending_kind != "p":
                new_para = True
            elif gap_ratio >= PARAGRAPH_GAP_RATIO:
                new_para = True
            elif (paragraph_style == "indent" and indent_em >= PARAGRAPH_INDENT_EM
                    and not previous_indent):
                new_para = True
            elif (previous is not None
                    and previous.text.strip().endswith(SENTENCE_ENDS)
                    and abs(line.size - previous.size) >= max(
                        SIZE_BREAK_PT, body * SIZE_BREAK_RATIO)):
                new_para = True

            if new_para:
                open_block("p", line,
                           meta={"gap": gap_ratio >= SECTION_GAP_RATIO})
            pending.append(line)

    flush()
    stats["folded_title_fragments"] = _fold_chapter_title_fragments(blocks, book_title)
    return Structure(blocks=blocks, body_size=body,
                     paragraph_style=paragraph_style,
                     stats={"tiers": tiers,
                            "blocks": len(blocks),
                            "paragraph_style": paragraph_style,
                            **{k: v for k, v in stats.items()}})
