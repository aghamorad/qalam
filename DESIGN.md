# Qalam — Persian OCR & Converter (`DESIGN.md`)

## Visual Direction
**Ink, Parchment & Neyshabur Teal** — an editorial bookmaker's workspace that feels calm, legible, and free of generic AI template aesthetics (no purple/blue gradients, no nested cards, no emoji UI icons).

### Palette Tokens
- **Light:** ground `#f2f0eb`, sheet `#fbfaf7`, border `#d9d4ca`, ink `#182122`, muted `#5d6a6c`, accent `#0e5a5c` (deep teal).
- **Dark:** ground `#111718`, sheet `#192224`, border `#2a373a`, ink `#edf2f1`, muted `#8fa0a3`, accent `#2bb8b0` (luminous teal).
- **Semantic:** ok `#166e49`/`#4fc793`, warn `#8f5900`/`#e6b050`, danger `#a63029`/`#ef7c73`.

### Typography & Layout
- Bundled **Vazirmatn** registered at startup for crisp Persian & Latin rendering on every Mac.
- Single focused vertical stack: header (name, 1-line subtitle, Persian/English switch) → dismissible update banner (hidden unless newer release exists) → generous drop zone → one flat Output & OCR card → primary Convert button + Show Output + Storage & Logs + About + version + muted `Made by Morad` credit.
- Full `Qt.RightToLeft` / `Qt.LeftToRight` layout flip when switching language.

### Document Typography (Exports)
- **Word (`.docx`):** `Vazirmatn`, `<w:bidi/>`, `<w:rtl/>` Persian runs + `<w:rtl w:val="0"/>` Latin runs, Navigation Pane `Heading1–6` in `#134044`, `<w:bidiVisual/>` RTL tables with `#EAF0EF` header row, borderless 2-column couplet tables, footnote hairline rule.
- **EPUB 3 & HTML:** `page-progression-direction="rtl"`, `dir="rtl"`, embedded `Vazirmatn`, generous `1.85` line height, responsive RTL tables, flexbox hemistich couplets, LTR `<pre><code>` blocks.
