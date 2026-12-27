# Qalam — Persian OCR & Converter (`قلم — نویسه‌خوان و تبدیل‌گر فارسی`)

Turn Persian PDFs and scanned page images into clean, properly formatted **right-to-left** documents:
- **EPUB 3** (embedded Vazirmatn, RTL spine, TOC, footnotes, couplets, tables, figures)
- **Word (`.docx`)** (true RTL `<w:bidi/>`, `<w:rtl/>` Persian + LTR English runs, Navigation Pane headings, `<w:bidiVisual/>` tables, borderless couplets, Vazirmatn)
- **Markdown (`.md`)** (clean UTF-8 hierarchy `#`/`##`/`###`, tables, blockquotes/footnotes, poetry, fenced LTR code)
- **HTML** (self-contained RTL preview with light/dark support)
- **Searchable PDF** (when Ketab OCR reads scanned PDF pages)
- **MOBI (KF8)** (optional, when `calibre` is installed)

## Why Ketab OCR v7/v10 (and not Dorna / Ibn Sina)
- **Dorna** (`PartAI/Dorna2-Llama3.1-8B-Instruct`) and **Ibn Sina** (`ibnsina-llm/ibnsina-1.5b` / `3b`) are **text-only Persian language models** — they cannot read page images directly.
- **Ketab OCR v1.8.1** (`iw4p/ketab-ocr`, Apache-2.0) is a compact pure-ONNX Persian book OCR + **Docling Heron RT-DETRv2** layout engine (`8/8` models, ~235 MiB total, ~50 lines/sec on laptop CPU, zero PyTorch, zero Tesseract needed). PDFs automatically use **`v7 @ 300 DPI`** (best on scanned books), while standalone images/screenshots use **`v10`**. On published benchmarks it achieves `0.10%` CER on Arshasb, `0.65%` (`v7`) on scanned books, and `5.76%` whole-page error (vs Tesseract `11.39%`).

## Quick Start (macOS)
```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e . ketab-ocr pytest
.venv/bin/qalam --download-models
.venv/bin/qalam-gui
```

### CLI Examples
```bash
.venv/bin/qalam book.pdf --format epub,docx,md
.venv/bin/qalam scan.png --format docx,md,html
.venv/bin/qalam book.pdf --engine ketab --paragraph-style auto --format all -o out/
.venv/bin/qalam --status
.venv/bin/qalam --tail-log
.venv/bin/qalam --uninstall-data --dry-run
```

## Observable Storage & Clean Uninstall
Everything Qalam writes at runtime lives in **one folder**:
```text
~/Library/Application Support/Qalam/
  settings.json
  models/ketab-ocr/
  logs/qalam.log
  cache/
```
Nothing is written to `~/.cache/huggingface` or `~/Library/Preferences`.
To inspect or uninstall cleanly (moves items safely to `~/.Trash`, never `rm`):
- In-app: click **Storage & Logs** → **Move Models to Trash** or **Remove All App Data…**
- Terminal: `./tools/uninstall.sh --dry-run` then `./tools/uninstall.sh` (add `--app-too` to also move `/Applications/Qalam.app` to Trash)

## Models and updates

Model installation is explicit. Qalam downloads eight public model files from a
fixed upstream revision, without a Hugging Face account, verifies each against
its pinned blob digest and resumes missing files on the next attempt. Storage
shows verified model counts; the total also includes unrecognized files in the
data directory. Removing data leaves unrelated neighboring files alone.

A new version opens its exact official GitHub release page when you choose it;
Qalam will not quit, strip macOS quarantine or silently overwrite the installed
app. Published GitHub archives are MIT-licensed, **ad-hoc signed** Apple Silicon
(`arm64`) builds — they are **not Developer ID–signed and not Apple-notarized**.
Do not weaken macOS security or bypass Gatekeeper; inspect the source and build
locally with `Qalam.spec` if preferred.

## Development & Verification
```bash
.venv/bin/pytest
.venv/bin/python scripts/check_harness.py
```

## Credits & License
Written by Morad. MIT License (code). Bundled **Vazirmatn** is SIL OFL 1.1. **Ketab OCR** models are Apache-2.0 (`iw4p/ketab-ocr`).

### What to expect from conversion

Conversion runs locally. If a scan needs OCR, download the verified models once
in **Storage & Logs → Download OCR Models** or with `qalam --download-models`.
An ordinary conversion never starts that download itself.

The default `converted/` folder keeps earlier exports: a repeat uses names such
as `book (2).epub`. With an explicit output file or directory, pick a fresh
name rather than overwriting an existing file. All selected writers must
finish before their output is published. Markdown figures travel with the
adjacent `book.assets/` folder.

For mixed PDFs, the searchable PDF includes both the original selectable pages
and the OCR pages, in source order. A positive `--pages N` limits the export
to the first N leaves (or TIFF frames). JPEG, PNG and TIFF can produce reading
formats, not a searchable PDF; choose those formats explicitly. Check names,
numbers and page breaks against the source before publication.
