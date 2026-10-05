# Extraction and OCR — what Qalam must do

Written 2026-10-05 from a post-mortem of a real failure, so the numbers below are
measurements, not estimates. Read this before changing `extract.py`,
`structure.py` or adding any OCR path.

## The failure this documents

Input: `TarikhShafahi - Persian OCR.pdf` — 547 pages, Persian oral history, the
kind of book Qalam exists for.

Qalam's output: `converted/TarikhShafahi - Persian OCR.epub`, 762 KB.

What it shipped:

- **One chapter file holding the whole book.** `ch001.xhtml` was 1,339,297
  characters; the other two content documents were 59 KB and 715 bytes.
- **578 headings inside that single chapter**, and a 626-entry `nav.xhtml`.
  Nearly every "heading" was a whole body sentence — entries like
  `۱. از نخسستین روزهای پیروزی انقلاب اسلامی, سیاست خارجی نظام …` and
  `۵- درباره افراد مصاحبه‌شونده, ذکر این نکته ضروری است …`.
- `مقدمه ۹`, `نمایه ۵7۵ارم`, `0 ر`, `ره` as table-of-contents entries.

The text itself is **not** Qalam's fault, and this was measured rather than
assumed. Normalise both sides (strip bidi controls, ZWNJ and whitespace) and
Qalam's whole book is 867,379 characters against the source layer's 877,914 —
Qalam loses 1.2%, which is the pages it dropped, and reproduces the rest
verbatim. The source layer's own errors come through at the same counts:

| token | source layer | Qalam output |
|---|---|---|
| `نخسستین` (for `نخستین`) | 1 | 1 |
| `حارجی` (for `خارجی`) | 18 | 17 |
| `سامان رشدی` (for `سلمان رشدی`) | 1 | 1 |
| `خحلخالی` (for `خلخالی`) | 2 | 2 |

At the time of the post-mortem Qalam performed **no OCR**, and the source PDF's
layer was one somebody else's OCR had produced. Both faults were real and needed
different fixes. The counts above disprove the worklog entry that attributed the
bad text to Qalam re-OCR'ing the rasters, and that entry has been corrected.

Qalam now reads a page's own layer, and rasterizes and OCRs a page **only when
that page has no layer at all** — never to re-read a layer it already has. That
path is new, it is Rule 2, and the OCR contract below is what keeps it from
being a second source of the same problem.

## Rule 1 — "has a text layer" is not the same as "the layer is trustworthy"

`Page.looks_scanned` returns `text_chars < 40`. That is a test of whether a page
*has* a layer, not of whether the layer is worth reading, and a *bad* layer
passes it trivially: the pages above all carried text, so `is_born_digital()`
said born-digital and Qalam converted a corrupt book without a single warning.

A layer that must not be trusted looks like one or more of:

- **Private-use or replacement codepoints.** Implemented:
  `extract.py:_private_use_codepoints` flags U+E000–U+F8FF and U+FFFD, and a page
  carrying either is OCR'd rather than trusted. This is a guard, not an integrity
  check — passing it says only that the layer is not *obviously* broken.
- **Arabic codepoints where Persian belongs.** Count U+064A ي against U+06CC ی
  and U+0643 ك against U+06A9 ک. On this book the ratio is fine (871 vs 83,848),
  but a *layer typed on an Arabic keyboard* inverts it. Implemented as
  `Document.arabic_letters()` and a warning gated at `arabic > persian` **and**
  more than 500 such letters in total; the second half of the gate is what keeps
  a handful of Arabic yehs in an otherwise Persian book from being reported as a
  keyboard.
- **A layer that disagrees with an OCR pass of its own page.** This is the only
  honest end-to-end test, and it is built: `extract.check_layer()` re-OCRs a
  sample of pages and scores each page's layer against the fresh reading as
  character-bigram overlap. The CLI exposes it as `--check-layer N`, which prints
  the per-page agreement and stops:

```
python -m persian_ebook.cli book.pdf --check-layer 5
  ص۳     توافق  69.5٪   لایه   412 نویسه   OCR   388 نویسه   مشکوک
  ص۱۷۴   توافق  97.6٪   لایه  1103 نویسه   OCR  1096 نویسه   سالم
```

  The bands are in `cli.py`: ≥85% سالم, ≥60% مشکوک, below that ناسازگار — a page
  whose layer and whose image are not readings of the same text. Every cheaper
  test can be satisfied by a layer that is quietly wrong; this is the one that
  cannot.

## Rule 2 — the OCR contract

Verified on this machine, 2026-10-05. If Qalam ever OCRs, it OCRs like this:

| | |
|---|---|
| Engine | **Tesseract**, `/opt/homebrew/bin/tesseract` |
| Language | **`-l fas_best` — always explicit** |
| Page mode | **`--psm 6`** (uniform block), with **`--psm 3` as a bounded fallback** — see trap 4 |
| Raster | 300 dpi, greyscale, JPEG q80 |
| Latin pages | `-l eng` |

Four traps, each of which produces plausible-looking garbage:

1. **`-l fas` is not a synonym for `fas_best`.** The bare name resolves to the
   *legacy* model. On a clean test line `fas_best` returned
   `کتاب سیاست سبک: مد، رسانه و فرهنگ عامه در ایران` and `fas` returned
   `کار را را را ار را`. Never let a default, a config file or a user field set
   this to `fas`.
2. **Apple Vision cannot do Persian.** `VNRecognizeTextRequest` revision 3
   supports `ar-SA`/`ars-SA` but there is **no `fa-IR`**; the Arabic-script
   models lose پ چ ژ گ and the Persian digits. Qalam's PDFKit extraction path is
   for reading a layer that already exists — it is not an OCR path and must not
   be repurposed as one. `Tools/run_ocr.swift` in the Jeopardy repo makes this
   mistake already: it never sets `recognitionLanguages`, so it runs `en-US`.
3. **Do not split pages into columns before OCR.** A gutter detector was tried
   on this book and misfired on sparse centred pages, turning a clean abstract
   into `مضاجبه‌ها و گفتگوهایی            با۱`. Whole-page `--psm 6` beat both
   column splitting and `--psm 3` on every *text* page tested. `--psm 3`'s
   auto-layout also interleaved the two-column index, separating entries from
   page numbers.
4. **`--psm 6` is wrong for a page that is mostly a photograph.** It reads a page
   as one block of prose, so given a plate it maps the texture into lines and
   shreds the crisp caption printed under the picture into a fragment per patch
   of shading — p502 came back as 22 lines of `۳ ۳+`, `۱`, `ی`, while the caption
   is plainly legible in the image. `--psm 3` does a layout pass first and returns
   it. Measured over this book with a **word-share** metric (the share of tokens
   that are ≥3 characters and made only of Arabic-script letters): body pages
   score 0.49–0.60 under both modes and barely differ, plate pages score 0.09–0.30
   under mode 6 against 0.40–0.93 under mode 3. The gap sets `TEXT_FLOOR = 0.40`
   in `ocr.py` — run mode 6, and only if the reading lands below the floor run
   mode 3 and keep whichever scores higher. A page still below the floor is left
   empty and reported as read by nothing, rather than filled with what tesseract
   made of a curtain. Trap 3's complaint about mode 3 interleaving the two-column
   index is about *body* pages, where the fallback never fires.

When a page has no usable layer, Qalam **OCRs it** rather than dropping it. That
is implemented: `ocr.read_page` renders the page at 300 dpi and reads it, and
`extract._ocr_pages` grafts the reading back as the same `Line`/`Page` objects the
born-digital path produces, so structure detection sees one kind of input. On this
book OCR recovers 10 of the 25 layerless pages — the plate captions and a few
folios — and `convert.py` reports the two outcomes separately instead of calling
them both "no text layer":

```
10 صفحه متن لایه‌ای نداشت و با OCR خوانده شد
15 صفحه هیچ متن خواندنی نداشت و در کتاب نیامده
```

The other 15 are 12 genuinely blank pages and 3 photographs with no type on them.
They are honestly gone rather than replaced by noise, which is the whole point of
the floor. `--no-ocr` turns the path off; a caller that does not want it should
say so rather than get debris.

## Rule 3 — normalization

Even a good layer needs folding before it is Persian. `normalize.py` already does
some of this; the contract is:

- Arabic yeh U+064A, alef maqsura U+0649 → Persian yeh U+06CC.
- Arabic kaf U+0643, U+06AA → Persian kaf U+06A9.
- Arabic-Indic digits U+0660–U+0669 → Persian U+06F0–U+06F9.
- Strip the bidi controls a PDF layer carries: U+200E, U+200F, U+202A–U+202E,
  U+2066–U+2069, U+FEFF. This book's layer is full of U+202B RLE.
- ZWNJ U+200C gets no surrounding spaces.
- Collapse runs of whitespace; never collapse a ZWNJ.

## Rule 4 — a heading is not a paragraph

`_looks_like_heading` used to reject only `char_count > 200`, then promote
anything at `size >= body * 1.12`. On a book set in small type with run-in heads
that fires on ordinary prose — which is how 578 headings appeared, nearly every
one a whole body sentence.

A heading candidate is now additionally rejected when it is a *sentence*: it ends
in `.`/`،`/`؟`, runs past roughly 60 characters, or is the obvious continuation of
the previous body line. The `HEADING_PATTERNS` fallback was the other over-firer —
`^[۰-۹0-9]+[.‌\-–]\s*[^۰-۹0-9]` matched `۵- درباره افراد مصاحبه‌شونده, …` and
promoted a footnote to a chapter title — so numbered-heading patterns carry a
length cap of their own. Both fixes are in: on this book headings went 578 → 54
and the `nav.xhtml` 626 → 54.

Note which rule did the damage, because it is not the one the numbers suggest:
524 of the 578 came from the `size >= body * 1.12` promotion, and only a small
remainder from `HEADING_PATTERNS`. The size rule is the one to be suspicious of on
any book set in small type.

And a book this size must not become one chapter file. That is fixed too:
`structure.split_chapters` descends while any chapter holds ≥60% of the blocks,
and the built book went from one 2.19 MB `ch001.xhtml` to 19 chapter files with
the largest at 280 KB.

## Related

- `reference_persian_ocr.md` (Morad's auto-memory) — the `fas_best` facts.
- The working reference implementation of this pipeline is
  `~/Desktop/TarikhShafahi-OCR/run_ocr.py`.
