# 001 — Legacy Tesseract Dependency, Scattered Preferences, and Stacked Heading Merge

## Symptoms
1. Qalam v0.2.0 depended on an external `tesseract` binary (`-l fas_best`), which is not installed by default on a fresh Mac and scored `11.39%` whole-page error on scanned Persian books.
2. Preferences used `QSettings("persian-ebook", "persian-ebook")`, scattering a legacy plist outside Qalam's own data folder and leaving leftovers behind after removing the app.
3. The updater only opened a GitHub Releases webpage instead of performing verified 1-click in-app updates.
4. `ketab-ocr`'s default `BookRenderer._heading_text` merged stacked headings of clearly different heights (e.g. an H1 chapter title directly above an H2 subheading) into a single `<h3>` line, and emitted footnotes above tables during `flush()`.

## Root Cause
1. No pure-Python/ONNX Persian OCR engine existed when Qalam v0.2.0 was written.
2. Model/config/log paths had not been consolidated under a single root.
3. `updates.py` had no SHA-256 verification or macOS bundle swap helper.
4. `ketab-ocr`'s heading merger checks only vertical gap, not height ratio between consecutive heading lines.

## Permanent Fix & Regression Tests
- Integrated `ketab-ocr` v1.8.1 (Apache-2.0, ~223 MB ONNX) downloaded directly into `~/Library/Application Support/Qalam/models/ketab-ocr/` with live progress and zero `~/.cache/huggingface` leakage.
- Consolidated settings (`settings.json`), rotating logs (`logs/qalam.log`), cache, and models inside one self-contained root (`persian_ebook/paths.py`) + Trash-safe `tools/uninstall.sh`.
- Upgraded `persian_ebook/updates.py` to fail-closed HTTPS GitHub host allowlist + mandatory `SHA256SUMS.txt` + atomic detached `.app` swap into `~/.Trash` with rollback.
- Wrote `persian_ebook/ketab_engine.py` to split stacked headings when height differs by `>= 1.18×`, assign `h1`/`h2`/`h3` tiers, and flush footnotes at page bottom after tables.
- Regression coverage: `tests/test_v03_pipeline.py` and `scripts/check_harness.py`.
