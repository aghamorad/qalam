# Qalam — Persian OCR & Converter (`HANDOFF.md`)

**Updated:** 2026-12-21  
**Version:** `0.3.2` (`aghamorad/qalam`, `main`)

## Objective
Upgrade Qalam from v0.2.0 (Tesseract-only fallback, EPUB/MOBI only, scattered `QSettings`, link-only updater) into **Qalam — Persian OCR & Converter v0.3.0** (`قلم — نویسه‌خوان و تبدیل‌گر فارسی`) backed by **`ketab-ocr` v1.8.1** (Apache-2.0 ONNX), multi-format RTL exporters (EPUB 3, Word `.docx`, Markdown `.md`, HTML, Searchable PDF, optional MOBI), single-root observability, Trash-safe uninstallation, and fail-closed 1-click in-app self-updating.

## Research Findings
- **Dorna** (`PartAI/Dorna2-Llama3.1-8B-Instruct`) and **Ibn Sina** (`ibnsina-llm/ibnsina-1.5b`, `3b`) are **text-only Persian LLMs**, not OCR engines — they cannot read page images directly.
- **`ketab-ocr` 1.8.1** (`iw4p/ketab-ocr`, Apache-2.0, ~223 MB total ONNX) is the strongest lightweight open-source Persian printed-book OCR + layout engine: `0.10%` Arshasb, `0.67%` scanned books, `5.76%` whole-page error (vs Tesseract `11.39%`), Docling Heron RT-DETRv2 layout detector, couplet pairing, table grid detector, English line fallback, CPU-fast via ONNX Runtime with zero PyTorch.
- **`Bina 0.4 Microscopy`** (`Reza2kn/Bina-0.4-Microscopy`, 9.55M ONNX, CC-BY-NC-4.0) is stronger on handwriting/forms/newspapers, weaker on printed books (`1.88%` vs `0.67%`); left out of default bundle due to non-commercial license.

## Verified Changes
- `persian_ebook/__init__.py`: v0.3.0, new display names (`Qalam — Persian OCR & Converter` / `قلم — نویسه‌خوان و تبدیل‌گر فارسی`).
- `persian_ebook/paths.py`: single runtime root (`~/Library/Application Support/Qalam/`), `JsonSettings`, rotating `logs/qalam.log`, `storage_report()`, Trash-safe cleanup.
- `persian_ebook/ketab_engine.py`: direct model download into App Support (zero `~/.cache/huggingface` leakage), H1/H2/H3 heading-height splitting fix, page-bottom footnote ordering fix, poetry couplets, RTL tables, figures, searchable PDF.
- `persian_ebook/exporters.py`: TRUE RTL Word `.docx` (Vazirmatn, `<w:bidi/>`, `<w:rtl/>`, LTR Latin runs, `<w:bidiVisual/>`, Navigation Pane headings, zero app credit inside documents) + clean UTF-8 Markdown `.md`.
- `persian_ebook/render.py` & `epub.py`: table, code, figure, and hemistich couplet rendering + EPUB asset embedding + dark/light-aware HTML preview.
- `persian_ebook/convert.py` & `cli.py`: PDF + image support, `--format epub,docx,md,html,pdf,mobi|all`, `--engine auto|ketab|none|tesseract`, `--status`, `--download-models`, `--tail-log`, `--uninstall-data [--dry-run]`.
- `persian_ebook/updates.py`: fail-closed HTTPS GitHub allowlist + mandatory `SHA256SUMS.txt` + atomic `.app` swap into `~/.Trash` with rollback.
- `persian_ebook/gui.py`: Ink, Parchment & Deep Teal UI, live EN/FA RTL flip, multi-format checkboxes, engine selector, **Storage & Logs** dialog, 1-click update banner, `Made by Morad` footer credit, `More Apps by Morad` (no RANT).
- `tools/uninstall.sh`, `scripts/check_harness.py`, `PRODUCT.md`, `DESIGN.md`, `docs/failures/001-legacy-ocr-and-leftover-paths.md`, `tests/test_v03_pipeline.py`.

## Paths on This Mac
- Repo: `/Users/Morad/C3PO/Qalam`
- Venv: `/Users/Morad/C3PO/Qalam/.venv` (Python 3.12 + `ketab-ocr==1.8.1` + `PySide6==6.12.1`)
- App data & models: `~/Library/Application Support/Qalam/` (`models/ketab-ocr/`, `223.15 MB`)

## Verified v0.3.2 Accuracy Pass (`v7 @ 300 DPI` for Scanned Books)
- Benchmarked `v10`, `v7` (scanned books), and `v8` (classical) at `200 DPI` vs `300 DPI` on real 1972 *Malakut* errors (`0/9` fixed for `v10 @ 200`, `3/9` for `v10 @ 300`, **`5/9` for `v7 @ 300`**; 3-model confidence voting gave no extra gain over `v7 @ 300`, so kept simple).
- Full 92-page *Malakut* before (`v10 @ 200 DPI`) vs after (`v7 @ 300 DPI`, `92.5s`): **`8/12` tracked vintage-scan typos fixed** (`آقای 98/98`, `می‌دانست 31/31`, `کاری 21/21`, `تغییری 2/2`, `خنده‌دار`, `اینجور`, `جسپپ‌خاری`, `فصل شتم`), **stray Latin noise `1 → 0`**, Arabic `ي`/`ك`/`ى` `0`, words recovered `23,170 → 23,238`.
- Added `models/v7.onnx` to `MODEL_FILES` (`8/8` models, `235 MiB` / `246 MB` total); PDFs now use `v7 @ 300 DPI / 3200 px`, while standalone images/screenshots stay on `v10`.

## Verified v0.3.1 Polish (Real 92-Page *Malakut* Stress Test)
- Full 92-page scanned 1972 novel `صادقی، ملکوت (۱۳۴۰).pdf` converted in **`56.0s`** into all 5 RTL formats (`EPUB`, `DOCX`, `MD`, `HTML`, `Searchable PDF`): `857` blocks, `27` headings, `26` EPUB chapters, cover art preserved.
- Auto-detected **`indent`** mode directly from scanned right-edge bounding boxes (`x2` offset) across **both EPUB (`text-indent: 1.6em; margin-top: 0`) and Word `.docx` (`firstLine="360"`, `after="0"`)** — single-style rule enforced (never indent + gap together!).
- Added bilingual **Paragraphs / پاراگراف‌ها** selector (`Auto` / `First-line indent` / `Space between paragraphs`) in GUI and `--paragraph-style` in CLI.
- Fixed `.titlepage` CSS centering specificity (`.titlepage p, .titlepage .book-title, .titlepage .book-author`), preserved Persian dialogue dashes (`ـ ` → `– `) before tatweel stripping, added safe punctuation-spacing cleanup (ellipses preserved), and added unique chapter-header rescue for single-occurrence `Role.HEADER` openers.
- Verified: `check_harness.py` PASS (`v0.3.1`), `pytest -v` (`6 passed`), all 6 legacy suites PASS, visual screenshots inspected for centered title page, indented *Malakut* prose, and EN Light / FA Dark UI.

## Verified Release & CI (`be22d1f`)
- **GitHub Actions:** `Test Qalam` (`50767752369`) **PASS** (`check_harness.py`, `pytest`, 6 legacy suites, `calibre` KF8 MOBI, `EPUBCheck 5.4.0`, PyInstaller build, smoke-launch); `Build Qalam.app and attach to release` (`50767752582`) **PASS**.
- **Published release:** `https://github.com/aghamorad/qalam/releases/tag/v0.3.2` — `Qalam-v0.3.2-macos-arm64.zip` + `SHA256SUMS.txt`.
- **Installed & verified on this Mac:** `/Applications/Qalam.app` (`Qalam — Persian OCR & Converter` `0.3.2`), SHA-256 verified (`OK`), offscreen smoke-launch **PASS**.
- **Extra fixes in `be22d1f`:** switched CI from retired `macos-14` to `macos-15` + Python `3.12` + Ketab OCR model caching, added `SHA256SUMS.txt` publishing to `release-app.yml`, added `_rescue_footnotes()` (handles unruled bottom-of-page notes including BiDi `.1 ` and bare `2 `), added `python-docx` round-trip + EPUB XML + standalone image OCR (`v10`) tests, synced `README.md`, and preserved `4ab902b` (Benign Monster signature).

## Open / Optional Next Steps
- Package & release `v0.3.0` universal/arm64 `.app` zip + `SHA256SUMS.txt` on GitHub so packaged Macs can self-update directly.
- Optional future plugin mode for `Bina 0.4 Microscopy` (handwritten scans, user-downloaded under CC-BY-NC-4.0).
- Optional post-OCR proofreading bridge to **Virastar** (or local `ibnsina-3b`).
