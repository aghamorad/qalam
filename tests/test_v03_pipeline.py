"""Regression tests for Qalam v0.3.0: paths/uninstall, updater security, RTL exporters, and Ketab OCR."""

from __future__ import annotations

import hashlib
import os
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from persian_ebook import convert as conv_mod
from persian_ebook import exporters, ketab_engine, paths, updates
from persian_ebook.extract import Span
from persian_ebook.render import RenderOptions
from persian_ebook.structure import Block, Structure


def _sample_structure() -> Structure:
    def sp(txt: str, bold: bool = False) -> list[Span]:
        return [Span(txt, 14.0, "Vazirmatn-Bold" if bold else "Vazirmatn", 0, (0, 0, 100, 20))]

    blocks = [
        Block("h1", sp("فصل اول: تاریخ معاصر", True), 0, level=1),
        Block("h2", sp("مقدمهٔ پژوهش", True), 0, level=2),
        Block("p", sp("این یک متن فارسی دربارهٔ Cambridge University Press و عدد ۱۳۸۸ است."), 0),
        Block("poem", sp("بنی آدم اعضای یک پیکرند\nکه در آفرینش ز یک گوهرند"), 0,
              meta={"pairs": [("بنی آدم اعضای یک پیکرند", "که در آفرینش ز یک گوهرند")]}),
        Block("table", sp(""), 0, meta={
            "caption": "جدول ۱",
            "rows": [["دوره", "سال", "شهر"], ["قاجار", "۱۲۸۵", "تهران"]],
            "spans": [],
        }),
        Block("code", sp("print('hello')"), 0),
        Block("note", sp("۱. یک پانوشت آزمایشی است."), 0, meta={"note": "1_1"}),
    ]
    return Structure(blocks=blocks, body_size=14.0, stats={"h1": 1, "h2": 1},
                     paragraph_style="space")


def test_paths_single_root_and_trash_uninstall(monkeypatch, tmp_path):
    data = tmp_path / "qalam-data"
    fake_trash = tmp_path / ".Trash"
    monkeypatch.setenv("QALAM_DATA_DIR", str(data))
    monkeypatch.setattr(paths.Path, "home", lambda: tmp_path)

    s = paths.JsonSettings()
    s.setValue("language", "fa")
    assert s.path == data / "settings.json"
    assert paths.JsonSettings().value("language") == "fa"

    log = paths.get_logger("qalam.test")
    log.info("health_check ok=true")
    assert paths.log_file().is_file()
    assert "health_check ok=true" in paths.tail_log(10)

    rep = paths.storage_report()
    assert rep["data_dir"] == str(data)
    assert rep["total_bytes"] > 0

    dry = paths.clear_app_data(include_legacy=False, dry_run=True)
    assert {item.name for item, _ in dry} == {'settings.json', 'logs'} and data.exists()

    moved = paths.clear_app_data(include_legacy=False, dry_run=False)
    assert {item.name for item, _ in moved} == {'settings.json', 'logs'}
    assert not data.exists()
    assert fake_trash.exists() and list(fake_trash.iterdir())


def test_updater_fail_closed_security(tmp_path):
    assert updates.is_newer("0.3.1", "0.3.0")
    assert not updates.is_newer("0.3.0", "0.3.0")
    assert updates.validate_url("https://github.com/aghamorad/qalam/releases/download/v0.3.0/Qalam.zip")
    with pytest.raises(updates.UpdateError):
        updates.validate_url("http://github.com/aghamorad/qalam/releases/download/v0.3.0/Qalam.zip")
    with pytest.raises(updates.UpdateError):
        updates.validate_url("https://evil.example/Qalam.zip")

    f = tmp_path / "Qalam.zip"
    f.write_bytes(b"hello qalam")
    good = hashlib.sha256(b"hello qalam").hexdigest()
    assert updates.verify_sha256(f, good)
    assert not updates.verify_sha256(f, "0" * 64)

    sums = updates.parse_checksums(f"{good}  Qalam-0.3.0.zip\n")
    assert sums["Qalam-0.3.0.zip"] == good

    missing_sums = updates.ReleaseInfo(
        "0.3.1", "v0.3.1", "Qalam-0.3.1.zip",
        "https://github.com/aghamorad/qalam/releases/download/v0.3.1/Qalam-0.3.1.zip",
        "",
    )
    with pytest.raises(updates.UpdateError, match="SHA256SUMS.txt"):
        updates.download_and_verify(missing_sums, tmp_path / "dl")

    # The current distribution lacks a trusted Developer ID. Do not silently
    # clear Gatekeeper quarantine or schedule an unsigned live bundle swap.
    assert not updates.can_self_replace(tmp_path / "Qalam.app")
    with pytest.raises(updates.UpdateError, match="Automatic replacement is disabled"):
        updates.install_update(missing_sums)


def test_markdown_and_rtl_docx_exporters(tmp_path):
    st = _sample_structure()
    opts = RenderOptions(title="آزمون قلم", author="نویسندهٔ آزمایشی", font_family="Vazirmatn")

    md_path = exporters.write_markdown(st, tmp_path / "out.md", opts)
    md = md_path.read_text(encoding="utf-8")
    assert "# آزمون قلم" in md
    assert "# فصل اول: تاریخ معاصر" in md
    assert "## مقدمهٔ پژوهش" in md
    assert "| دوره | سال | شهر |" in md
    assert "> ۱. یک پانوشت آزمایشی است." in md
    assert "print('hello')" in md
    assert "Made by Morad" not in md

    docx_path = exporters.write_docx(st, tmp_path / "out.docx", opts)
    assert docx_path.is_file()
    with zipfile.ZipFile(docx_path) as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        styles_xml = zf.read("word/styles.xml").decode("utf-8")
        core_xml = zf.read("docProps/core.xml").decode("utf-8")
    # Every XML part must parse cleanly.
    ET.fromstring(doc_xml)
    ET.fromstring(styles_xml)
    ET.fromstring(core_xml)

    assert "<w:bidi/>" in doc_xml
    assert "<w:bidiVisual/>" in doc_xml
    assert "<w:rtl/>" in doc_xml
    assert '<w:rtl w:val="0"/>' in doc_xml  # English run left-to-right
    assert "Heading1" in doc_xml and "Heading2" in doc_xml
    assert "Vazirmatn" in styles_xml
    assert "fa-IR" in core_xml
    assert "Made by Morad" not in doc_xml and "Made by Morad" not in core_xml
    assert "Ketab OCR" not in core_xml


def test_ketab_ocr_end_to_end_scanned_pdf(tmp_path):
    status = ketab_engine.models_status()
    if not status["ready"]:
        pytest.skip("Ketab OCR models not downloaded in App Support")

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PIL import Image
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QImage, QPainter, QPen

    app = QGuiApplication.instance() or QGuiApplication([])
    del app
    font_dir = Path(__file__).resolve().parents[1] / "persian_ebook" / "data" / "fonts"
    fid = QFontDatabase.addApplicationFont(str(font_dir / "Vazirmatn-Regular.ttf"))
    QFontDatabase.addApplicationFont(str(font_dir / "Vazirmatn-Bold.ttf"))
    fam = QFontDatabase.applicationFontFamilies(fid)[0]

    W, H = 1654, 2339
    img = QImage(W, H, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.setPen(QColor("#111111"))

    f_h1 = QFont(fam, 44); f_h1.setBold(True)
    f_h2 = QFont(fam, 30); f_h2.setBold(True)
    f_body = QFont(fam, 22)
    f_note = QFont(fam, 16)
    p.setFont(f_h1)
    p.drawText(QRectF(140, 140, W - 280, 100), int(Qt.AlignmentFlag.AlignCenter), "فصل اول: تاریخ و فرهنگ معاصر")
    p.setFont(f_h2)
    p.drawText(QRectF(140, 290, W - 280, 70), int(Qt.AlignmentFlag.AlignRight), "مقدمهٔ پژوهش")
    p.setFont(f_body)
    p.drawText(
        QRectF(140, 380, W - 280, 360),
        int(Qt.AlignmentFlag.AlignRight | Qt.TextFlag.TextWordWrap),
        "پژوهش دربارهٔ تاریخ کتاب در ایران نشان می‌دهد حروف پ، چ، ژ و گ و اعداد ۱۳۸۸ باید کاملاً درست حفظ شوند.",
    )
    p.drawText(QRectF(W // 2 + 20, 800, W // 2 - 160, 70), int(Qt.AlignmentFlag.AlignCenter), "بنی آدم اعضای یک پیکرند")
    p.drawText(QRectF(140, 800, W // 2 - 160, 70), int(Qt.AlignmentFlag.AlignCenter), "که در آفرینش ز یک گوهرند")

    top, left, tw, rh = 980, 200, W - 400, 90
    cw = tw // 3
    p.setPen(QPen(QColor("#333333"), 3))
    rows = [["دوره", "سال", "شهر"], ["قاجار", "۱۲۸۵", "تهران"]]
    for r_i, row in enumerate(rows):
        for c_i, cell in enumerate(row):
            x = left + (2 - c_i) * cw
            y = top + r_i * rh
            p.drawRect(x, y, cw, rh)
            f = QFont(fam, 20); f.setBold(r_i == 0)
            p.setFont(f)
            p.drawText(QRectF(x, y, cw, rh), int(Qt.AlignmentFlag.AlignCenter), cell)

    p.setPen(QPen(QColor("#666666"), 2))
    p.drawLine(W - 560, 2040, W - 140, 2040)
    p.setFont(f_note)
    p.drawText(QRectF(140, 2065, W - 280, 120), int(Qt.AlignmentFlag.AlignRight | Qt.TextFlag.TextWordWrap),
               "۱. این یک پانوشت آزمایشی دربارهٔ Cambridge University Press است.")
    p.end()

    png_path = tmp_path / "scan.png"
    pdf_path = tmp_path / "scan.pdf"
    img.save(str(png_path))
    Image.open(png_path).convert("RGB").save(pdf_path, "PDF", resolution=200.0)

    out_dir = tmp_path / "out"
    res = conv_mod.convert(
        pdf_path,
        out_path=out_dir,
        output_format="all",
        ocr_engine="auto",
        title="آزمون اسکن قلم",
    )
    assert "ketab-ocr" in res.engine_used
    assert res.epub_path and res.epub_path.exists()
    assert res.docx_path and res.docx_path.exists()
    assert res.md_path and res.md_path.exists()
    assert res.html_path and res.html_path.exists()
    assert res.searchable_pdf_path and res.searchable_pdf_path.exists()

    md = res.md_path.read_text(encoding="utf-8")
    # Headings MUST stay distinct (not merged into one line!).
    assert "فصل اول: تاریخ و فرهنگ معاصر" in md
    assert "مقدمهٔ پژوهش" in md
    assert "فصل اول: تاریخ و فرهنگ معاصر مقدمهٔ پژوهش" not in md
    assert "پ، چ، ژ و گ" in md
    assert "۱۳۸۸" in md
    assert "بنی آدم اعضای یک پیکرند" in md
    assert "| دوره | سال | شهر |" in md
    assert "Cambridge University Press" in md
    # Footnote must appear AFTER the table!
    assert md.index("| قاجار |") < md.index("پانوشت آزمایشی")


def test_v031_typography_and_header_polish(tmp_path):
    from persian_ebook.render import css

    # 1. Punctuation spacing cleanup preserves ellipses while fixing Persian spaces.
    assert ketab_engine.clean_ocr_punctuation("دوستانش ، بود . گفت : عالی ؟") == "دوستانش، بود. گفت: عالی؟"
    assert ketab_engine.clean_ocr_punctuation("البته . . . شاید") == "البته . . . شاید"

    # 2. Dialogue dash preservation before tatweel stripping.
    from persian_ebook.normalize import NormalizeOptions
    opts_n = NormalizeOptions(zwnj_mi_prefix=False)
    assert ketab_engine._norm_text("ـ خیلی خوب ، این هم شهر !", opts_n, is_dialogue_start=True) == "– خیلی خوب، این هم شهر!"

    # 3. Titlepage CSS centers both title and author explicitly.
    rendered_css = css(RenderOptions(paragraph_style="indent"), paragraph_style="space")
    assert ".titlepage .book-author" in rendered_css
    assert "text-indent: 1.6em;" in rendered_css
    assert "margin-top: 0.62em;" not in rendered_css

    # 4. DOCX commits cleanly to ONE style (indent OR space, never both).
    st = _sample_structure()
    indent_docx = exporters.write_docx(st, tmp_path / "indent.docx", RenderOptions(paragraph_style="indent"))
    space_docx = exporters.write_docx(st, tmp_path / "space.docx", RenderOptions(paragraph_style="space"))
    with zipfile.ZipFile(indent_docx) as zi:
        si = zi.read("word/styles.xml").decode("utf-8")
        di = zi.read("word/document.xml").decode("utf-8")
    with zipfile.ZipFile(space_docx) as zs:
        ss = zs.read("word/styles.xml").decode("utf-8")
    assert '<w:ind w:firstLine="360"/>' in si and '<w:spacing w:after="0"' in si
    assert '<w:ind w:firstLine="0"/>' in di  # opening paragraph after heading sits flush
    assert '<w:ind w:firstLine="0"/>' in ss and '<w:spacing w:after="140"' in ss

    # 5. Unique top-margin chapter header is rescued; repeating running header is dropped.
    from ketab_ocr.book.page import Line as KLine, Page as KPage
    from ketab_ocr.book.roles import Role
    p1 = KPage("p1", 1200, 2000, [
        KLine((10, 60, 240, 160), "-فصل اول", "-فصل اول", Role.HEADER, False),
        KLine((500, 100, 700, 160), "ملکوت", "ملکوت", Role.HEADER, False),
    ], [0, 1], [], [])
    p2 = KPage("p2", 1200, 2000, [
        KLine((500, 100, 700, 160), "ملکوت", "ملکوت", Role.HEADER, False),
    ], [0], [], [])
    rescued = ketab_engine._rescue_chapter_headers([p1, p2])
    assert rescued == 1
    assert p1.lines[0].role == Role.HEADING and p1.lines[0].text == "فصل اول"
    assert p1.lines[1].role == Role.HEADER and p2.lines[0].role == Role.HEADER


def test_docx_roundtrip_epub_xml_and_no_notes_smoke(tmp_path):
    if not ketab_engine.models_status()["ready"]:
        pytest.skip("Ketab OCR models not downloaded")

    import docx as python_docx
    import subprocess, sys

    # 1. Verify python-docx opens our generated RTL DOCX cleanly.
    st = _sample_structure()
    dpath = exporters.write_docx(st, tmp_path / "rt.docx", RenderOptions(title="آزمون", paragraph_style="indent"))
    loaded = python_docx.Document(str(dpath))
    all_text = "\n".join(p.text for p in loaded.paragraphs)
    assert "فصل اول: تاریخ معاصر" in all_text
    assert "Cambridge University Press" in all_text

    # 2. Verify --no-notes drops unruled bottom footnote in qalam-smoke.pdf AND EPUB XML parses cleanly.
    smoke_pdf = tmp_path / "qalam-smoke.pdf"
    subprocess.run([sys.executable, str(Path(__file__).parent / "make_fixture_pdf.py"), str(smoke_pdf)], check=True)
    res_keep = conv_mod.convert(smoke_pdf, out_path=tmp_path / "keep.epub", output_format="epub", keep_notes=True)
    res_drop = conv_mod.convert(smoke_pdf, out_path=tmp_path / "drop.epub", output_format="epub", keep_notes=False)
    for ep in (res_keep.epub_path, res_drop.epub_path):
        assert ep and ep.exists()
        with zipfile.ZipFile(ep) as zf:
            for name in zf.namelist():
                if name.endswith((".xml", ".opf", ".ncx", ".xhtml")):
                    ET.fromstring(zf.read(name))
    with zipfile.ZipFile(res_keep.epub_path) as zk:
        keep_xml = "\n".join(zk.read(n).decode("utf-8") for n in zk.namelist() if n.endswith(".xhtml"))
    with zipfile.ZipFile(res_drop.epub_path) as zd:
        drop_xml = "\n".join(zd.read(n).decode("utf-8") for n in zd.namelist() if n.endswith(".xhtml"))
    assert "پانوشت کوچک" in keep_xml
    assert "پانوشت کوچک" not in drop_xml

    # 3. Verify standalone image OCR path (v10) works cleanly.
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QImage, QPainter
    app = QGuiApplication.instance() or QGuiApplication([])
    del app
    fd = Path(__file__).resolve().parents[1] / "persian_ebook" / "data" / "fonts"
    fam = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(fd / "Vazirmatn-Regular.ttf")))[0]
    img = QImage(1200, 300, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.setPen(QColor("#111111"))
    p.setFont(QFont(fam, 36))
    p.drawText(QRectF(60, 80, 1080, 140), int(Qt.AlignmentFlag.AlignCenter), "سلام قلم فارسی")
    p.end()
    png = tmp_path / "hello.png"
    img.save(str(png))
    res_img = conv_mod.convert(png, out_path=tmp_path / "hello_out", output_format="md,docx")
    assert res_img.md_path and "سلام قلم فارسی" in res_img.md_path.read_text(encoding="utf-8")
    assert res_img.docx_path and python_docx.Document(str(res_img.docx_path)).paragraphs
