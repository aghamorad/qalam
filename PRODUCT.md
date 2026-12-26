# Qalam — Persian OCR & Converter (`PRODUCT.md`)

## Purpose
Turn Persian PDFs and scanned page images into clean, properly formatted right-to-left documents — **EPUB 3**, **Word (`.docx`)**, **Markdown (`.md`)**, **HTML**, **Searchable PDF**, and optional **MOBI (KF8)** — with accurate heading hierarchy, typography, footnotes, poetry couplets, RTL tables, and embedded English handling.

## Target Users & Principles (75-Year-Old Rule)
- Works out of the box on **`Auto`** mode with zero accounts, zero API keys, and zero terminal setup.
- Clean born-digital PDFs use fast Apple PDFKit extraction; scanned PDFs, broken layers, and image files automatically use local **Ketab OCR v10 + Docling Heron layout detection** (Apache-2.0, pure ONNX Runtime on CPU).
- Full bilingual **English (LTR) / Persian (RTL)** UI switching live.
- **Observable & cleanly uninstallable:** settings, models, cache, and rotating logs all reside inside `~/Library/Application Support/Qalam/`; in-app **Storage & Logs** dialog and `tools/uninstall.sh` move recognized runtime entries to `~/.Trash`; unknown neighbors are retained.
- **Update checks:** Qalam offers the exact official stable release page. The current build does not automatically replace itself. A SHA-256 checksum verifies bytes, not the publisher's identity.

## Non-Goals
- No cloud uploads (100% local processing).
- No handwriting OCR in the default Apache-2.0 engine (Ketab OCR targets printed Persian text and books).
- Never stamp `"Made by Morad"` onto exported documents (UI only).
