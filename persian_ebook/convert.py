"""Unified conversion pipeline shared by both the CLI and the GUI.

    auto (default):
      - Clean born-digital PDF -> PDFKit (fast vector text + bold/italic spans)
      - Scanned / broken PDF   -> Ketab OCR v10 + Docling Heron layout
      - Images (.png/.jpg/...) -> Ketab OCR v10 + Docling Heron layout

    ketab:      always run Ketab OCR v10 + layout (even over a messy OCR layer)
    none:       PDFKit text layer only (never downloads or runs OCR)
    tesseract:  optional legacy Tesseract fas_best fallback if installed

All routes build the exact same ``Structure`` object and write any combination
of RTL EPUB 3, Word (.docx), Markdown (.md), standalone HTML, Searchable PDF,
and optional KF8 MOBI (via calibre).
"""

from __future__ import annotations

import os
import re
import shutil
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import epub, exporters, ketab_engine, ocr, paths, render
from .export_batch import ExportBatch
from .extract import Document, extract_pdf, open_readable_pdf
from .fonts import FontChoice, pick
from .mobi import build_mobi
from .normalize import NormalizeOptions, looks_mirrored, normalize
from .render import RenderOptions
from .structure import Structure, build

_TRAILING_JUNK = re.compile(r"\s*[\(\[]?(?:نسخه|نسخهٔ|ویرایش|چاپ)[^\)\]]*[\)\]]?$")
_SEPARATOR = re.compile(r"\s*[،,]\s*")

VALID_FORMATS = ("epub", "docx", "md", "html", "pdf", "mobi")
VALID_ENGINES = ("auto", "ketab", "none", "tesseract")
VALID_PARA_STYLES = ("auto", "indent", "space")
SUPPORTED_INPUT_SUFFIXES = frozenset({".pdf", *ketab_engine.IMAGE_EXTENSIONS})


@dataclass
class ConvertResult:
    source: Path
    epub_path: Path | None = None
    docx_path: Path | None = None
    md_path: Path | None = None
    html_path: Path | None = None
    searchable_pdf_path: Path | None = None
    mobi_path: Path | None = None
    preview_path: Path | None = None
    engine_used: str = ""
    pages_read: int = 0
    pages_total: int = 0
    blocks: int = 0
    headings: int = 0
    scanned_pages: int = 0
    ocr_pages: int = 0
    counts: dict = field(default_factory=dict)
    font: str = ""
    warnings: list[str] = field(default_factory=list)
    elapsed: float = 0.0
    title: str = ""
    author: str = ""

    @property
    def output_paths(self) -> list[Path]:
        items = (
            self.epub_path,
            self.docx_path,
            self.md_path,
            self.html_path,
            self.searchable_pdf_path,
            self.mobi_path,
        )
        return [p for p in items if p is not None]

    @property
    def primary_path(self) -> Path | None:
        outs = self.output_paths
        return outs[0] if outs else self.preview_path

    def layer_note(self) -> str:
        if not self.scanned_pages:
            return ""
        if self.ocr_pages:
            return f"  ({self.ocr_pages} of {self.scanned_pages} read by OCR)"
        return f"  ({self.scanned_pages} with no text layer)"

    def report(self) -> str:
        outputs = ", ".join(p.name for p in self.output_paths)
        lines = [
            f"{self.source.name} -> {outputs or 'no output'}",
            f"  engine       {self.engine_used or 'pdfkit'}",
            f"  pages        {self.pages_read}/{self.pages_total}" + self.layer_note(),
            f"  blocks       {self.blocks}  {self.counts}",
            f"  headings     {self.headings}",
            f"  font         {self.font or 'none embedded'}",
            f"  time         {self.elapsed:.1f}s",
        ]
        lines += [f"  warning      {w}" for w in self.warnings]
        return "\n".join(lines)


def parse_formats(output_format: str | list[str] | tuple[str, ...] | set[str]) -> list[str]:
    """Normalize format specs ('epub', 'both', 'epub,docx,md', 'all', list)."""
    if isinstance(output_format, (list, tuple, set)):
        raw = [str(x).strip().lower() for x in output_format if str(x).strip()]
    else:
        token = str(output_format or "epub").strip().lower()
        if token == "both":
            return ["epub", "mobi"]
        if token == "all":
            return ["epub", "docx", "md", "html", "pdf"]
        raw = [part.strip() for part in token.split(",") if part.strip()]

    out: list[str] = []
    for fmt in raw:
        if fmt == "word":
            fmt = "docx"
        elif fmt == "markdown":
            fmt = "md"
        elif fmt == "searchable-pdf":
            fmt = "pdf"
        if fmt not in VALID_FORMATS:
            raise ValueError(f"Unknown output format: {fmt}")
        if fmt not in out:
            out.append(fmt)
    if not out:
        raise ValueError("At least one output format must be selected.")
    return out


def guess_title_author_from_path(source: Path, meta: dict | None = None) -> tuple[str, str]:
    meta = meta or {}
    title = (meta.get("title") or "").strip()
    author = (meta.get("author") or "").strip()
    if title:
        return title, author
    stem = _TRAILING_JUNK.sub("", source.stem).strip()
    parts = [p.strip() for p in _SEPARATOR.split(stem) if p.strip()]
    if len(parts) >= 2 and not author:
        return "، ".join(parts[1:]), parts[0]
    return stem, author


def guess_title_author(doc: Document) -> tuple[str, str]:
    return guess_title_author_from_path(doc.path, doc.meta)


def normalize_document(doc: Document, opts: NormalizeOptions | None = None) -> dict:
    """Normalize every span in place. Returns aggregated repair counts."""
    opts = opts or NormalizeOptions()
    opts = replace(opts, strip_whitespace=False)
    for page in doc.pages:
        for line in page.lines:
            for span in line.spans:
                span.text = normalize(span.text, opts)
    return dict(opts.reported)


def build_structure(doc: Document, keep_notes: bool = True) -> Structure:
    return build(doc, keep_notes=keep_notes)


def render_options(doc: Document | None = None, title: str = "", author: str = "",
                   font: FontChoice | None = None, **overrides) -> RenderOptions:
    del doc
    opts = RenderOptions(
        title=title or "",
        author=author or "",
        font_family=font.family if font else "Vazirmatn",
    )
    for k, v in overrides.items():
        if v is not None and hasattr(opts, k):
            setattr(opts, k, v)
    return opts


def _resolve_target(requested: Path | None, out_dir: Path, stem: str, ext: str, single: bool) -> Path:
    if requested is None:
        return out_dir / f"{stem}{ext}"
    if requested.is_dir() or not requested.suffix:
        return requested / f"{stem}{ext}"
    if single:
        if requested.suffix.lower() != Path("out" + ext).suffix:
            raise ValueError(f"Output extension must be {Path('out' + ext).suffix}, or select a folder.")
        return requested
    raise ValueError("Choose an output folder, not a filename, for multiple formats.")


def _probe_needs_ketab(doc: Document) -> bool:
    """True if the PDF has missing, broken, or backwards (visual-order) layers."""
    if not doc.pages:
        return True
    unreadable = sum(1 for p in doc.pages if p.unreadable)
    if unreadable > 0:
        return True
    # Catch PDFs (e.g. Qt/InDesign exports) whose embedded text layer is stored
    # visually backwards so PDFKit emits reversed Persian words.
    sample = " ".join(ln.text for p in doc.pages[:5] for ln in p.lines)
    if len(sample) >= 80 and looks_mirrored(sample):
        return True
    return False


def convert(source: str | Path, out_path: str | Path | None = None,
            title: str = "", author: str = "", font_name: str = "",
            max_pages: int | None = None, keep_notes: bool = True,
            want_preview: bool = False,
            output_format: str | list[str] | tuple[str, ...] | set[str] = "epub",
            use_ocr: bool = True, ocr_engine: str = "auto",
            paragraph_style: str = "auto",
            ocr_dpi: int = ocr.DPI, progress=None,
            **render_overrides) -> ConvertResult:
    """Convert one PDF or image into one or more properly formatted RTL outputs."""
    started = time.monotonic()
    logger = paths.get_logger()
    source = Path(source)
    if not source.is_file():
        raise FileNotFoundError(f"{source.name}: file not found")
    if max_pages is not None and (isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1):
        raise ValueError("The page limit must be a positive whole number.")
    suffix = source.suffix.lower()
    if suffix not in SUPPORTED_INPUT_SUFFIXES:
        raise ValueError(f"Unsupported input file type: {suffix or source.name}")

    engine_choice = (ocr_engine or "auto").strip().lower()
    if not use_ocr and engine_choice == "auto":
        engine_choice = "none"
    if engine_choice not in VALID_ENGINES:
        raise ValueError(f"Unknown OCR engine: {engine_choice}")

    para_choice = (paragraph_style or "auto").strip().lower()
    if para_choice not in VALID_PARA_STYLES:
        raise ValueError(f"Unknown paragraph style: {para_choice}")

    formats = parse_formats(output_format)
    if want_preview and "html" not in formats:
        preview_extra = True
    else:
        preview_extra = False

    def step(frac: float, msg: str):
        if progress:
            progress(frac, msg)

    is_image = suffix in ketab_engine.IMAGE_EXTENSIONS
    if is_image and engine_choice == "tesseract":
        raise ValueError("The Tesseract route accepts PDFs only. Choose Ketab for images.")
    if is_image and engine_choice == "none":
        raise ValueError("Image files require OCR. Switch engine to Auto or Ketab OCR.")

    warnings: list[str] = []
    asset_bytes: dict[str, bytes] = {}
    searchable_src: Path | None = None
    work_dir: Path | None = None
    batch: ExportBatch | None = None
    engine_used = "pdfkit"
    pages_read = 0
    pages_total = 0
    scanned_pages = 0
    ocr_pages = 0
    meta: dict = {}

    try:
        use_ketab = False
        doc: Document | None = None

        if is_image or engine_choice == "ketab":
            if not is_image:
                open_readable_pdf(source)  # same document permissions as text-layer mode
            use_ketab = True
        else:
            step(0.03, "Reading PDF text layer…")
            if engine_choice == "tesseract":
                doc = extract_pdf(source, max_pages=max_pages, use_ocr=True,
                                  ocr_dpi=ocr_dpi, progress=lambda d, t: step(0.05 + 0.30 * (d / max(1, t)), f"Tesseract OCR… {d}/{t}"))
                engine_used = "tesseract" if doc.ocr_pages else "pdfkit"
            else:
                # Inspect the embedded PDF text layer first without invoking Tesseract.
                doc = extract_pdf(source, max_pages=max_pages, use_ocr=False, probe_only=(engine_choice == "auto"))
                if engine_choice == "auto" and _probe_needs_ketab(doc) and ketab_engine.is_available():
                    # Any scanned or broken page triggers Ketab OCR cleanly.
                    use_ketab = True
                    scanned_pages = doc.scanned_pages
                elif engine_choice == "auto" and _probe_needs_ketab(doc) and not ketab_engine.is_available():
                    raise ValueError("This PDF needs OCR. Install Ketab OCR or explicitly choose another engine.")

        if use_ketab:
            if not ketab_engine.is_available():
                raise RuntimeError("Ketab OCR package is not installed in this environment.")
            work_dir = ketab_engine.make_work_dir()
            structure, pages_read, pages_total, searchable_src, asset_bytes = (
                ketab_engine.run_ketab_ocr(
                    source,
                    work_dir,
                    max_pages=max_pages,
                    keep_notes=keep_notes,
                    want_searchable_pdf=("pdf" in formats and not is_image),
                    progress=step,
                )
            )
            engine_used = "ketab-ocr (v7/v10 @ 300dpi + layout)"
            ocr_pages = pages_read
            scanned_pages = max(scanned_pages, pages_read)
            warnings.append(
                f"{pages_read} page(s) read with Ketab OCR ({'v7 @ 300 DPI' if not is_image else 'v10'}) + Docling layout analysis."
            )
            if not is_image:
                try:
                    meta_doc = extract_pdf(source, max_pages=1, use_ocr=False)
                    meta = meta_doc.meta
                except Exception:
                    meta = {}
        else:
            assert doc is not None
            if not doc.pages:
                raise ValueError(f"{source.name}: no pages could be read")
            step(0.35, "Normalizing Persian text…")
            repairs = normalize_document(doc)
            step(0.55, "Detecting headings & structure…")
            structure = build_structure(doc, keep_notes=keep_notes)
            pages_read = len(doc.pages)
            pages_total = doc.total_pages
            scanned_pages = doc.scanned_pages
            ocr_pages = doc.ocr_pages
            meta = doc.meta
            if doc.ocr_missing:
                warnings.append(f"{doc.ocr_missing} page(s) had no readable text layer.")
            if doc.ocr_error == "tesseract-missing":
                warnings.append("Tesseract is not installed on this Mac.")
            elif doc.ocr_error == "ocr-failed":
                warnings.append("OCR failed on unreadable pages.")
            arabic, persian = doc.arabic_letters()
            if arabic > persian and arabic + persian > 500:
                warnings.append(
                    f"Arabic yeh/kaf outnumbered Persian ({arabic} vs {persian}); normalized to Persian forms."
                )
            if repairs.get("brackets_repaired"):
                warnings.append(f"{repairs['brackets_repaired']} mirrored bracket pair(s) repaired.")

        if not structure.blocks and (formats != ["pdf"] or not searchable_src):
            raise ValueError("No readable text or figures found. Check the source or select OCR for a scan.")

        guess_t, guess_a = guess_title_author_from_path(source, meta)
        final_title = title.strip() or guess_t
        final_author = author.strip() or guess_a

        step(0.78, "Selecting Persian font…")
        font = pick(font_name or None)
        if font is None:
            warnings.append("No Persian font found on this machine.")
        elif not font.redistributable:
            warnings.append(
                f"Redistribution license for '{font.family}' is not verified; check before publishing."
            )

        overrides = {k: v for k, v in render_overrides.items() if k not in ("title", "author")}
        opts = render_options(
            title=final_title, author=final_author, font=font,
            keep_notes=keep_notes, paragraph_style=para_choice, **overrides,
        )

        out_dir = source.parent / "converted"
        requested = Path(out_path) if out_path is not None else None
        single = len(formats) == 1
        stem = source.stem

        result = ConvertResult(
            source=source,
            engine_used=engine_used,
            pages_read=pages_read,
            pages_total=pages_total,
            blocks=len(structure.blocks),
            headings=len(structure.outline()),
            scanned_pages=scanned_pages,
            ocr_pages=ocr_pages,
            counts=dict(structure.counts()),
            font=font.family if font else "",
            warnings=warnings,
            title=final_title,
            author=final_author,
        )

        # Select a coherent set of names before writing anything, including the
        # sidecar figures. A normal GUI rerun makes a new copy, never overwrites.
        pdf_from_layer = (not is_image and doc is not None and not use_ketab
                          and all(p.text_chars > 0 and not p.defect and not p.ocr for p in doc.pages))
        if "pdf" in formats and not (searchable_src or pdf_from_layer):
            raise ValueError("Searchable PDF needs a readable PDF layer or Ketab OCR on a PDF; "
                             "deselect PDF for images or the Tesseract route.")
        suffixes = {fmt: "." + fmt for fmt in formats}
        if "pdf" in formats:
            suffixes["pdf"] = ".searchable.pdf"
        for copy_no in range(1, 10001):
            name = stem if copy_no == 1 else f"{stem} ({copy_no})"
            targets = {fmt: _resolve_target(requested, out_dir, name, ext, single)
                       for fmt, ext in suffixes.items()}
            if preview_extra:
                targets["preview"] = next(iter(targets.values())).with_suffix(".preview.html")
            if asset_bytes and "md" in formats:
                targets["figures"] = targets["md"].with_suffix(".assets")
            if requested is not None or not any(os.path.lexists(p) for p in targets.values()):
                break
        else:
            raise FileExistsError("Too many existing exports. Choose another destination.")
        batch = ExportBatch(list(targets.values()))
        stage = {fmt: batch.staged(p) for fmt, p in targets.items()}
        if "epub" in formats or "mobi" in formats:
            built = stage.get("epub") or (batch.root / ".mobi-input.epub")
            step(0.83, "Writing RTL EPUB 3…")
            epub.build(structure, built, opts, font=font, asset_bytes=asset_bytes)
            if "mobi" in formats:
                step(0.88, "Building KF8 MOBI via calibre…")
                build_mobi(built, stage["mobi"])
        if "docx" in formats:
            step(0.90, "Writing RTL Word (.docx)…")
            exporters.write_docx(structure, stage["docx"], opts)
        if "md" in formats:
            step(0.93, "Writing Markdown (.md)…")
            md_structure = structure
            if asset_bytes:
                rel_dir = targets["figures"].name
                stage["figures"].mkdir()
                for rel, data in asset_bytes.items():
                    (stage["figures"] / Path(rel).name).write_bytes(data)
                md_structure = replace(structure, blocks=[
                    replace(b, meta={**b.meta, "rel_src": f"{rel_dir}/{Path(b.meta['rel_src']).name}"})
                    if b.kind == "figure" and b.meta.get("rel_src") in asset_bytes else b
                    for b in structure.blocks])
            exporters.write_markdown(md_structure, stage["md"], opts)
        if "html" in formats or preview_extra:
            step(0.96, "Writing RTL HTML…")
            (stage.get("html") or stage["preview"]).write_text(
                render.preview_html(structure, opts, epub._font_files(font), asset_bytes=asset_bytes),
                encoding="utf-8")
        if "pdf" in formats:
            if searchable_src is not None:
                shutil.copyfile(searchable_src, stage["pdf"])
            elif pages_read == pages_total:
                shutil.copyfile(source, stage["pdf"])
            else:
                import pikepdf
                with pikepdf.Pdf.open(source) as original:
                    del original.pages[pages_read:]
                    original.save(stage["pdf"])
        batch.publish()
        for fmt, attr in (("md","md_path"),("epub","epub_path"),("mobi","mobi_path"),
                          ("html","html_path"),("docx","docx_path"),("pdf","searchable_pdf_path"),
                          ("preview","preview_path")):
            setattr(result, attr, targets.get(fmt))

        result.elapsed = time.monotonic() - started
        logger.info(
            "converted file=%s engine=%s pages=%d/%d blocks=%d headings=%d formats=%s elapsed=%.2fs warnings=%d",
            source.name,
            engine_used,
            pages_read,
            pages_total,
            result.blocks,
            result.headings,
            ",".join(formats),
            result.elapsed,
            len(warnings),
        )
        step(1.0, "Done")
        return result
    except Exception as exc:
        logger.error("convert_failed file=%s error=%s: %s", source.name, type(exc).__name__, exc)
        raise
    finally:
        if batch is not None:
            batch.close()
        if work_dir is not None:
            ketab_engine.cleanup_temp(work_dir)
