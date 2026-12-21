"""Standalone helper/check for EPUB archives (also safe under bare pytest)."""

from __future__ import annotations

import re
import sys
import unicodedata
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET


def verify_epub(path: Path, no_notes: bool = False) -> None:
    assert path.exists(), path
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
        assert infos, "empty EPUB"
        assert infos[0].filename == "mimetype", infos[0].filename
        assert infos[0].compress_type == zipfile.ZIP_STORED, "mimetype must be uncompressed"

        opf = zf.read("OEBPS/content.opf").decode("utf-8")
        ncx = zf.read("OEBPS/toc.ncx").decode("utf-8")
        css = zf.read("OEBPS/style/book.css").decode("utf-8")
        assert 'page-progression-direction="rtl"' in opf
        assert '<meta name="cover"' not in opf
        book_id = opf.split('<dc:identifier id="bookid">', 1)[1].split("</dc:identifier>", 1)[0]
        assert f'name="dtb:uid" content="{book_id}"' in ncx
        assert "direction:" not in css

        xhtml = "\n".join(
            zf.read(name).decode("utf-8")
            for name in zf.namelist()
            if name.endswith(".xhtml")
        )
        visible_parts = []
        for name in zf.namelist():
            if name.startswith("OEBPS/text/ch") and name.endswith(".xhtml"):
                root = ET.fromstring(zf.read(name))
                visible_parts.append(" ".join(root.itertext()))
        visible = unicodedata.normalize(
            "NFC", re.sub(r"\s+", " ", " ".join(visible_parts)).strip()
        )

    assert "آزمون" in xhtml, "Persian fixture text did not survive conversion"
    sentence = re.compile(r"یک\s+متن\s+فارسی\s+برای\s+آزمون\s+واقعی\s+است[.]")
    assert sentence.search(visible), (
        "Persian word spacing/order from the PDF did not survive conversion: "
        + repr(visible[:500])
    )
    has_note = "پانوشت کوچک" in xhtml
    if no_notes:
        assert not has_note, "footnote text survived --no-notes"
    else:
        assert has_note, "kept footnote text is missing"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        raise SystemExit("usage: test_epub_output.py book.epub [--no-notes]")
    verify_epub(Path(args[0]), no_notes="--no-notes" in args[1:])
    print("all passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
