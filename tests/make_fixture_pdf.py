#!/usr/bin/env python3
"""Build a two-page Persian PDF with a proper logical text layer, for offline CI.

macOS shapes the *same bundled font* as a real native authoring application.
The QPdfWriter version was visually readable but yielded backwards/duplicated
glyphs to PDFKit. Keep that real OCR-required input in make_mirrored_fixture_pdf.
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import AppKit
import Foundation
import Quartz
from PySide6.QtGui import QFontDatabase, QGuiApplication

ROOT = Path(__file__).resolve().parents[1]


def write_fixture(output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    app = QGuiApplication.instance() or QGuiApplication([])
    font = ROOT / "persian_ebook" / "data" / "fonts" / "Vazirmatn-Regular.ttf"
    font_id = QFontDatabase.addApplicationFont(str(font))
    names = QFontDatabase.applicationFontFamilies(font_id)
    if not names:
        raise RuntimeError(f"Could not load bundled fixture font: {font}")
    url = Foundation.NSURL.fileURLWithPath_(str(output.resolve()))
    ctx = Quartz.CGPDFContextCreateWithURL(url, ((0, 0), (595, 842)), {
        Quartz.kCGPDFContextTitle: "آزمون قلم",
        Quartz.kCGPDFContextCreator: "Qalam CI fixture",
    })
    if ctx is None:
        raise RuntimeError("Could not create fixture PDF")
    graphics = AppKit.NSGraphicsContext.graphicsContextWithCGContext_flipped_(ctx, False)

    def line(text, y, size):
        face = AppKit.NSFont.fontWithName_size_(names[0], size)
        if face is None:
            raise RuntimeError("Bundled Vazirmatn unavailable to CoreText")
        attrs = {AppKit.NSFontAttributeName: face}
        run = Foundation.NSAttributedString.alloc().initWithString_attributes_(text, attrs)
        run.drawAtPoint_((60, y))

    try:
        for i in (1, 2):
            Quartz.CGPDFContextBeginPage(ctx, None)
            AppKit.NSGraphicsContext.saveGraphicsState()
            try:
                AppKit.NSGraphicsContext.setCurrentContext_(graphics)
                line(f"فصل {i} آزمون قلم", 765, 22)
                for y in range(695, 430, -30):
                    line("یک متن فارسی برای آزمون واقعی است.", y, 14)
                # Disambiguate a footnote from a recurring running footer.
                line(f"{i}. یک پانوشت کوچک برای آزمون است.", 140, 8)
            finally:
                AppKit.NSGraphicsContext.restoreGraphicsState()
                Quartz.CGPDFContextEndPage(ctx)
    finally:
        Quartz.CGPDFContextClose(ctx)
    if not output.is_file() or output.stat().st_size < 1000:
        raise RuntimeError("Fixture PDF was not written correctly")


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "tests" / "qalam-smoke.pdf"
    write_fixture(path)
    print(path)
