"""Multi-format RTL exporters (Markdown & Word .docx) from Qalam's Structure.

Both the born-digital PDFKit path and the Ketab OCR path build the exact same
``Structure`` object, so EPUB, HTML, Word (.docx), and Markdown (.md) all carry
identical heading hierarchy, reading order, poetry couplets, RTL tables,
footnotes, code blocks, captions, and typography.

No "Made by Morad" credit is ever placed inside exported documents — that rule
applies strictly to software UI, never to documents.
"""

from __future__ import annotations

import io
from urllib.parse import quote
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from .render import RenderOptions
from .structure import Block, Structure

# --- Markdown -------------------------------------------------------------

_MD_SPECIAL = re.compile(r"([\\`*_\[\]|])")
_MD_BLOCK_START = re.compile(r"^(\s*)([#>+\-=]|[0-9]+[.)])")


def _md_escape(text: str) -> str:
    cleaned = " ".join(text.split())
    cleaned = _MD_SPECIAL.sub(r"\\\1", cleaned)
    return _MD_BLOCK_START.sub(lambda m: m.group(1) + "\\" + m.group(2), cleaned)


def _runs_markdown(block: Block) -> str:
    pieces: list[str] = []
    for text, bold, italic, sup in block.runs():
        if not text:
            continue
        escaped = _MD_SPECIAL.sub(r"\\\1", text)
        if sup:
            escaped = f"^{escaped}^"
        if bold and italic:
            escaped = f"***{escaped}***"
        elif bold:
            escaped = f"**{escaped}**"
        elif italic:
            escaped = f"*{escaped}*"
        pieces.append(escaped)
    return " ".join("".join(pieces).split())


def structure_to_markdown(structure: Structure, opts: RenderOptions) -> str:
    """Render a Qalam Structure into clean, logical-order UTF-8 Markdown."""
    out: list[str] = []
    if opts.title:
        out.append(f"# {_md_escape(opts.title)}")
    if opts.author:
        out.append(f"*{_md_escape(opts.author)}*")

    for b in structure.blocks:
        kind = b.kind
        if kind == "rule":
            out.append("---")
        elif kind.startswith("h") and kind[1:].isdigit():
            level = max(1, min(6, b.level or int(kind[1:])))
            text = _md_escape(b.text)
            if text:
                out.append(f"{'#' * level} {text}")
        elif kind == "poem":
            pairs = b.meta.get("pairs")
            if pairs:
                for right, left in pairs:
                    out.append(f"{_md_escape(right)}  \n{_md_escape(left)}")
            else:
                lines = [ln.strip() for ln in "".join(s.text for s in b.spans).split("\n") if ln.strip()]
                if lines:
                    out.append("  \n".join(_md_escape(ln) for ln in lines))
        elif kind == "note":
            if opts.keep_notes and b.text:
                out.append("> " + _md_escape(b.text))
        elif kind == "code":
            code = "".join(s.text for s in b.spans).rstrip("\n")
            if code:
                fence = "````" if "```" in code else "```"
                out.append(f"{fence}\n{code}\n{fence}")
        elif kind == "table":
            rows = b.meta.get("rows") or []
            if rows:
                md_rows = [[_md_escape(str(cell)) for cell in row] for row in rows]
                width = max(len(r) for r in md_rows)
                norm = [r + [""] * (width - len(r)) for r in md_rows]
                lines = [
                    "| " + " | ".join(norm[0]) + " |",
                    "|" + " --- |" * width,
                    *("| " + " | ".join(r) + " |" for r in norm[1:]),
                ]
                caption = (b.meta.get("caption") or "").strip()
                if caption:
                    out.append(f"*{_md_escape(caption)}*")
                out.append("\n".join(lines))
        elif kind == "figure":
            src = (b.meta.get("rel_src") or b.meta.get("src") or "").strip()
            caption = (b.meta.get("caption") or b.text or "").strip()
            if src:
                out.append(f"![{_md_escape(caption)}]({quote(src)})")
            if caption:
                out.append(f"*{_md_escape(caption)}*")
        elif kind == "caption":
            if b.text:
                out.append(f"*{_md_escape(b.text)}*")
        else:
            rendered = _runs_markdown(b) or _md_escape(b.text)
            if rendered:
                out.append(rendered)

    return "\n\n".join(chunk for chunk in out if chunk.strip()) + "\n"


def write_markdown(structure: Structure, out_path: str | Path, opts: RenderOptions) -> Path:
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(structure_to_markdown(structure, opts), encoding="utf-8")
    return path


# --- Word (.docx) ---------------------------------------------------------

_XML_HDR = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_W_NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"'
)
_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_LATIN_RUN = re.compile(r"([A-Za-z](?:[A-Za-z0-9 .,:;'\"()\-/&%+=?!]*[A-Za-z0-9)%.])?)")
_EMU_PER_PX = 914400 / 200
_MAX_IMG_WIDTH_EMU = int(6.1 * 914400)


def _x(text: str) -> str:
    return xml_escape(_BAD_XML.sub("", text), {'"': "&quot;"})


def _xml_run(text: str, rtl: bool, bold: bool = False, italic: bool = False, sup: bool = False) -> str:
    if not text:
        return ""
    rpr_parts: list[str] = []
    if bold:
        rpr_parts.append("<w:b/><w:bCs/>")
    if italic:
        rpr_parts.append("<w:i/><w:iCs/>")
    if sup:
        rpr_parts.append('<w:vertAlign w:val="superscript"/>')
    rpr_parts.append("<w:rtl/>" if rtl else '<w:rtl w:val="0"/>')
    rpr = f"<w:rPr>{''.join(rpr_parts)}</w:rPr>"
    return f'<w:r>{rpr}<w:t xml:space="preserve">{_x(text)}</w:t></w:r>'


def _bidi_runs(text: str, rtl: bool = True, bold: bool = False, italic: bool = False, sup: bool = False) -> str:
    if not rtl:
        return _xml_run(text, False, bold, italic, sup)
    parts = _LATIN_RUN.split(text)
    return "".join(
        _xml_run(piece, k % 2 == 0, bold, italic, sup)
        for k, piece in enumerate(parts)
        if piece
    )


def _block_runs(block: Block) -> str:
    out: list[str] = []
    for text, bold, italic, sup in block.runs():
        if text:
            out.append(_bidi_runs(text, rtl=True, bold=bold, italic=italic, sup=sup))
    return "".join(out)


def _para_xml(inner: str, style: str | None = None, extra_ppr: str = "") -> str:
    ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + extra_ppr
    return f"<w:p>{f'<w:pPr>{ppr}</w:pPr>' if ppr else ''}{inner}</w:p>"


_SPACER = '<w:p><w:pPr><w:spacing w:after="0"/></w:pPr></w:p>'


def _expand_table_grid(rows: list[list[str]], spans: list[list[list[int]]]):
    out: dict[tuple[int, int], tuple[str, int, bool, int]] = {}
    cid = 0
    for r_i, row in enumerate(rows):
        c_i = 0
        for k, text in enumerate(row):
            while (r_i, c_i) in out:
                c_i += 1
            rspan, cspan = 1, 1
            if r_i < len(spans) and k < len(spans[r_i]):
                rspan = max(1, int(spans[r_i][k][0]))
                cspan = max(1, int(spans[r_i][k][1]))
            for dr in range(rspan):
                for dc in range(cspan):
                    out[(r_i + dr, c_i + dc)] = (str(text), cid, dr == 0, rspan)
            cid += 1
            c_i += cspan
    if not out:
        return []
    height = max(r for r, _ in out) + 1
    width = max(c for _, c in out) + 1
    grid = []
    for r_i in range(height):
        row_cells = []
        for c_i in range(width):
            row_cells.append(out.get((r_i, c_i)) or ("", cid, True, 1))
            if (r_i, c_i) not in out:
                cid += 1
        grid.append(row_cells)
    return grid


def _table_xml(rows: list[list[str]], borders: bool, cell_style: str,
               spans: list[list[list[int]]] | None = None, header_shade: bool = False) -> str:
    grid = _expand_table_grid(rows, spans or [])
    if not grid:
        return ""
    width = max(len(r) for r in grid)
    total = 9000  # twips (A4 text width with 1-inch margins)
    col_w = max(400, total // width)
    edges = ("top", "left", "bottom", "right", "insideH", "insideV")
    border_xml = (
        "".join(f'<w:{e} w:val="single" w:sz="4" w:space="0" w:color="9AA5A6"/>' for e in edges)
        if borders else ""
    )
    cols_xml = f'<w:gridCol w:w="{col_w}"/>' * width
    out = [
        f'<w:tbl><w:tblPr><w:bidiVisual/><w:tblW w:w="{total}" w:type="dxa"/>'
        f'<w:jc w:val="center"/><w:tblBorders>{border_xml}</w:tblBorders>'
        f'<w:tblCellMar><w:top w:w="90" w:type="dxa"/><w:left w:w="120" w:type="dxa"/>'
        f'<w:bottom w:w="90" w:type="dxa"/><w:right w:w="120" w:type="dxa"/></w:tblCellMar>'
        f'<w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>{cols_xml}</w:tblGrid>'
    ]
    for r_i, row in enumerate(grid):
        tcs = []
        c = 0
        while c < len(row):
            text, cid, is_top, rspan = row[c]
            span_n = 1
            while c + span_n < len(row) and row[c + span_n][1] == cid:
                span_n += 1
            merge = (f'<w:gridSpan w:val="{span_n}"/>' if span_n > 1 else "") + (
                "" if rspan == 1 else ('<w:vMerge w:val="restart"/>' if is_top else "<w:vMerge/>")
            )
            shade = '<w:shd w:val="clear" w:color="auto" w:fill="EAF0EF"/>' if (header_shade and r_i == 0) else ""
            content = _para_xml(
                _bidi_runs(text if is_top else "", rtl=True, bold=(header_shade and r_i == 0)),
                style=cell_style,
            )
            tcs.append(f'<w:tc><w:tcPr><w:tcW w:w="{col_w * span_n}" w:type="dxa"/>{merge}{shade}</w:tcPr>{content}</w:tc>')
            c += span_n
        out.append("<w:tr>" + "".join(tcs) + "</w:tr>")
    out.append("</w:tbl>")
    return "".join(out)


def _picture_xml(rel_id: str, idx: int, size: tuple[int, int], alt: str, max_height_in: float = 7.5) -> str:
    cx, cy = size[0] * _EMU_PER_PX, size[1] * _EMU_PER_PX
    shrink = min(1.0, _MAX_IMG_WIDTH_EMU / max(1.0, cx), (max_height_in * 914400) / max(1.0, cy))
    cx_i, cy_i = int(cx * shrink), int(cy * shrink)
    return (
        '<w:p><w:pPr><w:pStyle w:val="Figure"/></w:pPr><w:r><w:drawing>'
        f'<wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx_i}" cy="{cy_i}"/>'
        f'<wp:docPr id="{idx}" name="Picture {idx}" descr="{_x(alt)}"/>'
        '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
        f'<pic:nvPicPr><pic:cNvPr id="{idx}" name="Picture {idx}"/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="{rel_id}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx_i}" cy="{cy_i}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
        "</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>"
    )


def _style_xml(sid: str, name: str, ppr: str = "", rpr: str = "", based: str = "Normal",
               extra: str = "", default: bool = False) -> str:
    base = f'<w:basedOn w:val="{based}"/>' if based else ""
    d_attr = ' w:default="1"' if default else ""
    return (
        f'<w:style w:type="paragraph"{d_attr} w:styleId="{sid}"><w:name w:val="{name}"/>'
        f"{base}{extra}<w:qFormat/><w:pPr>{ppr}</w:pPr><w:rPr>{rpr}</w:rPr></w:style>"
    )


def _effective_para_style(structure: Structure, opts: RenderOptions) -> str:
    if not opts.indent_paragraphs:
        return "none"
    if opts.paragraph_style in ("indent", "space"):
        return opts.paragraph_style
    return structure.paragraph_style if structure.paragraph_style in ("indent", "space") else "space"


def _styles_xml(font_family: str, opts: RenderOptions, para_mode: str = "space") -> str:
    font = _x(font_family or "Vazirmatn")
    align = "both" if opts.justify else "start"
    if para_mode == "indent":
        # Classic book typesetting: right-side first-line indent, zero paragraph gap.
        default_spacing = '<w:spacing w:after="0" w:line="380" w:lineRule="auto"/>'
        normal_ppr = '<w:ind w:firstLine="360"/>'
    elif para_mode == "none":
        default_spacing = '<w:spacing w:after="0" w:line="380" w:lineRule="auto"/>'
        normal_ppr = '<w:ind w:firstLine="0"/>'
    else:
        # Modern spaced typesetting: flush right, clean vertical gap between paragraphs.
        default_spacing = '<w:spacing w:after="140" w:line="380" w:lineRule="auto"/>'
        normal_ppr = '<w:ind w:firstLine="0"/>'
    heading_sizes = {1: 38, 2: 32, 3: 27, 4: 24, 5: 22, 6: 21}
    headings = "".join(
        _style_xml(
            f"Heading{lvl}",
            f"heading {lvl}",
            f'<w:bidi/><w:keepNext/><w:spacing w:before="340" w:after="120"/>'
            f'<w:jc w:val="right"/><w:outlineLvl w:val="{lvl - 1}"/>',
            f'<w:b/><w:bCs/><w:color w:val="134044"/>'
            f'<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>',
            extra='<w:next w:val="Normal"/>',
        )
        for lvl, sz in heading_sizes.items()
    )
    return (
        f"{_XML_HDR}<w:styles {_W_NS}>"
        "<w:docDefaults><w:rPrDefault><w:rPr>"
        f'<w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}" w:eastAsia="{font}"/>'
        '<w:sz w:val="22"/><w:szCs w:val="24"/><w:lang w:val="en-US" w:bidi="fa-IR"/>'
        "</w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>"
        f'<w:bidi/>{default_spacing}<w:jc w:val="{align}"/>'
        "</w:pPr></w:pPrDefault></w:docDefaults>"
        + _style_xml("Normal", "Normal", ppr=normal_ppr, based="", default=True)
        + _style_xml(
            "Title", "Title",
            '<w:bidi/><w:spacing w:before="240" w:after="160"/><w:jc w:val="center"/>',
            '<w:b/><w:bCs/><w:color w:val="0F2F33"/><w:sz w:val="46"/><w:szCs w:val="48"/>',
        )
        + _style_xml(
            "Subtitle", "Subtitle",
            '<w:bidi/><w:spacing w:after="360"/><w:jc w:val="center"/>',
            '<w:color w:val="4A5B5E"/><w:sz w:val="26"/><w:szCs w:val="28"/>',
        )
        + headings
        + _style_xml("Verse", "Verse", '<w:bidi/><w:spacing w:after="40"/><w:jc w:val="center"/>')
        + _style_xml(
            "Note", "Footnote",
            '<w:bidi/><w:pBdr><w:top w:val="single" w:sz="4" w:space="6" w:color="9AA5A6"/></w:pBdr>'
            '<w:spacing w:before="80" w:after="80" w:line="300" w:lineRule="auto"/>'
            '<w:ind w:hanging="240" w:start="240"/>',
            '<w:sz w:val="18"/><w:szCs w:val="20"/><w:color w:val="364244"/>',
        )
        + _style_xml(
            "Code", "Code",
            '<w:shd w:val="clear" w:color="auto" w:fill="F3F5F5"/><w:bidi w:val="0"/>'
            '<w:spacing w:after="0" w:line="240" w:lineRule="auto"/><w:jc w:val="left"/>',
            '<w:rFonts w:ascii="Courier New" w:hAnsi="Courier New" w:cs="Courier New"/><w:sz w:val="19"/>',
        )
        + _style_xml("TableText", "Table text", '<w:bidi/><w:spacing w:after="0" w:line="280" w:lineRule="auto"/><w:jc w:val="center"/>')
        + _style_xml("Figure", "Figure", '<w:keepNext/><w:spacing w:before="120" w:after="60"/><w:jc w:val="center"/>')
        + _style_xml("Caption", "caption", '<w:bidi/><w:spacing w:after="160"/><w:jc w:val="center"/>',
                     '<w:i/><w:iCs/><w:color w:val="4A5B5E"/><w:sz w:val="19"/><w:szCs w:val="20"/>')
        + "</w:styles>"
    )


def structure_to_docx_bytes(structure: Structure, opts: RenderOptions) -> bytes:
    """Build a valid RTL WordprocessingML (.docx) package in memory."""
    body: list[str] = []
    if opts.title:
        body.append(_para_xml(_bidi_runs(opts.title, rtl=True, bold=True), "Title"))
    if opts.author:
        body.append(_para_xml(_bidi_runs(opts.author, rtl=True), "Subtitle"))

    media: dict[str, tuple[str, bytes, tuple[int, int]]] = {}
    media_ext: dict[str, str] = {}

    def register_image(path_str: str) -> tuple[str, tuple[int, int]] | None:
        if path_str in media:
            rel, _, size = media[path_str]
            return rel, size
        p = Path(path_str)
        if not p.is_file():
            return None
        try:
            from PIL import Image
            data = p.read_bytes()
            with Image.open(io.BytesIO(data)) as im:
                size = im.size
        except Exception:
            return None
        rel = f"rIdImg{len(media) + 1}"
        ext = p.suffix.lower().lstrip(".") or "png"
        if ext == "jpg":
            ext = "jpeg"
        media[path_str] = (rel, data, size)
        media_ext[rel] = ext
        return rel, size

    para_mode = _effective_para_style(structure, opts)
    prev_kind = ""
    for b in structure.blocks:
        kind = b.kind
        if kind == "rule":
            body.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="6" w:color="C6D0D1"/></w:pBdr></w:pPr></w:p>')
        elif kind.startswith("h") and kind[1:].isdigit():
            lvl = max(1, min(6, b.level or int(kind[1:])))
            body.append(_para_xml(_block_runs(b) or _bidi_runs(b.text, bold=True), f"Heading{lvl}"))
        elif kind == "poem":
            pairs = b.meta.get("pairs")
            if pairs:
                body.append(_table_xml([[r, l] for r, l in pairs], borders=False, cell_style="Verse"))
                body.append(_SPACER)
            else:
                lines = [ln.strip() for ln in "".join(s.text for s in b.spans).split("\n") if ln.strip()]
                for ln in lines:
                    body.append(_para_xml(_bidi_runs(ln), "Verse"))
        elif kind == "note":
            if opts.keep_notes and b.text:
                body.append(_para_xml(_block_runs(b) or _bidi_runs(b.text), "Note"))
        elif kind == "code":
            code = "".join(s.text for s in b.spans).rstrip("\n")
            for ln in code.split("\n"):
                body.append(_para_xml(_bidi_runs(ln, rtl=False), "Code"))
        elif kind == "table":
            rows = b.meta.get("rows") or []
            if rows:
                caption = (b.meta.get("caption") or "").strip()
                if caption:
                    body.append(_para_xml(_bidi_runs(caption, italic=True), "Caption"))
                body.append(_table_xml(
                    rows,
                    borders=True,
                    cell_style="TableText",
                    spans=b.meta.get("spans") or [],
                    header_shade=True,
                ))
                body.append(_SPACER)
        elif kind == "figure":
            src = (b.meta.get("src") or "").strip()
            reg = register_image(src) if src else None
            caption = (b.meta.get("caption") or b.text or "").strip()
            if reg:
                rel_id, size = reg
                max_h = 0.55 if b.meta.get("label") == "ornament" else 7.2
                body.append(_picture_xml(rel_id, len(body) + 1, size, caption, max_height_in=max_h))
            if caption:
                body.append(_para_xml(_bidi_runs(caption, italic=True), "Caption"))
        elif kind == "caption":
            if b.text:
                body.append(_para_xml(_block_runs(b) or _bidi_runs(b.text, italic=True), "Caption"))
        else:
            inner = _block_runs(b)
            if inner:
                ppr_bits: list[str] = []
                if b.meta.get("gap"):
                    ppr_bits.append('<w:spacing w:before="200"/>')
                # Opening paragraph after a heading/poem/figure sits flush right in indent mode.
                if para_mode == "indent" and prev_kind in ("", "h1", "h2", "h3", "h4", "h5", "h6", "rule", "poem", "table", "figure"):
                    ppr_bits.append('<w:ind w:firstLine="0"/>')
                body.append(_para_xml(inner, "Normal", extra_ppr="".join(ppr_bits)))
        prev_kind = kind

    section = (
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
        'w:header="708" w:footer="708" w:gutter="0"/><w:bidi/></w:sectPr>'
    )
    document = f"{_XML_HDR}<w:document {_W_NS}><w:body>{''.join(body)}{section}</w:body></w:document>"

    rel_entries = []
    media_files: list[tuple[str, bytes]] = []
    used_exts: set[str] = set()
    for idx, (rel, data, _) in enumerate(media.values(), start=1):
        ext = media_ext[rel]
        used_exts.add(ext)
        name = f"image{idx}.{ext}"
        rel_entries.append(
            f'<Relationship Id="{rel}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
            f'Target="media/{name}"/>'
        )
        media_files.append((f"word/media/{name}", data))

    ext_defaults = "".join(
        f'<Default Extension="{ext}" ContentType="image/{ext}"/>'
        for ext in sorted(used_exts)
    )
    modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    author_tag = f"<dc:creator>{_x(opts.author)}</dc:creator>" if opts.author else ""
    files = {
        "[Content_Types].xml": (
            _XML_HDR
            + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Default Extension="xml" ContentType="application/xml"/>{ext_defaults}'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
            '<Override PartName="/docProps/core.xml" '
            'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>'
        ),
        "_rels/.rels": (
            _XML_HDR
            + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
            'Target="docProps/core.xml"/></Relationships>'
        ),
        "docProps/core.xml": (
            _XML_HDR
            + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{_x(opts.title or "Document")}</dc:title>'
            f'<dc:language>{_x(opts.language or "fa-IR")}</dc:language>{author_tag}'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{modified}</dcterms:modified>'
            "</cp:coreProperties>"
        ),
        "word/_rels/document.xml.rels": (
            _XML_HDR
            + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
            + "".join(rel_entries)
            + "</Relationships>"
        ),
        "word/document.xml": document,
        "word/styles.xml": _styles_xml(opts.font_family, opts, para_mode=para_mode),
    }

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
        for name, data in media_files:
            z.writestr(name, data, compress_type=zipfile.ZIP_STORED)
    return buf.getvalue()


def write_docx(structure: Structure, out_path: str | Path, opts: RenderOptions) -> Path:
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(structure_to_docx_bytes(structure, opts))
    return path
