"""Reading a page whose text layer is missing, or cannot be trusted.

Qalam's extraction path reads a layer that is already inside the PDF. This is
the other half of the job, and it exists because "this page has no layer" is a
normal state for a scanned book rather than an error: `convert.py` used to
announce the pages it was dropping and then drop them, which on a book with
photo plates and a two-column index silently deletes whole signatures.

The engine contract is `docs/EXTRACTION_AND_OCR.md`, and none of it is a
preference:

  * **`-l fas_best`, spelled in full.** The bare name `fas` resolves to the
    *legacy* model, which on a clean test line returns `کار را را را ار را`
    where `fas_best` returns the line. It is set per call here, never inherited
    from a config file or a user field, because either of those is how `fas`
    gets in.
  * **`--psm 6`, whole page.** A gutter detector was tried and misfired on
    sparse centred pages, turning a clean abstract into
    `مضاجبه‌ها و گفتگوهایی            با۱`; `--psm 3`'s auto-layout also
    interleaves a two-column index, separating entries from their page numbers.
    Do not split pages into columns before OCR.
  * **`--psm 3` only as a fallback, and only for a page that mode 6 made a mess
    of.** A page that is mostly a photograph is the one case where mode 6 is
    worse than useless, and the test for it is a shape test on the output, not a
    guess from the image - see `word_share` and `TEXT_FLOOR`.
  * **300 dpi, greyscale.**

Apple Vision is not an alternative: there is no `fa-IR` model, and the Arabic
ones lose پ چ ژ گ and the Persian digits.

Nothing in this module knows what a Line or a Page is - it returns positioned
text in PDF points, and `extract.py` turns that into the same objects the
born-digital path produces, so structure detection sees one kind of input.
"""

import re
import shutil
import subprocess
import tempfile
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from Foundation import NSURL
from Quartz import (
    CGBitmapContextCreate,
    CGBitmapContextCreateImage,
    CGColorSpaceCreateDeviceGray,
    CGContextFillRect,
    CGContextScaleCTM,
    CGContextSetGrayFillColor,
    CGImageDestinationAddImage,
    CGImageDestinationCreateWithURL,
    CGImageDestinationFinalize,
    CGRectMake,
)

# kPDFDisplayBoxMediaBox
MEDIA_BOX = 0

TESSERACT_CANDIDATES = (
    "/opt/homebrew/bin/tesseract",
    "/usr/local/bin/tesseract",
    "tesseract",
)

LANG_PERSIAN = "fas_best"
LANG_LATIN = "eng"

# Whole-page mode reads a page as one block of prose, which is what a text page
# is - and what a plate page is not. Given a photograph it maps the texture into
# lines and shreds the caption printed under the picture into a fragment per
# patch of shading. `--psm 3` does a layout pass first and comes back with a
# couple of clean lines instead. Measured over this book's plate and body pages,
# plate pages score 0.09-0.30 word-share under mode 6 against 0.40-0.93 under
# mode 3, while body pages score 0.49-0.60 under both. So mode 6 stays the
# default and mode 3 is the fallback, never the other way round.
PAGE_SEGMENT_MODE = "6"
SPARSE_MODE = "3"

# Below this word-share a reading is not text: this book's body pages sit at
# 0.49 and up, its photographs at 0.30 and down. A page still under the floor
# once both modes have had a go is left empty and reported as read by nothing,
# rather than filled with what tesseract made of a curtain.
TEXT_FLOOR = 0.40

# How long a token has to be, and made only of letters, to count as a word.
# That is what separates `محمدرضا` from `۳`, `[]` and `9 ی`.
WORD_MIN = 3

DPI = 300

# Tesseract reports a per-word confidence from 0 to 100, and the low end of that
# range is where the noise lives: on this book's plate pages it is the difference
# between `تصاویر` and `تصاویز ۲`. Words below the floor are counted and dropped.
MIN_WORD_CONF = 30.0

# A line is only kept if it carries a letter or a digit. Tesseract reads isolated
# rules, brackets and folio hairlines as runs of punctuation, and a paragraph
# made of `][ ,«»` is noise however confident it was.
_CONTENT = re.compile(r"\w", re.UNICODE)

_ARABIC_SCRIPT = re.compile(r"[؀-ۿ]")
_LATIN_SCRIPT = re.compile(r"[A-Za-z]")

# Folded only for comparing two readings of the same page; never for output.
_COMPARE_FOLD = str.maketrans({
    "ي": "ی",   # Arabic yeh -> Persian yeh
    "ى": "ی",   # alef maqsura
    "ك": "ک",   # Arabic kaf -> Persian kaf
    "ڪ": "ک",
})
_COMPARE_DROP = re.compile(r"[\s​-‏‪-‮⁦-⁩﻿‌]")


class OcrError(RuntimeError):
    """OCR could not run at all - not that it read nothing."""


@dataclass
class OcrLine:
    text: str
    box: tuple[float, float, float, float]   # points, top-left origin
    conf: float


@dataclass
class OcrPage:
    lines: list[OcrLine] = field(default_factory=list)
    lang: str = LANG_PERSIAN
    dropped_words: int = 0

    @property
    def mean_conf(self) -> float:
        if not self.lines:
            return 0.0
        return sum(l.conf for l in self.lines) / len(self.lines)


def find_tesseract() -> str | None:
    for candidate in TESSERACT_CANDIDATES:
        if "/" in candidate:
            if Path(candidate).is_file():
                return candidate
        else:
            found = shutil.which(candidate)
            if found:
                return found
    return None


def available() -> bool:
    return find_tesseract() is not None


def _context(width: int, height: int):
    """An 8-bit greyscale bitmap, no alpha. CoreGraphics wants each row of the
    buffer padded to a 32-byte boundary."""
    row = ((width + 31) // 32) * 32
    return CGBitmapContextCreate(None, width, height, 8, row,
                                 CGColorSpaceCreateDeviceGray(), 0)


def rasterize_to(pdf_page, out: Path, dpi: int = DPI) -> tuple[int, int]:
    """Draw one page into `out` as greyscale JPEG; returns its pixel size.

    This renders through PDFKit's own `drawWithBox:inContext:` rather than
    taking a thumbnail, so what Tesseract sees is what a reader sees - the same
    font substitution and the same glyph positions - and the scale is set from
    the media box, so 300 dpi is 300 dpi whatever size the page is.
    """
    media = pdf_page.boundsForBox_(MEDIA_BOX)
    w, h = float(media.size.width), float(media.size.height)
    if not (0 < w < float("inf") and 0 < h < float("inf") and dpi > 0):
        raise OcrError("page has no usable dimensions")
    # Keep exceptionally large maps/foldouts in the bounded bitmap path instead
    # of attempting gigabytes of allocation at an unbounded nominal DPI.
    scale = min(dpi / 72.0, 4096 / max(w, h))
    width = int(round(w * scale))
    height = int(round(h * scale))
    if width <= 0 or height <= 0:
        raise OcrError("page has no usable dimensions")

    ctx = _context(width, height)
    if ctx is None:
        raise OcrError("could not allocate the bitmap context")
    # A bitmap context starts as transparent black. Filling it white first is not
    # tidiness: inverted text OCRs as nothing at all.
    CGContextSetGrayFillColor(ctx, 1.0, 1.0)
    CGContextFillRect(ctx, CGRectMake(0, 0, width, height))
    CGContextScaleCTM(ctx, scale, scale)
    pdf_page.drawWithBox_inContext_(MEDIA_BOX, ctx)

    dest = CGImageDestinationCreateWithURL(NSURL.fileURLWithPath_(str(out)),
                                          "public.jpeg", 1, None)
    if dest is None:
        raise OcrError("could not create the destination image")
    CGImageDestinationAddImage(dest, CGBitmapContextCreateImage(ctx), {})
    if not CGImageDestinationFinalize(dest):
        raise OcrError("could not write the page image")
    return width, height


def _run_tesseract(image: Path, engine: str, lang: str, psm: str) -> str:
    try:
        proc = subprocess.run(
            [engine, str(image), "stdout", "-l", lang, "--psm", psm, "tsv"],
            capture_output=True, timeout=300)
    except subprocess.TimeoutExpired as exc:
        raise OcrError("tesseract timed out on the page") from exc
    except OSError as exc:
        raise OcrError(f"could not run tesseract: {exc}") from exc
    if proc.returncode != 0:
        # Tesseract's stderr is not always valid UTF-8, so it is decoded
        # leniently rather than with text=True.
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise OcrError("tesseract: "
                       + (tail[-1] if tail else f"exit {proc.returncode}"))
    return proc.stdout.decode("utf-8", "replace")


def _tsv_lines(raw: str, scale: float) -> tuple[list[OcrLine], int]:
    """Group tesseract's word rows into lines, in reading order.

    The columns are level/page/block/par/line/word, then left, top, width,
    height, confidence, text. Grouping on (block, par, line) and keeping the
    file's order matters for a right-to-left book: tesseract already emits the
    words of a Persian line right to left, so sorting them by x would read the
    line backwards.
    """
    groups: dict[tuple[str, str, str, str], list] = defaultdict(list)
    dropped = 0
    for row in raw.splitlines()[1:]:
        f = row.split("\t")
        if len(f) < 12 or not f[11].strip() or f[11] == "-1":
            continue
        try:
            conf = float(f[10])
            left, top, width, height = (int(f[6]), int(f[7]),
                                        int(f[8]), int(f[9]))
        except ValueError:
            continue
        if conf < MIN_WORD_CONF:
            dropped += 1
            continue
        groups[(f[1], f[2], f[3], f[4])].append(
            (left, top, width, height, f[11].strip(), conf))

    lines: list[OcrLine] = []
    for key in sorted(groups, key=lambda k: (int(k[0]), int(k[1]), int(k[2]))):
        words = groups[key]
        text = " ".join(w[4] for w in words)
        if not _CONTENT.search(text):
            continue
        lines.append(OcrLine(
            text=text,
            box=(min(w[0] for w in words) * scale,
                 min(w[1] for w in words) * scale,
                 max(w[0] + w[2] for w in words) * scale,
                 max(w[1] + w[3] for w in words) * scale),
            conf=sum(w[5] for w in words) / len(words),
        ))
    return lines, dropped


def looks_latin(text: str) -> bool:
    """Whether a first pass came back as a Latin page.

    Deliberately lopsided: a rights page, an English abstract or a reference
    list needs re-reading with the Latin model, while a Persian page that merely
    cites an English name in passing does not, and the cost of the second guess
    is one more pass over the same image.
    """
    return (len(_LATIN_SCRIPT.findall(text)) >= 20
            and len(_ARABIC_SCRIPT.findall(text)) < 20)


def _is_letter(ch: str) -> bool:
    return "؀" <= ch <= "ۿ" and unicodedata.category(ch) == "Lo"


def word_share(text: str) -> float:
    """The share of a reading's tokens that look like words rather than debris.

    This is a shape test, not a quality score: it says nothing about whether the
    letters are the right ones, only that they came out in runs instead of one
    digit and one letter at a time. That is exactly the difference between the
    two things tesseract returns for a photograph - a caption or two, and a line
    per patch of texture - so it is enough to choose between two readings of an
    unknown page, which is all it is for.
    """
    tokens = text.split()
    if not tokens:
        return 0.0
    words = sum(1 for t in tokens
                if len(t) >= WORD_MIN and all(_is_letter(c) for c in t))
    return words / len(tokens)


def _text(page: OcrPage) -> str:
    return " ".join(l.text for l in page.lines)


def _reading(raw: str, scale: float, lang: str) -> OcrPage:
    lines, dropped = _tsv_lines(raw, scale)
    return OcrPage(lines=lines, lang=lang, dropped_words=dropped)


def read_page(pdf_page, dpi: int = DPI, lang: str = "") -> OcrPage:
    """Render and OCR one page into positioned lines in PDF points.

    `lang` set to a tesseract language forces it and skips the guessing that
    follows; left empty, a Persian pass runs first and a second pass - the Latin
    model for a page that came back Latin, or the layout-aware page mode for a
    page that came back as debris - only if the first one warrants it. A page
    that no pass can make text out of comes back empty, because the alternative
    is not "the page" but a page of noise with a real page's standing.
    """
    engine = find_tesseract()
    if engine is None:
        raise OcrError("tesseract is not installed")

    scale = 72.0 / dpi
    with tempfile.TemporaryDirectory(prefix="qalam-ocr-") as tmp:
        image = Path(tmp) / "page.jpg"
        rasterize_to(pdf_page, image, dpi=dpi)

        if lang:
            return _reading(
                _run_tesseract(image, engine, lang, PAGE_SEGMENT_MODE),
                scale, lang)

        page = _reading(
            _run_tesseract(image, engine, LANG_PERSIAN, PAGE_SEGMENT_MODE),
            scale, LANG_PERSIAN)

        if looks_latin(_text(page)):
            latin = _reading(
                _run_tesseract(image, engine, LANG_LATIN, PAGE_SEGMENT_MODE),
                scale, LANG_LATIN)
            if len(_text(latin)) > len(_text(page)):
                page = latin
        elif word_share(_text(page)) < TEXT_FLOOR:
            other = _reading(
                _run_tesseract(image, engine, LANG_PERSIAN, SPARSE_MODE),
                scale, LANG_PERSIAN)
            if word_share(_text(other)) > word_share(_text(page)):
                page = other

        if word_share(_text(page)) < TEXT_FLOOR:
            return OcrPage(lang=page.lang, dropped_words=page.dropped_words)
        return page


def _comparable(text: str) -> str:
    return _COMPARE_DROP.sub("", text).translate(_COMPARE_FOLD)


def similarity(a: str, b: str) -> float:
    """How much two readings of the same page agree, from 0 to 1.

    Character bigrams rather than a diff: two readings of one page disagree
    about spacing and about which of two similar letters they saw, and a bigram
    overlap is insensitive to that while staying sensitive to the thing worth
    detecting, which is that they are not readings of the same text at all.
    """
    ca, cb = _comparable(a), _comparable(b)
    if len(ca) < 2 or len(cb) < 2:
        return 0.0
    ga = defaultdict(int)
    gb = defaultdict(int)
    for i in range(len(ca) - 1):
        ga[ca[i:i + 2]] += 1
        gb[cb[i:i + 2]] += 1
    shared = sum(min(n, gb[g]) for g, n in ga.items())
    total = sum(ga.values()) + sum(gb.values())
    return 2.0 * shared / total if total else 0.0
