"""Lightweight local Persian OCR & layout engine backed by Ketab OCR (ONNX).

All models are downloaded directly into ``paths.ketab_model_dir()``
(``~/Library/Application Support/Qalam/models/ketab-ocr/``) — nothing is ever
scattered into ``~/.cache/huggingface``. The models are Apache-2.0 ONNX files
(~223 MB total) running cleanly on laptop CPU via ONNX Runtime with zero
PyTorch dependency.

This module turns ``ketab-ocr``'s analysed ``Page`` objects directly into
Qalam's ``Structure`` model while fixing two layout edge cases discovered in
local benchmarking:

1. Stacked headings of clearly different heights (e.g. a large chapter title
   immediately above a smaller section heading) are kept separate and assigned
   distinct ``h1`` / ``h2`` / ``h3`` levels instead of merging into one line.
2. Footnotes are flushed at the bottom of each page after body prose, couplets,
   and tables, rather than interrupting a table.
"""

from __future__ import annotations

import re
import hashlib
import os
import urllib.parse
import urllib.request
from functools import lru_cache
import shutil
import tempfile
from collections import Counter
from pathlib import Path
from typing import Callable, Sequence

from . import paths
from .extract import Span
from .normalize import NormalizeOptions, normalize
from .structure import Block, Structure

KETAB_REPO_ID = "iw4p/ketab-ocr"
KETAB_REVISION = "v1.8.1"

# Upstream revision and Git/LFS blob IDs from the v1.8.1 download receipts.
# The 40-character config ID is a Git blob ID; ONNX assets use SHA-256.
MODEL_COMMIT = "0ba393d07de65852f465f76abdf794e17837456a"
MODEL_ETAGS = {
    "config.json": "90b2e9da34b34bdd38f8ab3de36602a237ed5034",
    "models/v10.onnx": "98208e30cc78d10baa4db833f6152904b70ff36d9690fb96dc310ae23e15d144",
    "models/v7.onnx": "322291160d4137ac84399aef269410b11c4aa2afb4169f44c7ed7e3ab5415188",
    "book/lines.onnx": "6e58ad7b36ebe196f8dfabc26bb5a47e2dde247d8aba0c084149a00ef67af85e",
    "book/layout.onnx": "64adb853ad237a360abba97dbebd40e57e6074368c1ad6673b11430e9d0a565d",
    "book/couplets.onnx": "dde9a28ca81d40702cce02293f76321425727a976eb74cddb74b15693f649139",
    "book/english.onnx": "4fe33db7096d5f684c4432f857f395c82a6cdfae783bee493aff207ee1e888fb",
    "book/tables.onnx": "d57a942af6a2f57d6a4a0372573c696a2379bf5857c45e2ac69993f3b334514b",
}
_MAX_MODEL_BYTES = 256 << 20

IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"})

MODEL_FILES: tuple[tuple[str, str], ...] = (
    ("config.json", "Model config"),
    ("models/v10.onnx", "Persian text reader (v10 — modern/photos)"),
    ("models/v7.onnx", "Persian text reader (v7 — scanned books)"),
    ("book/lines.onnx", "Text line detector"),
    ("book/layout.onnx", "Page layout detector (Docling Heron)"),
    ("book/couplets.onnx", "Poetry couplet matcher"),
    ("book/english.onnx", "English line reader"),
    ("book/tables.onnx", "Table grid detector"),
)

# Scanned-book rendering targets verified on 1972 lead-type scans (Malakut):
# 300 DPI / 3200 px with v7 cut vintage-scan errors sharply vs 200 DPI + v10.
SCAN_DPI = 300
SCAN_MAX_SIDE = 3200

# Headings whose height differs by more than this ratio are separate tiers
# (e.g., H1 chapter title above H2 section heading), not wrapped lines.
_HEADING_HEIGHT_SPLIT = 1.18

# Unique top-margin chapter markers mistakenly flagged as running headers by
# layout detection (e.g. "-فصل اول" on page 5 of Malakut).
_CHAPTER_HEADER_RE = re.compile(
    r"^[\s\-–—ـ_]*(فصل|بخش|گفتار|دفتر|مقدمه|پیشگفتار|پیش‌گفتار|دیباچه|خاتمه|"
    r"پیوست|ضمیمه|کتابنامه|منابع|نمایه|فهرست|chapter|part)\b.{0,45}$",
    re.IGNORECASE,
)

# Leading tatweel/dash used in Persian novels as a dialogue dash.
_DIALOGUE_DASH_RE = re.compile(r"^\s*[ـ\-–—_]\s*(?=[آ-ی])")

# Safe punctuation spacing fixes (never touches ellipses ". . ." or decimals).
_SPACE_BEFORE_PUNCT_RE = re.compile(r"(?<!\.)\s+([،؛؟!:])")
_SPACE_BEFORE_STOP_RE = re.compile(r"(?<![.\s])\s+\.(?!\s*\.)")
_GLUED_AFTER_PUNCT_RE = re.compile(r"([،؛؟])(?=[آ-ی])")


def clean_ocr_punctuation(text: str) -> str:
    """Apply safe Persian punctuation spacing without altering words or ellipses."""
    if not text:
        return ""
    text = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)
    text = _SPACE_BEFORE_STOP_RE.sub(".", text)
    text = _GLUED_AFTER_PUNCT_RE.sub(r"\1 ", text)
    return text


def _rescue_chapter_headers(pages) -> int:
    """Promote unique top-margin chapter titles misclassified as Role.HEADER."""
    from ketab_ocr.book.roles import Role

    key_counts: Counter[str] = Counter()
    for page in pages:
        seen_on_page: set[str] = set()
        for ln in page.lines:
            if ln.role == Role.HEADER:
                key = re.sub(r"[\s\-–—ـ_۰-۹0-9]", "", ln.text or "")
                if key:
                    seen_on_page.add(key)
        for key in seen_on_page:
            key_counts[key] += 1

    rescued = 0
    for page in pages:
        for ln in page.lines:
            if ln.role != Role.HEADER:
                continue
            raw = (ln.text or "").strip()
            key = re.sub(r"[\s\-–—ـ_۰-۹0-9]", "", raw)
            if key and key_counts.get(key, 0) == 1 and _CHAPTER_HEADER_RE.match(raw):
                ln.text = re.sub(r"^[\s\-–—ـ_]+|[\s\-–—ـ_]+$", "", raw)
                ln.role = Role.HEADING
                ln.start = True
                rescued += 1
    return rescued


# Footnote marker at start of line (handles "1. ", BiDi ".1 ", and bare "1 ").
_FOOTNOTE_MARKER_RE = re.compile(
    r"^(?:[۰-۹0-9]{1,2}\s*[.\-–)]\s*|[.\-–)]\s*[۰-۹0-9]{1,2}\s+|[۱-۹1-9]\s+)\S"
)


def _rescue_footnotes(pages, body_h: float) -> int:
    """Promote unruled bottom-of-page numbered notes misclassified as Role.BODY."""
    from ketab_ocr.book.roles import Role

    rescued = 0
    for page in pages:
        page_h = float(getattr(page, "height", 0) or 0)
        if page_h <= 0:
            continue
        body_bottom = max(
            (float(ln.box[3]) for ln in page.lines if ln.role == Role.BODY and ln.box[1] / page_h < 0.78),
            default=0.0,
        )
        for ln in page.lines:
            if ln.role != Role.BODY:
                continue
            y0_rel = float(ln.box[1]) / page_h
            h = _line_height(ln.box)
            text = (ln.text or "").strip()
            if y0_rel < 0.78 or h > body_h * 0.90:
                continue
            gap_above = float(ln.box[1]) - body_bottom if body_bottom else 0.0
            if _FOOTNOTE_MARKER_RE.match(text) and (not body_bottom or gap_above >= body_h * 1.5):
                ln.role = Role.FOOTNOTE
                ln.start = True
                rescued += 1
    return rescued


def _detect_paragraph_style(pages) -> str:
    """Detect whether the scanned book marks paragraphs by RTL first-line indent."""
    from ketab_ocr.book.roles import Role

    indented = 0
    checked = 0
    for page in pages:
        page_w = float(getattr(page, "width", 0) or 0)
        if page_w <= 0:
            continue
        cont_rights = sorted(
            float(ln.box[2])
            for ln in page.lines
            if ln.role == Role.BODY and not ln.start and (ln.box[2] - ln.box[0]) > page_w * 0.45
        )
        if len(cont_rights) < 3:
            continue
        margin_r = cont_rights[int(len(cont_rights) * 0.8)]
        for ln in page.lines:
            if ln.role == Role.BODY and ln.start:
                checked += 1
                # Right edge shifted left by >= 2.5% of page width = RTL first-line indent.
                if (margin_r - float(ln.box[2])) >= page_w * 0.025:
                    indented += 1
    if checked >= 3 and (indented / checked) >= 0.45:
        return "indent"
    return "space"


def model_dir() -> Path:
    return paths.ketab_model_dir()


@lru_cache(maxsize=64)
def _blob_matches(p: Path, expected: str, identity: tuple[int, ...]) -> bool:
    # Metadata is part of the cache key only; first validation is a full hash.
    alg = "sha1" if len(expected) == 40 else "sha256"
    with p.open("rb") as f:
        stat = os.fstat(f.fileno())
        if _file_key(stat) != identity:
            return False
        h = hashlib.new(alg)
        if alg == "sha1":
            h.update(f"blob {stat.st_size}\0".encode("ascii"))
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
        return _file_key(os.fstat(f.fileno())) == identity and h.hexdigest() == expected


def _file_key(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_ctime_ns, st.st_mtime_ns


def _model_matches(p: Path, rel: str) -> bool:
    paths.assert_owned_path(p)
    try:
        if not p.is_file():
            return False
        st = p.stat()
        return 0 < st.st_size <= _MAX_MODEL_BYTES and _blob_matches(p, MODEL_ETAGS[rel], _file_key(st))
    except (OSError, KeyError):
        return False


def models_status() -> dict:
    """Return exact per-file install state and byte totals for Ketab OCR."""
    root = model_dir()
    files = []
    present = 0
    total_bytes = 0
    for rel, label in MODEL_FILES:
        p = root / rel
        exists = _model_matches(p, rel)
        size = p.stat().st_size if exists else 0
        if exists:
            present += 1
            total_bytes += size
        files.append({
            "file": rel,
            "label": label,
            "installed": exists,
            "bytes": size,
            "human": paths.format_bytes(size),
        })
    return {
        "engine": "ketab-ocr",
        "repo": KETAB_REPO_ID,
        "revision": KETAB_REVISION,
        "dir": str(root),
        "installed_count": present,
        "total_count": len(MODEL_FILES),
        "ready": present == len(MODEL_FILES),
        "total_bytes": total_bytes,
        "total_human": paths.format_bytes(total_bytes),
        "files": files,
    }


def is_available() -> bool:
    """True when the ketab-ocr Python package is importable."""
    try:
        import ketab_ocr  # noqa: F401
        return True
    except ImportError:
        return False


def require_models() -> Path:
    """Conversion never initiates a network request or uses unchecked models."""
    if not models_status()["ready"]:
        raise RuntimeError("OCR models are missing or damaged. Use Storage & Logs → "
                           "Download OCR Models or run qalam --download-models.")
    return model_dir()


class _ModelRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        host = parsed.hostname or ""
        if (parsed.scheme != "https" or parsed.netloc != host or not (
                host in {"huggingface.co", "hf.co"} or
                host.endswith(".hf.co") or host.endswith(".huggingface.co"))):
            raise RuntimeError("Unexpected OCR model download host.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download_model(rel: str, output: Path) -> None:
    # Public immutable URL; deliberately no Hub token, implicit account, Xet
    # cache, credentials in logs, or downloads to the system-wide HF cache.
    if rel not in MODEL_ETAGS:
        raise RuntimeError("Unknown OCR model.")
    url = f"https://huggingface.co/{KETAB_REPO_ID}/resolve/{MODEL_COMMIT}/{rel}"
    req = urllib.request.Request(url, headers={"User-Agent": "Qalam-OCR"})
    with urllib.request.build_opener(_ModelRedirect()).open(req, timeout=60) as resp:
        if resp.status != 200:
            raise RuntimeError("Model server did not return a complete file.")
        length = resp.headers.get("Content-Length")
        if length is not None and (not length.isdecimal() or not 0 < int(length) <= _MAX_MODEL_BYTES):
            raise RuntimeError("Invalid model size.")
        size = 0
        with output.open("xb") as out:
            for chunk in iter(lambda: resp.read(1 << 18), b""):
                size += len(chunk)
                if size > _MAX_MODEL_BYTES:
                    raise RuntimeError("Model exceeded its size limit.")
                out.write(chunk)
        if length is not None and size != int(length):
            raise RuntimeError("Interrupted OCR model download.")


def ensure_models(progress: Callable[[float, str], None] | None = None) -> Path:
    """Explicit acquisition only: authenticate each blob before atomic promotion."""
    root = model_dir()
    paths.assert_owned_path(root)
    root.mkdir(parents=True, exist_ok=True)
    # Do not silently overwrite an existing corrupt or customized file. A
    # user can explicitly move their old model folder to Trash first.
    missing = []
    for rel, label in MODEL_FILES:
        target = root / rel
        if _model_matches(target, rel):
            continue
        if os.path.lexists(target):
            raise RuntimeError(f"Existing OCR model does not match the reviewed release: {rel}. "
                               "Nothing replaced. Move Models to Trash, then download again.")
        missing.append((rel, label))
    for idx, (rel, label) in enumerate(missing):
        if progress:
            progress(idx / len(missing), f"Downloading OCR model: {label} ({idx + 1}/{len(missing)})…")
        target = root / rel
        paths.assert_owned_path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".qalam-model-", dir=root) as work:
            part = Path(work) / "download"
            _download_model(rel, part)
            if not _model_matches(part, rel):
                raise RuntimeError(f"OCR model checksum mismatch: {rel}. Nothing replaced.")
            paths.assert_owned_path(target)
            try:
                os.link(part, target)
            except FileExistsError:
                if not _model_matches(target, rel):
                    raise RuntimeError(f"OCR model changed during download: {rel}. Nothing replaced.")
    verified = require_models()
    if progress:
        progress(1., "OCR models verified and ready")
    return verified


def _norm_text(text: str, opts: NormalizeOptions, is_dialogue_start: bool = False) -> str:
    if not text:
        return ""
    has_dash = False
    raw = text
    if is_dialogue_start and _DIALOGUE_DASH_RE.match(raw):
        has_dash = True
        raw = _DIALOGUE_DASH_RE.sub("", raw, count=1)
    cleaned = normalize(raw, opts)
    cleaned = clean_ocr_punctuation(cleaned)
    if has_dash and cleaned:
        return f"– {cleaned}"
    return cleaned


def _line_height(box: Sequence[float]) -> float:
    return max(1.0, float(box[3]) - float(box[1]))


def _body_median_height(pages) -> float:
    from ketab_ocr.book.roles import Role

    heights = sorted(
        _line_height(ln.box)
        for p in pages
        for ln in p.lines
        if ln.role == Role.BODY and ln.text.strip()
    )
    if not heights:
        return 24.0
    return heights[len(heights) // 2]


def _heading_level(height: float, body_h: float, tiers: list[float]) -> int:
    """Map a heading's vertical ink height into h1..h3 cleanly."""
    if len(tiers) >= 2:
        # Compare against the tallest distinct heading tiers seen in the book.
        for idx, tier_h in enumerate(tiers[:3]):
            if height >= tier_h * 0.90:
                return idx + 1
        return 3
    ratio = height / max(1.0, body_h)
    if ratio >= 1.75:
        return 1
    if ratio >= 1.32:
        return 2
    return 3


def _compute_heading_tiers(pages) -> list[float]:
    """Cluster heading heights top-down into up to 3 tiers separated by 18%."""
    from ketab_ocr.book.roles import Role

    heights = sorted(
        (_line_height(ln.box) for p in pages for ln in p.lines if ln.role == Role.HEADING),
        reverse=True,
    )
    tiers: list[float] = []
    for h in heights:
        if not tiers or tiers[-1] / max(1.0, h) >= _HEADING_HEIGHT_SPLIT:
            tiers.append(h)
        if len(tiers) >= 3:
            break
    return tiers


def _make_span(text: str, box=(0.0, 0.0, 0.0, 0.0), bold: bool = False) -> Span:
    font = "Vazirmatn-Bold" if bold else "Vazirmatn"
    return Span(
        text=text,
        size=round(_line_height(box), 1),
        font=font,
        flags=0,
        bbox=tuple(float(v) for v in box),
    )


def _asset_to_block(asset, lines, page_no: int, asset_dir: Path, opts: NormalizeOptions) -> Block | None:
    label = asset.label
    caption = _norm_text(" ".join(lines[i].text for i in asset.caption_lines if 0 <= i < len(lines)), opts)
    if label == "table" and asset.cells:
        norm_rows = [[_norm_text(cell, opts) for cell in row] for row in asset.cells]
        meta = {
            "rows": norm_rows,
            "spans": asset.spans or [],
            "caption": caption,
        }
        return Block(kind="table", spans=[_make_span(caption)], page=page_no, meta=meta)

    src_path = asset_dir / asset.file if asset.file else None
    if src_path is None or not src_path.is_file():
        return None
    meta = {
        "src": str(src_path),
        "rel_src": f"assets/{asset.file}",
        "caption": caption,
        "label": label,
    }
    return Block(kind="figure", spans=[_make_span(caption)], page=page_no, meta=meta)


def _pages_to_structure(pages, asset_dir: Path, keep_notes: bool = True) -> Structure:
    """Convert analysed Ketab OCR pages into Qalam's clean Structure."""
    from ketab_ocr.book.layout.book_rules import fix_book
    from ketab_ocr.book.roles import OUT_OF_FLOW, Role

    fix_book(pages)
    _rescue_chapter_headers(pages)
    body_h = _body_median_height(pages)
    _rescue_footnotes(pages, body_h)
    detected_para_style = _detect_paragraph_style(pages)
    opts = NormalizeOptions(
        strip_bidi=True,
        decompose_presentation_forms=True,
        fold_arabic_to_persian=True,
        persian_digits=True,
        ascii_to_persian_digits=False,
        drop_tatweel=True,
        drop_zwj=True,
        collapse_whitespace=True,
        strip_whitespace=True,
        repair_zwnj=True,
        repair_brackets=True,
        repair_harakat=True,
        zwnj_mi_prefix=False,   # preserve printed Persian spacing from OCR
    )

    tiers = _compute_heading_tiers(pages)
    blocks: list[Block] = []
    open_para: list[str] = []

    def flush_para():
        nonlocal open_para
        if not open_para:
            return
        text = " ".join(part for part in open_para if part).strip()
        open_para = []
        if text:
            blocks.append(Block(kind="p", spans=[_make_span(text)], page=current_page_no))

    current_page_no = 0
    for page_no, page in enumerate(pages):
        current_page_no = page_no
        lines = page.lines
        partner = {a: b for a, b in page.pairs} | {b: a for a, b in page.pairs}
        in_asset = {
            i
            for a in page.assets
            if a.label in ("table", "picture") and not a.text
            for i, ln in enumerate(lines)
            if (a.box[0] <= (ln.box[0] + ln.box[2]) / 2 <= a.box[2]
                and a.box[1] <= (ln.box[1] + ln.box[3]) / 2 <= a.box[3])
        }
        caption_lines = {i for a in page.assets for i in a.caption_lines}
        pending_assets = sorted(range(len(page.assets)), key=lambda k: page.assets[k].box[1])
        done: set[int] = set()
        page_notes: list[str] = []
        code_lines: list[str] = []

        def flush_code():
            if not code_lines:
                return
            blocks.append(Block(
                kind="code",
                spans=[_make_span("\n".join(code_lines))],
                page=page_no,
            ))
            code_lines.clear()

        def emit_assets_before(y_limit: float | None):
            while pending_assets:
                idx = pending_assets[0]
                asset = page.assets[idx]
                if y_limit is not None and asset.box[1] >= y_limit:
                    break
                pending_assets.pop(0)
                flush_code()
                flush_para()
                blk = _asset_to_block(asset, lines, page_no, asset_dir, opts)
                if blk is not None:
                    blocks.append(blk)

        order = list(page.order)
        pos = 0
        while pos < len(order):
            i = order[pos]
            pos += 1
            if i in done or i in in_asset or i in caption_lines:
                continue
            line = lines[i]
            if line.role in OUT_OF_FLOW:
                continue
            if line.role == Role.FOOTNOTE:
                text = _norm_text(line.text, opts)
                if not text:
                    continue
                if page_notes and not line.start:
                    page_notes[-1] = f"{page_notes[-1]} {text}"
                else:
                    page_notes.append(text)
                continue

            emit_assets_before(float(line.box[1]))

            if line.role == Role.CODE:
                flush_para()
                code_lines.append(line.text)
                continue
            flush_code()

            if line.role == Role.POETRY and i in partner:
                flush_para()
                j = partner[i]
                done.add(i)
                done.add(j)
                right = _norm_text(lines[i].text, opts)
                left = _norm_text(lines[j].text, opts)
                if right or left:
                    blocks.append(Block(
                        kind="poem",
                        spans=[_make_span(f"{right}\n{left}", line.box)],
                        page=page_no,
                        meta={"pairs": [(right, left)]},
                    ))
                continue

            if line.role == Role.HEADING:
                flush_para()
                h_cur = _line_height(line.box)
                parts = [_norm_text(line.text, opts)]
                done.add(i)
                prev_box = line.box
                # Merge consecutive heading lines ONLY when they look like a
                # true wrapped heading: same height tier, tight gap, matching
                # alignment (both centered or both right-aligned), and not a
                # chapter title followed by a distinct subheading.
                page_w = float(getattr(page, "width", 0) or 1)
                def _is_centered(box) -> bool:
                    return abs(((box[0] + box[2]) / 2.0) - (page_w / 2.0)) < page_w * 0.08
                prev_centered = _is_centered(prev_box)
                while pos < len(order):
                    nxt_i = order[pos]
                    if nxt_i in done or nxt_i in in_asset or nxt_i in caption_lines:
                        pos += 1
                        continue
                    nxt = lines[nxt_i]
                    if nxt.role != Role.HEADING:
                        break
                    h_nxt = _line_height(nxt.box)
                    ratio = max(h_cur, h_nxt) / max(1.0, min(h_cur, h_nxt))
                    gap = nxt.box[1] - prev_box[3]
                    nxt_centered = _is_centered(nxt.box)
                    # Different horizontal alignment = separate heading levels.
                    if nxt_centered != prev_centered:
                        break
                    if ratio >= _HEADING_HEIGHT_SPLIT or gap >= 0.55 * h_cur or gap < -0.5 * h_cur:
                        break
                    # Don't merge two short lines starting with chapter/section cues.
                    prev_w = prev_box[2] - prev_box[0]
                    if not prev_centered and prev_w < page_w * 0.45:
                        break
                    parts.append(_norm_text(nxt.text, opts))
                    done.add(nxt_i)
                    prev_box = nxt.box
                    pos += 1
                title = " ".join(p for p in parts if p).strip()
                if title:
                    level = _heading_level(h_cur, body_h, tiers)
                    blocks.append(Block(
                        kind=f"h{level}",
                        spans=[_make_span(title, line.box, bold=True)],
                        page=page_no,
                        level=level,
                    ))
                continue

            if line.role == Role.CAPTION:
                flush_para()
                text = _norm_text(line.text, opts)
                if text:
                    blocks.append(Block(kind="caption", spans=[_make_span(text, line.box)], page=page_no))
                continue

            text = _norm_text(line.text, opts, is_dialogue_start=bool(line.start))
            if not text:
                continue
            if line.start:
                flush_para()
            open_para.append(text)

        flush_code()
        emit_assets_before(None)
        if page_notes:
            flush_para()
            if keep_notes:
                for idx, note_text in enumerate(page_notes, start=1):
                    blocks.append(Block(
                        kind="note",
                        spans=[_make_span(note_text)],
                        page=page_no,
                        meta={"note": f"{page_no + 1}_{idx}"},
                    ))

    flush_para()
    sizes = Counter(b.kind for b in blocks)
    return Structure(
        blocks=blocks,
        body_size=round(body_h, 1),
        stats=dict(sizes),
        paragraph_style=detected_para_style,
    )


def _check_image_size(image):
    if image.width * image.height > 36_000_000:
        raise ValueError("This image exceeds 36 megapixels; resize or split it before OCR.")


def _write_full_searchable_pdf(source, analyzed, pages_dir, candidate):
    """The upstream writer outputs ONLY pages needing OCR. Patch those back
    into a copy of the input; never discard interleaved original text pages.
    Keep the original page-tree objects (bookmarks and internal destinations).
    """
    import pikepdf
    from ketab_ocr.book.output.searchable_pdf import write_searchable_pdf

    if not analyzed or any(p.source is None or p.source.index != i
                           for i, p in enumerate(analyzed)):
        raise ValueError("OCR did not return the requested PDF pages in order.")
    if not any(p.source.has_text or any(ln.visual.strip() for ln in p.lines) for p in analyzed):
        raise ValueError("No searchable text was found on the requested PDF pages.")
    indices = [p.source.index for p in analyzed if not p.source.has_text]
    with pikepdf.Pdf.open(source) as full:
        if len(analyzed) > len(full.pages):
            raise ValueError("OCR page count does not match the source.")
        if not indices and len(analyzed) == len(full.pages):
            shutil.copyfile(source, candidate)
            return
        del full.pages[len(analyzed):]
        if indices:
            delta = candidate.with_name("ocr-pages-only.pdf")
            written = write_searchable_pdf(analyzed, pages_dir, delta)
            if written != len(indices):
                raise ValueError("Searchable PDF writer did not produce all requested OCR pages.")
            with pikepdf.Pdf.open(delta) as replacement:
                if len(replacement.pages) != written:
                    raise ValueError("Searchable PDF page count changed unexpectedly.")
                for i, pg in zip(indices, replacement.pages):
                    # Only content and resources need replacement on pages that
                    # retained their source frame. Otherwise keep the rebuilt
                    # page geometry from the OCR writer.
                    original = full.pages[i]
                    if (list(original.mediabox) == list(pg.mediabox)
                            and list(original.cropbox) == list(pg.cropbox)
                            and original.obj.get("/Rotate", 0) == pg.obj.get("/Rotate", 0)):
                        for key in ("/Contents", "/Resources"):
                            obj = pg.obj[key]
                            original.obj[key] = full.copy_foreign(replacement.make_indirect(obj))
                    else:
                        imported = pikepdf.Page(full.copy_foreign(pg.obj))
                        original.emplace(imported)
        full.save(candidate)


def _iter_pages_hi_res(source: Path, page_nums: Sequence[int] | None, is_pdf: bool):
    """Render PDF pages at 300 DPI (up to 3200 px) for maximum Persian OCR accuracy."""
    from ketab_ocr.book.source import PageImage, _is_scan, colour_or_gray
    from ketab_ocr.book.page import Source

    if not is_pdf:
        from PIL import Image, ImageOps
        with Image.open(source) as image:
            for number in page_nums or range(1, getattr(image, "n_frames", 1) + 1):
                image.seek(number - 1)
                _check_image_size(image)
                # Process one source frame at a time; don't inflate all TIFF pages.
                yield PageImage(f"{source.stem[:30]}_p{number:04d}",
                                colour_or_gray(ImageOps.exif_transpose(image)), None)
        return

    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(source))
    try:
        numbers = page_nums or range(1, len(pdf) + 1)
        for number in numbers:
            if not 1 <= number <= len(pdf):
                raise ValueError(f"{source.name} has {len(pdf)} pages, no page {number}")
            page = pdf[number - 1]
            width, height = page.get_size()
            scale = min(SCAN_DPI / 72.0, SCAN_MAX_SIDE / max(width, height))
            scan = _is_scan(page, width * height)
            has_text = not scan and page.get_textpage().count_chars() > 20
            image = colour_or_gray(page.render(scale=scale).to_pil())
            yield PageImage(
                f"{source.stem[:30]}_p{number:04d}",
                image,
                Source(str(source), number - 1, scale, has_text, scan),
            )
    finally:
        pdf.close()


def run_ketab_ocr(
    source: Path,
    work_dir: Path,
    *,
    max_pages: int | None = None,
    keep_notes: bool = True,
    want_searchable_pdf: bool = False,
    progress: Callable[[float, str], None] | None = None,
) -> tuple[Structure, int, int, Path | None, dict]:
    """Run Ketab OCR + Docling layout analysis on a PDF or image file.

    PDFs automatically use the scanned-book specialist reader (``v7`` at 300 DPI),
    while standalone images/screenshots use ``v10``.

    Returns ``(structure, pages_read, pages_total, searchable_pdf_path_or_None, asset_bytes_map)``.
    """
    from ketab_ocr.book.convert import load_models
    from ketab_ocr.book.layout.analyze import analyze_page
    if progress:
        progress(0.04, "Checking OCR models…")

    is_pdf = source.suffix.lower() == ".pdf"
    if is_pdf:
        import pypdfium2 as pdfium
        with pdfium.PdfDocument(str(source)) as pdf_doc:
            total_pages = len(pdf_doc)
    else:
        from PIL import Image
        with Image.open(source) as header:
            _check_image_size(header)
            total_pages = getattr(header, "n_frames", 1)
            if total_pages > 1 and header.format != "TIFF":
                raise ValueError("Animated images cannot be treated as book pages. Export a TIFF or PDF.")
    limit = min(total_pages, max_pages) if max_pages is not None else total_pages
    if limit <= 0:
        raise ValueError("No pages selected for OCR.")
    page_nums = range(1, limit + 1)
    # Provision only on explicit request (CLI --download-models / Storage).
    m_dir = require_models()
    reader_version = "v7" if is_pdf else "v10"
    if progress:
        progress(0.28, f"Loading Ketab OCR ({reader_version} + layout)…")
    models = load_models(version=reader_version, model_dir=m_dir)

    assets_dir = work_dir / "assets"
    pages_dir = work_dir / "pages"
    assets_dir.mkdir(parents=True, exist_ok=True)
    pages_dir.mkdir(parents=True, exist_ok=True)

    analyzed = []
    for k, item in enumerate(_iter_pages_hi_res(source, page_nums, is_pdf)):
        if progress:
            progress(
                0.30 + 0.45 * (k / max(1, limit)),
                f"Reading page {k + 1}/{limit} with Ketab OCR…",
            )
        result = analyze_page(models, item.name, item.image, item.source)
        for name, crop in result.crops.items():
            crop.save(assets_dir / name)
        if want_searchable_pdf and item.source is not None and item.source.scan:
            item.image.save(pages_dir / f"{item.name}.jpg", quality=85)
        analyzed.append(result.page)

    if progress:
        progress(0.76, "Building RTL headings, tables & structure…")
    structure = _pages_to_structure(analyzed, assets_dir, keep_notes=keep_notes)

    searchable_pdf: Path | None = None
    if want_searchable_pdf and is_pdf:
        candidate = work_dir / "searchable.pdf"
        _write_full_searchable_pdf(source, analyzed, pages_dir, candidate)
        searchable_pdf = candidate

    asset_bytes: dict[str, bytes] = {}
    for b in structure.blocks:
        if b.kind == "figure":
            src = Path(b.meta.get("src") or "")
            if src.is_file():
                asset_bytes[f"assets/{src.name}"] = src.read_bytes()

    return structure, len(analyzed), total_pages, searchable_pdf, asset_bytes


def copy_assets_beside(asset_bytes: dict[str, bytes], target_dir: Path) -> None:
    """Write extracted figures into ``target_dir/assets/`` for HTML/Markdown."""
    if not asset_bytes:
        return
    for rel, data in asset_bytes.items():
        dest = target_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


# Only directories acquired by this process may be disposed. Keep device and
# inode with the original path so a renamed/replaced directory is not selected.
_work_dirs: dict[Path, tuple[int,int]] = {}


def cleanup_temp(path: Path) -> None:
    key = _work_dirs.pop(path, None)
    if key is None:
        raise ValueError("Not a temporary conversion owned by this process.")
    paths.assert_owned_path(path)
    if not path.exists():
        return
    stat = path.stat()
    if (stat.st_dev, stat.st_ino) != key:
        raise ValueError("Temporary directory changed; retained for review.")
    shutil.rmtree(path)


def make_work_dir() -> Path:
    base = paths.cache_dir()
    paths.assert_owned_path(base)
    base.mkdir(parents=True, exist_ok=True)
    created = Path(tempfile.mkdtemp(prefix="run-", dir=str(base)))
    stat = created.stat()
    _work_dirs[created] = (stat.st_dev, stat.st_ino)
    return created
