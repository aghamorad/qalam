"""PySide6 desktop UI for Qalam — Persian OCR & Converter.

Accepts PDFs and page images, runs clean PDFKit extraction or local Ketab OCR
(v10 + Docling Heron layout), and exports properly formatted RTL EPUB 3, Word
(.docx), Markdown (.md), standalone HTML, Searchable PDF, and optional MOBI.

Zero scattered preferences: settings, OCR models, cache, and rotating logs all
live under one self-contained folder (``~/Library/Application Support/Qalam``).
"""

from __future__ import annotations

import subprocess
import sys
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor, QDesktopServices, QFont, QFontDatabase, QIcon, QPainter, QPalette,
    QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QRadioButton, QSizePolicy, QSplashScreen, QStyle, QStyleOptionComboBox, QSpinBox, QVBoxLayout, QWidget,
)

from . import updates
from . import (
    APP_DISPLAY_NAME, APP_DISPLAY_NAME_FA, APP_NAME, __version__,
    ketab_engine, paths,
)
from .convert import SUPPORTED_INPUT_SUFFIXES, convert
from .fonts import BUNDLED_DIR, PERSIAN_PROBE, FontChoice, discover
from .updates import (
    ReleaseInfo, UpdateError, fetch_latest_release, is_newer,
)

DATA_DIR = Path(__file__).resolve().parent / "data"
ICON_PNG = DATA_DIR / "icon-1024.png"
SPLASH_MIN = 1.1

INPUT_FILTER = "PDF & Images (*.pdf *.png *.jpg *.jpeg *.webp *.tif *.tiff *.bmp)"

MORE_APPS_HTML = (
    "<br><b>More Apps by Morad:</b><br>"
    '<a href="https://github.com/aghamorad/Housekeeper">Housekeeper</a> · '
    '<a href="https://github.com/aghamorad/virastar">Virastar</a> · '
    '<a href="https://github.com/aghamorad/bookbind">Bookbind</a> · '
    '<a href="https://github.com/aghamorad/routesweep">RouteSweep</a> · '
    '<a href="https://github.com/aghamorad/MediaDock9">MediaDock 9</a>'
)

STRINGS = {
    "en": {
        "window": APP_DISPLAY_NAME,
        "tagline": "Qalam — Persian OCR & Converter",
        "subtitle": "Convert Persian PDFs and scans into clean, right-to-left EPUB, Word, Markdown, HTML, or Searchable PDF.",
        "drop": "Drop Persian PDFs or page images here",
        "drop_sub": "Supports PDF, PNG, JPG, WebP, TIFF — or click Add",
        "add": "Add Files…",
        "remove": "Remove",
        "clear": "Clear",
        "settings": "Output & OCR",
        "formats_l": "Formats",
        "fmt_epub": "EPUB",
        "fmt_docx": "Word (.docx)",
        "fmt_md": "Markdown (.md)",
        "fmt_html": "HTML",
        "fmt_pdf": "Searchable PDF",
        "fmt_mobi": "MOBI (calibre)",
        "fmt_none": "Select at least one output format.",
        "engine_l": "Reading mode",
        "eng_auto": "Auto (Recommended — OCR scans only)",
        "eng_ketab": "Force OCR (Ketab OCR v10 + Layout)",
        "eng_none": "Text layer only (never run OCR)",
        "para_l": "Paragraphs",
        "para_auto": "Auto (match book)",
        "para_indent": "First-line indent",
        "para_space": "Space between paragraphs",
        "title_l": "Title",
        "title_ph": "From file if blank",
        "author_l": "Author",
        "author_ph": "From file if blank",
        "pages_l": "Pages",
        "pages_all": "All pages",
        "font_l": "Font",
        "font_auto": "Automatic — best Persian font",
        "font_pick": "Using “{name}” ({ok}/{total} Persian glyphs).",
        "font_none": "No Persian font found; reader default will be used.",
        "notes": "Keep footnotes",
        "convert": "Convert",
        "convert_n": "Convert {n} files",
        "reveal": "Show Output",
        "storage": "Storage && Logs",
        "about": "About",
        "credit": "Made by Morad",
        "ready": "Ready",
        "working": "Converting {n} file(s)…",
        "result": "{name} — {pages} page(s), {heads} heading(s), {blocks} block(s) [{engine}]",
        "failed_item": "{name} — {message}",
        "all_ok": "Finished converting {n} file(s)",
        "all_part": "{ok} converted, {failed} failed",
        "close_q": "Conversion running",
        "close_body": "Finish the current file, skip any remaining files, then close Qalam?",
        "stop": "Stop batch",
        "stop_hint": "Finish the current file and skip the remaining files.",
        "stopping": "Finishing file…",
        "converting": "Converting…",
        "stopped": "{ok} converted, {failed} failed, {left} not started.",
        "batch_meta": "Title and author overrides apply to a single file only.",
        "queue_name": "Files to convert",
        "busy_dl": "Finish downloading before closing this window.",
        "retry_check": "Check for Updates",
        "unreachable": "Running v{mine}. Could not verify the latest release.",
        "upd_banner": "A newer Qalam (v{v}) is ready.",
        "upd_install": "View official release",
        "upd_later": "Later",
        "upd_page_error": "Could not open the official release page.",
        "upd_current": "You are running v{mine}, the latest release.",
        "upd_unknown": "Running v{mine}. Update check has not completed yet.",
        "about_body": (
            f"<b>{APP_DISPLAY_NAME} v{{v}}</b><br><br>"
            "Reads Persian PDFs and scanned images right-to-left using Apple PDFKit "
            "(for clean digital PDFs) and <b>Ketab OCR v10</b> with Docling layout "
            "detection (headings, footnotes, poetry couplets, tables, and English lines) "
            "running 100% locally on CPU.<br><br>"
            "All settings, OCR models, and logs live in one folder:<br>"
            "<code>~/Library/Application Support/Qalam</code><br><br>"
            "<b>Made by Morad.</b>"
            + MORE_APPS_HTML
        ),
        "dlg_title": "Storage, OCR Models & Logs",
        "dlg_problem": "Storage unavailable: {message}",
        "dlg_action_failed": "Could not complete the action: {message}",
        "dlg_empty_log": "No log entries yet.",
        "dlg_data": "Data folder: {path}\nTotal size: {total}  (models {models} · logs {logs} · cache {cache})",
        "dlg_dl": "Download OCR Models",
        "dlg_open": "Open Folder",
        "dlg_log": "Refresh Log",
        "dlg_clear_models": "Move Models to Trash",
        "dlg_uninstall": "Remove All App Data…",
        "dlg_close": "Close",
        "dlg_confirm_models": "Move downloaded Ketab OCR models (~223 MB) to Trash? They can be downloaded again anytime.",
        "dlg_confirm_data": "Move all Qalam settings, logs, caches, and OCR models to Trash?\n\nYour converted books will NOT be touched.",
        "dlg_removed": "Moved {n} item(s) to Trash.",
        "dlg_empty": "Nothing to remove — no leftover Qalam data found.",
        "dlg_legacy": "Legacy leftovers found: {n}",
        "dlg_no_legacy": "Legacy leftovers: none",
        "installed": "Installed",
        "missing": "Not downloaded",
    },
    "fa": {
        "window": APP_DISPLAY_NAME_FA,
        "tagline": "قلم — نویسه‌خوان و تبدیل‌گر فارسی",
        "subtitle": "پی‌دی‌اف و تصویر صفحه‌های فارسی را با چیدمان راست‌به‌چپ به EPUB، ورد، مارک‌داون، HTML یا پی‌دی‌اف قابل جست‌وجو تبدیل کنید.",
        "drop": "فایل‌های پی‌دی‌اف یا تصویر صفحه را اینجا رها کنید",
        "drop_sub": "پشتیبانی از PDF، PNG، JPG، WebP، TIFF — یا دکمهٔ افزودن را بزنید",
        "add": "افزودن فایل…",
        "remove": "برداشتن",
        "clear": "خالی کردن",
        "settings": "خروجی و نویسه‌خوانی",
        "formats_l": "قالب‌ها",
        "fmt_epub": "EPUB",
        "fmt_docx": "Word (.docx)",
        "fmt_md": "Markdown (.md)",
        "fmt_html": "HTML",
        "fmt_pdf": "PDF قابل جست‌وجو",
        "fmt_mobi": "MOBI (calibre)",
        "fmt_none": "دست‌کم یک قالب خروجی انتخاب کنید.",
        "engine_l": "روش خواندن",
        "eng_auto": "خودکار (پیشنهادی — OCR فقط برای اسکن‌ها)",
        "eng_ketab": "همیشه OCR (موتور Ketab OCR v10 + تشخیص چیدمان)",
        "eng_none": "فقط لایهٔ متن (بدون OCR)",
        "para_l": "پاراگراف‌ها",
        "para_auto": "خودکار (هماهنگ با کتاب)",
        "para_indent": "تورفتگی سطر اول",
        "para_space": "فاصله بین پاراگراف‌ها",
        "title_l": "عنوان",
        "title_ph": "اگر خالی بماند، از فایل",
        "author_l": "نویسنده",
        "author_ph": "اگر خالی بماند، از فایل",
        "pages_l": "صفحه‌ها",
        "pages_all": "همهٔ صفحه‌ها",
        "font_l": "قلم",
        "font_auto": "خودکار — بهترین قلم فارسی",
        "font_pick": "انتخاب «{name}» ({ok} از {total} نویسهٔ فارسی).",
        "font_none": "قلم فارسی پیدا نشد؛ قلم پیش‌فرض استفاده می‌شود.",
        "notes": "پانوشت‌ها حفظ شوند",
        "convert": "تبدیل",
        "convert_n": "تبدیل {n} فایل",
        "reveal": "نمایش خروجی",
        "storage": "فضا و گزارش‌ها",
        "about": "درباره",
        "credit": "ساختهٔ مراد",
        "ready": "آماده",
        "working": "در حال تبدیل {n} فایل…",
        "result": "{name} — {pages} صفحه، {heads} تیتر، {blocks} بلوک [{engine}]",
        "failed_item": "{name} — {message}",
        "all_ok": "{n} فایل با موفقیت تبدیل شد",
        "all_part": "{ok} تبدیل شد، {failed} ناموفق",
        "close_q": "تبدیل در جریان است",
        "close_body": "تبدیل فایل فعلی تمام شود و قلم بدون تبدیل بقیهٔ فایل‌ها بسته شود؟",
        "stop": "توقف صف",
        "stop_hint": "تبدیل فایل فعلی تمام می‌شود؛ بقیهٔ فایل‌ها تبدیل نمی‌شوند.",
        "stopping": "در حال تکمیل فایل…",
        "converting": "در حال تبدیل…",
        "stopped": "{ok} فایل تبدیل شد؛ {failed} خطا داشت و {left} فایل شروع نشد.",
        "batch_meta": "عنوان و نام نویسنده را فقط برای یک فایل می‌توان تعیین کرد.",
        "queue_name": "فایل‌های در صف تبدیل",
        "busy_dl": "پس از پایان دانلود می‌توانید این پنجره را ببندید.",
        "retry_check": "بررسی نسخهٔ تازه",
        "unreachable": "نسخهٔ شما: {mine}. بررسی تازه‌ترین نسخه ممکن نشد.",
        "upd_banner": "نسخهٔ تازهٔ قلم (v{v}) آماده است.",
        "upd_install": "مشاهدهٔ نسخهٔ رسمی",
        "upd_later": "بعداً",
        "upd_page_error": "صفحهٔ رسمی نسخه باز نشد.",
        "upd_current": "نسخهٔ شما (v{mine}) تازه‌ترین نسخه است.",
        "upd_unknown": "نسخهٔ v{mine} — وضعیت به‌روزرسانی هنوز بررسی نشده.",
        "about_body": (
            f"<b>{APP_DISPLAY_NAME_FA} — نسخهٔ {{v}}</b><br><br>"
            "فایل‌های پی‌دی‌اف و تصویر اسکن‌شدهٔ فارسی را با چیدمان واقعی راست‌به‌چپ می‌خواند: "
            "پی‌دی‌اف‌های متنی با PDFKit و صفحه‌های اسکن‌شده با <b>Ketab OCR v10</b> "
            "و تشخیص خودکار تیتر، پانوشت، شعر، جدول و عبارات انگلیسی (کاملاً محلی روی پردازنده).<br><br>"
            "همهٔ تنظیمات، مدل‌های OCR و گزارش‌ها در یک پوشه نگهداری می‌شوند:<br>"
            "<code>~/Library/Application Support/Qalam</code><br><br>"
            "<b>ساختهٔ مراد.</b>"
            + MORE_APPS_HTML
        ),
        "dlg_title": "فضا، مدل‌های OCR و گزارش‌ها",
        "dlg_problem": "دسترسی به فضای ذخیره‌سازی ممکن نیست: {message}",
        "dlg_action_failed": "این کار انجام نشد: {message}",
        "dlg_empty_log": "هنوز گزارشی ثبت نشده است.",
        "dlg_data": "پوشهٔ داده‌ها: {path}\nحجم کل: {total}  (مدل‌ها {models} · گزارش {logs} · کش {cache})",
        "dlg_dl": "دانلود مدل‌های OCR",
        "dlg_open": "باز کردن پوشه",
        "dlg_log": "تازه‌سازی گزارش",
        "dlg_clear_models": "انتقال مدل‌ها به سطل زباله",
        "dlg_uninstall": "پاک کردن همهٔ داده‌های قلم…",
        "dlg_close": "بستن",
        "dlg_confirm_models": "مدل‌های دانلودشدهٔ Ketab OCR (حدود ۲۲۳ مگابایت) به سطل زباله منتقل شوند؟ هروقت بخواهید دوباره دانلود می‌شوند.",
        "dlg_confirm_data": "همهٔ تنظیمات، گزارش‌ها، کش و مدل‌های قلم به سطل زباله منتقل شوند؟\n\nکتاب‌های تبدیل‌شدهٔ شما دست‌نخورده می‌مانند.",
        "dlg_removed": "{n} مورد به سطل زباله منتقل شد.",
        "dlg_empty": "موردی برای پاک کردن نبود — هیچ فایل اضافه‌ای پیدا نشد.",
        "dlg_legacy": "فایل‌های باقی‌ماندهٔ قدیمی: {n}",
        "dlg_no_legacy": "فایل باقی‌ماندهٔ قدیمی: هیچ",
        "installed": "نصب شده",
        "missing": "دانلود نشده",
    },
}

# Warm Ink & Parchment + Deep Neyshabur Teal (distinct from generic AI purple/blue).
THEMES = {
    "light": {
        "bg": "#f2f0eb", "card": "#fbfaf7", "border": "#d9d4ca",
        "text": "#182122", "muted": "#5d6a6c", "field": "#ffffff",
        "hover": "#e8e4db", "accent": "#0e5a5c", "accent_hover": "#094648",
        "accent_text": "#ffffff", "ok": "#166e49", "bad": "#a63029",
        "warn": "#8f5900", "track": "#dfdbd2", "banner": "#e4f0ef",
    },
    "dark": {
        "bg": "#111718", "card": "#192224", "border": "#2a373a",
        "text": "#edf2f1", "muted": "#8fa0a3", "field": "#141c1e",
        "hover": "#222e31", "accent": "#2bb8b0", "accent_hover": "#43cbc3",
        "accent_text": "#0b1414", "ok": "#4fc793", "bad": "#ef7c73",
        "warn": "#e6b050", "track": "#253134", "banner": "#162e30",
    },
}

QSS = """
QWidget {{ color: {text}; }}
QMainWindow, #root, QDialog {{ background: {bg}; }}
QLabel#tagline {{ font-size: 20px; font-weight: 700; letter-spacing: -0.2px; }}
QLabel#subtitle, QLabel#muted, QLabel#hint {{ color: {muted}; }}
QLabel#hint {{ font-size: 12px; }}
QLabel#status {{ color: {muted}; font-size: 13px; }}
QLabel#credit {{ color: {muted}; font-size: 9.5px; }}
QLabel#version {{ color: {muted}; font-size: 12px; padding: 2px 4px; }}
QLabel#version[out="true"] {{ color: {warn}; font-weight: 600; }}
QFrame#card {{
    background: {card}; border: 1px solid {border}; border-radius: 16px;
}}
QFrame#dropzone {{
    background: {card}; border: 1.5px dashed {border}; border-radius: 16px;
}}
QFrame#banner {{
    background: {banner}; border: 1px solid {accent}; border-radius: 12px;
}}
QListWidget {{
    background: transparent; border: none; outline: none; font-size: 13px;
}}
QListWidget::item {{ padding: 8px 10px; border-radius: 8px; }}
QListWidget::item:hover {{ background: {hover}; }}
QListWidget::item:selected {{ background: {accent}; color: {accent_text}; }}
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit {{
    background: {field}; border: 1px solid {border}; border-radius: 10px;
    padding: 6px 10px; min-height: 22px; font-size: 13px;
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {accent}; }}
QComboBox::drop-down {{ border: none; width: 26px; background: transparent; }}
QComboBox::down-arrow {{ width: 0px; height: 0px; }}
QComboBox QAbstractItemView {{
    background: {card}; border: 1px solid {border};
    selection-background-color: {accent}; selection-color: {accent_text};
}}
QPushButton {{
    background: {card}; border: 1px solid {border}; border-radius: 10px;
    padding: 7px 14px; font-size: 13px; min-height: 22px;
}}
QPushButton:hover {{ background: {hover}; }}
QPushButton:focus, QListWidget:focus {{ border: 2px solid {accent}; }}
QPushButton:disabled {{ color: {muted}; border-color: {border}; }}
QPushButton#primary {{
    background: {accent}; border-color: {accent}; color: {accent_text};
    font-weight: 600; padding: 10px 26px; min-height: 24px;
}}
QPushButton#primary:hover {{ background: {accent_hover}; }}
QPushButton#primary:disabled {{
    background: {track}; border-color: {track}; color: {muted};
}}
QPushButton#danger {{ color: {bad}; border-color: {bad}; }}
QRadioButton, QCheckBox {{ font-size: 13px; padding: 2px 4px; }}
QProgressBar {{
    background: {track}; border: none; border-radius: 4px; height: 7px;
}}
QProgressBar::chunk {{ background: {accent}; border-radius: 4px; }}
"""


class ChoiceBox(QComboBox):
    """Keep the arrow visible under QSS, on the trailing edge in both scripts."""
    def paintEvent(self, event):
        super().paintEvent(event)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        area = self.style().subControlRect(QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxArrow, self)
        center = QPointF(area.center())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(self.palette().color(QPalette.Text), 1.4, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(center + QPointF(-3, -1), center + QPointF(0, 2))
        painter.drawLine(center + QPointF(0, 2), center + QPointF(3, -1))


class DropList(QListWidget):
    """File list accepting PDFs and scanned page images."""

    changed = Signal()
    remove_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setFrameShape(QFrame.NoFrame)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace) and not event.modifiers():
            self.remove_requested.emit()
            event.accept()
        else:
            super().keyPressEvent(event)

    def dropEvent(self, event):
        if not self.acceptDrops():
            event.ignore()
            return
        added = self.add_paths(
            Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()
        )
        if added:
            event.acceptProposedAction()
        else:
            event.ignore()

    def add_paths(self, items) -> int:
        if not self.acceptDrops():
            return 0
        have = set(self.paths())
        added = 0
        for p in items:
            p = Path(p)
            if p.suffix.lower() not in SUPPORTED_INPUT_SUFFIXES or p in have or not p.is_file():
                continue
            self.addItem(str(p))
            have.add(p)
            added += 1
        if added:
            self.changed.emit()
        return added

    def paths(self) -> list[Path]:
        return [Path(self.item(i).text()) for i in range(self.count())]


class DropZone(QFrame):
    def __init__(self, list_widget: DropList, parent=None):
        super().__init__(parent)
        self.setObjectName("dropzone")
        self.list = list_widget
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        self.list.dragEnterEvent(event)

    def dragMoveEvent(self, event):
        self.list.dragMoveEvent(event)

    def dropEvent(self, event):
        self.list.dropEvent(event)


class ReleaseCheck(QThread):
    answer = Signal(object)  # ReleaseInfo | None
    timeout = 5

    def run(self):
        # None means unknown/offline, never "this is the latest".
        self.answer.emit(fetch_latest_release(self.timeout))


class ModelDownloader(QThread):
    progress = Signal(float, str)
    done = Signal(str)
    failed = Signal(str)

    def run(self):
        try:
            dest = ketab_engine.ensure_models(progress=self.progress.emit)
            self.done.emit(str(dest))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class Converter(QThread):
    progress = Signal(float, str)
    item_done = Signal(object)
    item_failed = Signal(str, str)
    all_done = Signal(int, int)

    def __init__(self, jobs, settings, parent=None):
        super().__init__(parent)
        self.jobs = jobs
        self.settings = settings

    def run(self):
        ok = failed = 0
        for path in self.jobs:
            # Never interrupt writing the current artifact. A stop request only
            # skips files that have not yet started.
            if self.isInterruptionRequested():
                break
            try:
                result = convert(
                    path,
                    title=self.settings["title"],
                    author=self.settings["author"],
                    font_name=self.settings["font"],
                    max_pages=self.settings["max_pages"],
                    keep_notes=self.settings["keep_notes"],
                    output_format=self.settings["formats"],
                    ocr_engine=self.settings["ocr_engine"],
                    paragraph_style=self.settings["paragraph_style"],
                    progress=lambda f, m, p=path: self.progress.emit(f, f"{p.name} — {m}"),
                )
            except Exception as exc:  # noqa: BLE001
                failed += 1
                self.item_failed.emit(path.name, str(exc))
                traceback.print_exc()
                continue
            ok += 1
            self.item_done.emit(result)
        self.all_done.emit(ok, failed)


class StorageDialog(QDialog):
    """Observable storage, OCR model cache, log viewer, and Trash-safe cleanup."""

    def __init__(self, parent: "MainWindow"):
        super().__init__(parent)
        self.owner = parent
        self.downloader: ModelDownloader | None = None
        self.setWindowTitle(parent.t("dlg_title"))
        self.resize(620, 520)

        col = QVBoxLayout(self)
        col.setContentsMargins(18, 16, 18, 16)
        col.setSpacing(10)

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.PlainText)
        col.addWidget(self.summary)

        self.legacy = QLabel()
        self.legacy.setObjectName("hint")
        self.legacy.setTextFormat(Qt.PlainText)
        col.addWidget(self.legacy)

        self.models_box = QPlainTextEdit()
        self.models_box.setReadOnly(True)
        self.models_box.setMaximumHeight(145)
        col.addWidget(self.models_box)

        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setVisible(False)
        col.addWidget(self.bar)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText(parent.t("dlg_empty_log"))
        col.addWidget(self.log_view, 1)

        row1 = QHBoxLayout()
        self.dl_btn = QPushButton(parent.t("dlg_dl"))
        self.dl_btn.setObjectName("primary")
        self.dl_btn.clicked.connect(self.download_models)
        self.open_btn = QPushButton(parent.t("dlg_open"))
        self.open_btn.clicked.connect(self.open_folder)
        self.refresh_btn = QPushButton(parent.t("dlg_log"))
        self.refresh_btn.clicked.connect(self.refresh)
        row1.addWidget(self.dl_btn)
        row1.addWidget(self.open_btn)
        row1.addWidget(self.refresh_btn)
        row1.addStretch(1)
        col.addLayout(row1)

        row2 = QHBoxLayout()
        self.clear_models_btn = QPushButton(parent.t("dlg_clear_models"))
        self.clear_models_btn.clicked.connect(self.clear_models)
        self.uninstall_btn = QPushButton(parent.t("dlg_uninstall"))
        self.uninstall_btn.setObjectName("danger")
        self.uninstall_btn.clicked.connect(self.uninstall_data)
        self.close_btn = QPushButton(parent.t("dlg_close"))
        self.close_btn.clicked.connect(self.accept)
        row2.addWidget(self.clear_models_btn)
        row2.addWidget(self.uninstall_btn)
        row2.addStretch(1)
        row2.addWidget(self.close_btn)
        col.addLayout(row2)

        self.refresh()

    def refresh(self):
        try:
            rep = paths.storage_report()
            st = ketab_engine.models_status()
            log = paths.tail_log(60)
        except (OSError, ValueError) as error:
            self.summary.setText(self.owner.t("dlg_problem", message=str(error)))
            self.legacy.clear()
            self.models_box.clear()
            self.log_view.clear()
            for button in (self.open_btn, self.dl_btn, self.clear_models_btn, self.uninstall_btn):
                button.setEnabled(False)
            self.close_btn.setEnabled(self.downloader is None)
            return
        self.open_btn.setEnabled(True)
        self.summary.setText(self.owner.t(
            "dlg_data",
            path=rep["data_dir"],
            total=rep["total_human"],
            models=rep["models_human"],
            logs=rep["logs_human"],
            cache=rep["cache_human"],
        ))
        n_leg = len(rep["legacy_leftovers"])
        self.legacy.setText(
            self.owner.t("dlg_legacy", n=n_leg) if n_leg else self.owner.t("dlg_no_legacy")
        )
        lines = []
        for item in st["files"]:
            state = self.owner.t("installed") if item["installed"] else self.owner.t("missing")
            lines.append(f"[{state}]  {item['human']:>8s}  {item['label']} ({item['file']})")
        self.models_box.setPlainText("\n".join(lines))
        self.dl_btn.setEnabled(not st["ready"] and self.downloader is None)
        self.clear_models_btn.setEnabled(bool(st["installed_count"] or rep["models_bytes"])
                                         and self.downloader is None)
        self.uninstall_btn.setEnabled(self.downloader is None)
        self.close_btn.setEnabled(self.downloader is None)
        self.log_view.setPlainText(log)

    def download_models(self):
        if self.downloader is not None:
            return
        self.bar.setVisible(True)
        self.bar.setValue(0)
        self.downloader = ModelDownloader(self)
        for button in (self.dl_btn, self.clear_models_btn, self.uninstall_btn, self.close_btn):
            button.setEnabled(False)
        self.downloader.progress.connect(self._dl_progress)
        self.downloader.done.connect(self._dl_done)
        self.downloader.failed.connect(self._dl_failed)
        self.downloader.finished.connect(self._dl_finished)
        self.downloader.start()

    def _dl_progress(self, fraction: float, message: str):
        self.bar.setValue(int(fraction * 1000))
        self.legacy.setText(message)

    def _dl_done(self, _dest: str):
        self.bar.setValue(1000)

    def _dl_failed(self, msg: str):
        QMessageBox.warning(self, self.owner.t("dlg_title"), msg)

    def _dl_finished(self):
        worker, self.downloader = self.downloader, None
        if worker is not None:
            worker.deleteLater()
        self.bar.hide()
        self.refresh()

    def done(self, result):
        # Escape calls reject()/done(), not the native close event.
        if self.downloader is not None:
            self.legacy.setText(self.owner.t("busy_dl"))
            return
        super().done(result)

    def closeEvent(self, event):
        if self.downloader is not None:
            self.legacy.setText(self.owner.t("busy_dl"))
            event.ignore()
            return
        super().closeEvent(event)

    def open_folder(self):
        try:
            d = paths.app_data_dir()
            paths.assert_owned_path(d)
            d.mkdir(parents=True, exist_ok=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(d))):
                raise OSError(self.owner.t("dlg_open"))
        except (OSError, ValueError) as error:
            self._action_failed(error)

    def _action_failed(self, error):
        self.refresh()
        self.legacy.setText(self.owner.t("dlg_action_failed", message=str(error)))

    def clear_models(self):
        if self.downloader is not None:
            return
        ans = QMessageBox.question(self, self.owner.t("dlg_clear_models"), self.owner.t("dlg_confirm_models"),
                                   QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            return
        try:
            paths.clear_model_cache()
        except (OSError, ValueError) as error:
            self._action_failed(error)
            return
        self.refresh()

    def uninstall_data(self):
        if self.downloader is not None:
            return
        ans = QMessageBox.question(self, self.owner.t("dlg_uninstall"), self.owner.t("dlg_confirm_data"),
                                   QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            return
        try:
            moved = paths.clear_app_data(include_legacy=True, include_app=False, dry_run=False)
        except (OSError, ValueError) as error:
            self._action_failed(error)
            return
        msg = self.owner.t("dlg_removed", n=len(moved)) if moved else self.owner.t("dlg_empty")
        QMessageBox.information(self, self.owner.t("dlg_uninstall"), msg)
        self.refresh()


class MainWindow(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.settings = settings or paths.JsonSettings()
        self.lang = self.settings.value("language", "en")
        if not isinstance(self.lang, str) or self.lang not in STRINGS:
            self.lang = "en"
        self.thread: Converter | None = None
        self.check: ReleaseCheck | None = None
        self._close_when_idle = False
        self._stop_requested = False
        self.storage_dialog = None
        self._attempted_check = False
        self._first_error = ""
        self.pending_release: ReleaseInfo | None = None
        self.outdated = ""
        self.checked = False
        self.choices: list[FontChoice] = []
        self.last_output: Path | None = None
        self._done_count = 0
        self.total = 0

        self._build()
        self.apply_theme()
        self.retranslate()
        self.load_fonts()
        self.resize(800, 740)
        self.setMinimumWidth(640)

    def t(self, key: str, **kw) -> str:
        text = STRINGS[self.lang][key]
        return text.format(**kw) if kw else text

    # --- construction ----------------------------------------------------

    def _build(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(24, 20, 24, 18)
        outer.setSpacing(12)

        outer.addLayout(self._header())
        outer.addWidget(self._update_banner())
        outer.addWidget(self._drop_card(), 1)
        outer.addWidget(self._settings_card())
        outer.addWidget(self._footer())

    def _header(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(3)
        self.tagline = QLabel()
        self.tagline.setObjectName("tagline")
        self.subtitle = QLabel()
        self.subtitle.setObjectName("subtitle")
        self.subtitle.setWordWrap(True)
        col.addWidget(self.tagline)
        col.addWidget(self.subtitle)
        row.addLayout(col, 1)

        self.lang_fa = QRadioButton("فارسی")
        self.lang_en = QRadioButton("English")
        (self.lang_fa if self.lang == "fa" else self.lang_en).setChecked(True)
        self.lang_fa.toggled.connect(lambda on: on and self.set_language("fa"))
        self.lang_en.toggled.connect(lambda on: on and self.set_language("en"))
        row.addWidget(self.lang_fa)
        row.addWidget(self.lang_en)
        return row

    def _update_banner(self) -> QFrame:
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        self.banner.setVisible(False)
        row = QHBoxLayout(self.banner)
        row.setContentsMargins(14, 8, 14, 8)
        row.setSpacing(10)
        self.banner_lbl = QLabel()
        self.banner_lbl.setWordWrap(True)
        self.banner_install = QPushButton()
        self.banner_install.setObjectName("primary")
        self.banner_install.clicked.connect(self.start_update)
        self.banner_later = QPushButton()
        self.banner_later.clicked.connect(lambda: self.banner.setVisible(False))
        row.addWidget(self.banner_lbl, 1)
        row.addWidget(self.banner_install)
        row.addWidget(self.banner_later)
        return self.banner

    def _drop_card(self) -> QFrame:
        self.list = DropList()
        self.list.changed.connect(self._refresh)
        self.list.itemSelectionChanged.connect(self._refresh)
        self.list.remove_requested.connect(self.remove_selected)
        card = DropZone(self.list)
        self.drop_zone = card
        col = QVBoxLayout(card)
        col.setContentsMargins(14, 14, 14, 14)
        col.setSpacing(8)
        self.drop_hint = QLabel()
        self.drop_hint.setObjectName("hint")
        self.drop_hint.setAlignment(Qt.AlignCenter)
        col.addWidget(self.drop_hint, 1)
        col.addWidget(self.list, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.add_btn = QPushButton()
        self.add_btn.clicked.connect(self.browse)
        self.remove_btn = QPushButton()
        self.remove_btn.clicked.connect(self.remove_selected)
        self.clear_btn = QPushButton()
        self.clear_btn.clicked.connect(self.clear_list)
        for b in (self.add_btn, self.remove_btn, self.clear_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)
        col.addLayout(buttons)
        return card

    def _settings_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        self.options_card = card
        col = QVBoxLayout(card)
        col.setContentsMargins(16, 14, 16, 14)
        col.setSpacing(10)

        self.settings_title = QLabel()
        self.settings_title.setObjectName("muted")
        f = self.settings_title.font()
        f.setBold(True)
        self.settings_title.setFont(f)
        col.addWidget(self.settings_title)

        # Output formats (2x3 grid so labels never clip in EN or FA)
        saved_fmts = self.settings.value("output_formats", ["epub", "docx", "md"])
        if isinstance(saved_fmts, str):
            saved_fmts = [saved_fmts]
        if not isinstance(saved_fmts, list) or not all(isinstance(key, str) for key in saved_fmts):
            saved_fmts = ["epub", "docx", "md"]
        saved_set = set(saved_fmts)
        self.fmt_checks: dict[str, QCheckBox] = {}
        fmt_grid = QGridLayout()
        fmt_grid.setHorizontalSpacing(18)
        fmt_grid.setVerticalSpacing(6)
        for idx, key in enumerate(("epub", "docx", "md", "html", "pdf", "mobi")):
            cb = QCheckBox()
            cb.setChecked(key in saved_set)
            cb.toggled.connect(self._save_formats)
            self.fmt_checks[key] = cb
            fmt_grid.addWidget(cb, idx // 3, idx % 3)
        fmt_grid.setColumnStretch(3, 1)
        self.formats_lbl = QLabel()
        fmt_wrap = QHBoxLayout()
        fmt_wrap.setSpacing(10)
        self.formats_lbl.setMinimumWidth(92)
        self.formats_lbl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        fmt_wrap.addWidget(self.formats_lbl, 0, Qt.AlignTop)
        fmt_wrap.addLayout(fmt_grid, 1)
        col.addLayout(fmt_wrap)

        # OCR engine selector + Paragraph style selector side-by-side
        self.mode_grid = QGridLayout()
        self.mode_grid.setHorizontalSpacing(12)
        self.mode_grid.setVerticalSpacing(8)
        self.engine_combo = ChoiceBox()
        self.engine_combo.addItem("", "auto")
        self.engine_combo.addItem("", "ketab")
        self.engine_combo.addItem("", "none")
        saved_eng = self.settings.value("ocr_engine", "auto")
        self.engine_combo.setCurrentIndex(max(0, self.engine_combo.findData(saved_eng)))
        self.engine_combo.currentIndexChanged.connect(
            lambda: self.settings.setValue("ocr_engine", self.engine_combo.currentData())
        )
        self.engine_lbl = QLabel()
        self.engine_lbl.setMinimumWidth(92)
        self.engine_lbl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        self.para_combo = ChoiceBox()
        self.para_combo.addItem("", "auto")
        self.para_combo.addItem("", "indent")
        self.para_combo.addItem("", "space")
        saved_para = self.settings.value("paragraph_style", "auto")
        self.para_combo.setCurrentIndex(max(0, self.para_combo.findData(saved_para)))
        self.para_combo.currentIndexChanged.connect(
            lambda: self.settings.setValue("paragraph_style", self.para_combo.currentData())
        )
        self.para_lbl = QLabel()
        self._compact = None
        col.addLayout(self.mode_grid)

        # Title + Author side-by-side
        meta_row = QHBoxLayout()
        meta_row.setSpacing(12)
        self.title_lbl = QLabel()
        self.title_edit = QLineEdit()
        self.author_lbl = QLabel()
        self.author_edit = QLineEdit()
        meta_row.addWidget(self.title_lbl)
        meta_row.addWidget(self.title_edit, 1)
        meta_row.addWidget(self.author_lbl)
        meta_row.addWidget(self.author_edit, 1)
        col.addLayout(meta_row)

        # Font + Pages + Notes
        self.opt_grid = QGridLayout()
        self.opt_grid.setHorizontalSpacing(12)
        self.opt_grid.setVerticalSpacing(8)
        self.font_lbl = QLabel()
        self.font_combo = ChoiceBox()
        self.font_combo.setMinimumWidth(200)
        self.font_combo.currentIndexChanged.connect(self._font_changed)
        self.pages_lbl = QLabel()
        self.pages = QSpinBox()
        self.pages.setRange(0, 5000)
        self.pages.setButtonSymbols(QSpinBox.NoButtons)
        self.pages.setMinimumWidth(110)
        self.notes = QCheckBox()
        self.notes.setChecked(True)
        col.addLayout(self.opt_grid)
        self._fit_modes(self.width())

        for label, field in ((self.title_lbl, self.title_edit), (self.author_lbl, self.author_edit),
                             (self.engine_lbl, self.engine_combo), (self.para_lbl, self.para_combo),
                             (self.font_lbl, self.font_combo), (self.pages_lbl, self.pages)):
            label.setBuddy(field)
        self.font_note = QLabel()
        self.font_note.setWordWrap(True)
        self.font_note.setObjectName("hint")
        col.addWidget(self.font_note)
        return card

    def _fit_modes(self, width):
        # At minimum width, give long translated reading modes a whole row.
        compact = width < 840
        if compact == self._compact:
            return
        self._compact = compact
        fields = (self.engine_lbl, self.engine_combo, self.para_lbl, self.para_combo)
        for i, widget in enumerate(fields):
            self.mode_grid.removeWidget(widget)
            row, col = divmod(i, 2) if compact else (0, i)
            self.mode_grid.addWidget(widget, row, col)
        self.mode_grid.setColumnStretch(1, 2)
        self.mode_grid.setColumnStretch(3, 0 if compact else 1)
        options = (self.font_lbl, self.font_combo, self.pages_lbl, self.pages, self.notes)
        for i, widget in enumerate(options):
            self.opt_grid.removeWidget(widget)
            if compact:
                row, col, span = ((0, 0, 1), (0, 1, 3), (1, 0, 1), (1, 1, 1), (1, 2, 2))[i]
                self.opt_grid.addWidget(widget, row, col, 1, span)
            else:
                self.opt_grid.addWidget(widget, 0, i)
        self.opt_grid.setColumnStretch(1, 1)
        self.opt_grid.setColumnStretch(2, 1 if compact else 0)


    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_compact"):
            self._fit_modes(event.size().width())

    @staticmethod
    def _field(label: QLabel, widget: QWidget) -> QHBoxLayout:
        label.setMinimumWidth(92)
        label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(label)
        row.addWidget(widget, 1)
        return row

    @staticmethod
    def _field_layout(label: QLabel, inner_layout: QHBoxLayout) -> QHBoxLayout:
        label.setMinimumWidth(92)
        label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(label)
        row.addLayout(inner_layout, 1)
        return row

    def _footer(self) -> QWidget:
        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)

        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setVisible(False)
        col.addWidget(self.bar)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.go = QPushButton()
        self.go.setObjectName("primary")
        self.go.setDefault(True)
        self.go.clicked.connect(self._start_or_stop)
        self.reveal_btn = QPushButton()
        self.reveal_btn.setEnabled(False)
        self.reveal_btn.clicked.connect(self.reveal_output)
        self.storage_btn = QPushButton()
        self.storage_btn.clicked.connect(self.show_storage)
        self.about_btn = QPushButton()
        self.about_btn.clicked.connect(self.show_about)
        row.addWidget(self.go)
        row.addWidget(self.reveal_btn)
        row.addStretch(1)
        row.addWidget(self.storage_btn)
        row.addWidget(self.about_btn)
        self.version = QLabel()
        self.version.setObjectName("version")
        row.addWidget(self.version)
        col.addLayout(row)

        bottom = QHBoxLayout()
        self.status = QLabel()
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        self.credit = QLabel()
        self.credit.setObjectName("credit")
        self.credit_mark = QLabel()
        self.credit_mark.setFixedSize(10, 9)
        self.credit_mark.setToolTip("Benign Monster")
        sig_row = QHBoxLayout()
        sig_row.setContentsMargins(0, 0, 0, 0)
        sig_row.setSpacing(4)
        sig_row.addWidget(self.credit_mark)
        sig_row.addWidget(self.credit)
        sig_wrap = QWidget()
        sig_wrap.setLayout(sig_row)
        sig_wrap.setGraphicsEffect(None)
        bottom.addWidget(self.status, 1)
        bottom.addWidget(sig_wrap)
        self._apply_credit_opacity(0.32)
        col.addLayout(bottom)
        return box

    def _apply_credit_opacity(self, alpha: float) -> None:
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        for w in (self.credit_mark, self.credit):
            eff = QGraphicsOpacityEffect(w)
            eff.setOpacity(alpha)
            w.setGraphicsEffect(eff)

    def _paint_credit_mark(self, hex_color: str) -> None:
        mark_path = DATA_DIR / "benign-monster-octopus.png"
        if not mark_path.is_file():
            return
        src = QPixmap(str(mark_path))
        if src.isNull():
            return
        target = src.scaled(20, 18, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        tinted = QPixmap(target.size())
        tinted.fill(Qt.transparent)
        painter = QPainter(tinted)
        painter.drawPixmap(0, 0, target)
        painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
        painter.fillRect(tinted.rect(), QColor(hex_color))
        painter.end()
        tinted.setDevicePixelRatio(2.0)
        self.credit_mark.setPixmap(tinted)

    # --- settings / theme / i18n -----------------------------------------

    def selected_formats(self) -> list[str]:
        return [k for k, cb in self.fmt_checks.items() if cb.isChecked()]

    def _save_formats(self):
        self.settings.setValue("output_formats", self.selected_formats())
        self._refresh()

    def set_language(self, lang: str):
        if lang == self.lang or lang not in STRINGS:
            return
        self.lang = lang
        self.settings.setValue("language", lang)
        self.retranslate()

    def retranslate(self):
        rtl = self.lang == "fa"
        QApplication.instance().setLayoutDirection(
            Qt.RightToLeft if rtl else Qt.LeftToRight
        )
        (self.lang_fa if rtl else self.lang_en).setChecked(True)
        self.setWindowTitle(self.t("window"))
        self.tagline.setText(self.t("tagline"))
        self.subtitle.setText(self.t("subtitle"))
        self.add_btn.setText(self.t("add"))
        self.remove_btn.setText(self.t("remove"))
        self.clear_btn.setText(self.t("clear"))
        self.list.setAccessibleName(self.t("queue_name"))
        self.settings_title.setText(self.t("settings"))
        self.formats_lbl.setText(self.t("formats_l"))
        for key, cb in self.fmt_checks.items():
            cb.setText(self.t(f"fmt_{key}"))
        self.engine_lbl.setText(self.t("engine_l"))
        self.engine_combo.setItemText(0, self.t("eng_auto"))
        self.engine_combo.setItemText(1, self.t("eng_ketab"))
        self.engine_combo.setItemText(2, self.t("eng_none"))
        self.para_lbl.setText(self.t("para_l"))
        self.para_combo.setItemText(0, self.t("para_auto"))
        self.para_combo.setItemText(1, self.t("para_indent"))
        self.para_combo.setItemText(2, self.t("para_space"))
        self.title_lbl.setText(self.t("title_l"))
        self.title_edit.setPlaceholderText(self.t("title_ph"))
        self.author_lbl.setText(self.t("author_l"))
        self.author_edit.setPlaceholderText(self.t("author_ph"))
        self.pages_lbl.setText(self.t("pages_l"))
        self.pages.setSpecialValueText(self.t("pages_all"))
        self.notes.setText(self.t("notes"))
        self.font_lbl.setText(self.t("font_l"))
        if self.font_combo.count():
            self.font_combo.setItemText(0, self.t("font_auto"))
        self.reveal_btn.setText(self.t("reveal"))
        self.storage_btn.setText(self.t("storage"))
        self.about_btn.setText(self.t("about"))
        self.credit.setText(self.t("credit"))
        self.banner_install.setText(self.t("upd_install"))
        self.banner_later.setText(self.t("upd_later"))
        if self.pending_release:
            self.banner_lbl.setText(self.t("upd_banner", v=self.pending_release.version))
        self._paint_version()
        if not self.status.text() or self._is_default_status():
            self.status.setText(self.t("ready"))
        if self.font_combo.count():
            self._font_changed()
        self._refresh()

    def _is_default_status(self) -> bool:
        return any(self.status.text() == STRINGS[l]["ready"] for l in STRINGS)

    def _dark(self) -> bool:
        return QApplication.instance().palette().color(QPalette.Window).lightness() < 128

    def apply_theme(self):
        palette = THEMES["dark" if self._dark() else "light"]
        self.setStyleSheet(QSS.format(**palette))
        self._paint_credit_mark(palette["muted"])

    # --- self-updater (fail-closed in-app) -------------------------------

    def check_for_updates(self):
        if self.check is not None:
            return
        self.check = ReleaseCheck(self)
        self.check.answer.connect(self._on_release_answer)
        self.check.finished.connect(self._check_finished)
        self.check.start()

    def _check_finished(self):
        check, self.check = self.check, None
        if check is not None:
            check.deleteLater()
        self._maybe_close()

    def _on_release_answer(self, info: ReleaseInfo | None):
        self._attempted_check = True
        self.checked = info is not None
        self.pending_release = info if info and is_newer(info.version, __version__) else None
        self.outdated = self.pending_release.version if self.pending_release else ""
        self._paint_version()
        if self.pending_release:
            self.banner_lbl.setText(self.t("upd_banner", v=self.outdated))
        self.banner.setVisible(self.pending_release is not None)

    def _paint_version(self):
        self.version.setText(f"v{self.outdated} new" if self.outdated else f"v{__version__}")
        self.version.setProperty("out", "true" if self.outdated else "false")
        self.version.style().unpolish(self.version)
        self.version.style().polish(self.version)

    def start_update(self):
        if self.pending_release is None:
            return
        try:
            url = updates.release_page(self.pending_release)
            if QDesktopServices.openUrl(QUrl(url)):
                return
        except UpdateError:
            pass
        self.status.setText(self.t("upd_page_error"))

    # --- fonts -----------------------------------------------------------

    def load_fonts(self):
        try:
            self.choices = discover()
        except Exception:  # noqa: BLE001
            self.choices = []
        prev = self.settings.value("font", "")
        self.font_combo.blockSignals(True)
        self.font_combo.clear()
        self.font_combo.addItem(self.t("font_auto"), "")
        for c in self.choices:
            self.font_combo.addItem(c.label, c.family)
        self.font_combo.setCurrentIndex(max(0, self.font_combo.findData(prev)))
        self.font_combo.blockSignals(False)
        self._font_changed()

    def _font_changed(self):
        name = self.font_combo.currentData()
        self.settings.setValue("font", name or "")
        if not self.choices:
            self.font_note.setText(self.t("font_none"))
            return
        choice = next((c for c in self.choices if c.family == name), self.choices[0])
        self.font_note.setText(
            self.t("font_pick", name=choice.family, ok=choice.persian_probe, total=len(PERSIAN_PROBE))
        )

    # --- file list -------------------------------------------------------

    def browse(self):
        if self.thread is not None:
            return
        start = self.settings.value("last_dir", str(Path.home()))
        names, _ = QFileDialog.getOpenFileNames(self, self.t("add"), start, INPUT_FILTER)
        if names:
            self.settings.setValue("last_dir", str(Path(names[0]).parent))
            self.list.add_paths(Path(n) for n in names)

    def remove_selected(self):
        if self.thread is not None:
            return
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))
        self._refresh()

    def clear_list(self):
        if self.thread is not None:
            return
        self.list.clear()
        self._refresh()

    def _refresh(self):
        busy = self.thread is not None
        count = self.list.count()
        has_fmt = bool(self.selected_formats())
        self.drop_hint.setText(f"{self.t('drop')}\n{self.t('drop_sub')}")
        self.drop_hint.setVisible(count == 0)
        self.list.setVisible(count > 0)
        self.go.setEnabled((not busy and count > 0 and has_fmt)
                           or (busy and not self._stop_requested and self.total > 1))
        if busy:
            self.go.setText(self.t("stopping" if self._stop_requested else
                                   "converting" if self.total == 1 else "stop"))
            self.go.setToolTip(self.t("stop_hint") if self.total > 1 else "")
        else:
            self.go.setText(self.t("convert") if count < 2 else self.t("convert_n", n=count))
            self.go.setToolTip("")
        self.add_btn.setEnabled(not busy)
        self.remove_btn.setEnabled(not busy and bool(self.list.selectedItems()))
        self.clear_btn.setEnabled(not busy and count > 0)
        self.list.setAcceptDrops(not busy)
        self.drop_zone.setAcceptDrops(not busy)
        self.options_card.setEnabled(not busy)
        self.storage_btn.setEnabled(not busy)
        for field in (self.title_edit, self.author_edit):
            field.setEnabled(count <= 1)
            field.setToolTip(self.t("batch_meta") if count > 1 else "")
        if not busy and not has_fmt:
            self.status.setText(self.t("fmt_none"))
        elif not busy and any(self.status.text() == strings["fmt_none"] for strings in STRINGS.values()):
            self.status.setText(self.t("ready"))

    # --- conversion ------------------------------------------------------

    def _start_or_stop(self):
        if self.thread is None:
            self.start()
        else:
            self._stop_after_file()

    def _stop_after_file(self):
        if self.thread is not None and not self._stop_requested:
            self._stop_requested = True
            self.thread.requestInterruption()
            self._refresh()

    def start(self):
        if self.thread is not None or self._close_when_idle:
            return
        jobs = self.list.paths()
        fmts = self.selected_formats()
        if not jobs or not fmts:
            return
        single = len(jobs) == 1
        settings = {
            "title": self.title_edit.text().strip() if single else "",
            "author": self.author_edit.text().strip() if single else "",
            "font": self.font_combo.currentData() or "",
            "max_pages": self.pages.value() or None,
            "keep_notes": self.notes.isChecked(),
            "formats": fmts,
            "ocr_engine": self.engine_combo.currentData() or "auto",
            "paragraph_style": self.para_combo.currentData() or "auto",
        }
        self.last_output = None
        self.reveal_btn.setEnabled(False)
        self._first_error = ""
        self._stop_requested = False
        self._done_count = 0
        self.total = len(jobs)
        self.thread = Converter(jobs, settings)
        self.thread.progress.connect(self._on_progress)
        self.thread.item_done.connect(self._on_item)
        self.thread.item_failed.connect(self._on_fail)
        self.thread.all_done.connect(self._on_all_done)
        self.thread.finished.connect(self._on_thread_finished)
        self.bar.setValue(0)
        self.bar.setVisible(True)
        self.status.setStyleSheet("")
        self.status.setAccessibleDescription("")
        self.status.setText(self.t("working", n=self.total))
        self._refresh()
        self.thread.start()

    def _on_progress(self, frac: float, msg: str):
        overall = (self._done_count + frac) / max(1, self.total)
        self.bar.setValue(int(overall * 1000))
        self.status.setText(msg)

    def _on_item(self, result):
        self._done_count += 1
        self.last_output = result.primary_path
        self.reveal_btn.setEnabled(self.last_output is not None)
        names = ", ".join(p.name for p in result.output_paths) or result.source.name
        self.status.setText(self.t(
            "result",
            name=names,
            pages=result.pages_read,
            heads=result.headings,
            blocks=result.blocks,
            engine=result.engine_used,
        ))

    def _on_fail(self, name: str, message: str):
        self._done_count += 1
        failure = self.t("failed_item", name=name, message=message)
        if not self._first_error:
            self._first_error = failure
        self.status.setText(failure)

    def _on_all_done(self, ok: int, failed: int):
        self._done_count = 0
        left = max(0, self.total - ok - failed)
        self.bar.setValue(int(1000 * (ok + failed) / max(1, self.total)))
        summary = (self.t("stopped", ok=ok, failed=failed, left=left) if left else
                   self.t("all_part", ok=ok, failed=failed) if failed else self.t("all_ok", n=ok))
        if self._first_error:
            detail = " ".join(self._first_error.split())
            summary += "\n" + (detail if len(detail) <= 240 else detail[:239] + "…")
        self.status.setText(summary)
        self.status.setAccessibleDescription(self._first_error)
        if failed:
            self.status.setStyleSheet(
                f"color: {THEMES['dark' if self._dark() else 'light']['bad']};"
            )

    def _on_thread_finished(self):
        worker, self.thread = self.thread, None
        if worker is not None:
            worker.deleteLater()
        self._refresh()
        self._maybe_close()

    # --- dialogs ---------------------------------------------------------

    def show_storage(self):
        if self.thread is None and self.storage_dialog is None:
            dlg = self.storage_dialog = StorageDialog(self)
            try:
                dlg.exec()
            finally:
                self.storage_dialog = None
                dlg.deleteLater()

    def _version_note(self) -> str:
        if self.outdated:
            return self.t("upd_banner", v=self.outdated)
        if self.checked:
            return self.t("upd_current", mine=__version__)
        return self.t("unreachable" if self._attempted_check else "upd_unknown", mine=__version__)

    def show_about(self):
        box = QMessageBox(self)
        box.setWindowTitle(self.t("about"))
        box.setTextFormat(Qt.RichText)
        box.setText(self.t("about_body", v=__version__))
        box.setInformativeText(self._version_note())
        box.setIconPixmap(icon_pixmap(88))
        box.addButton(QMessageBox.Close)
        view = self.pending_release is not None
        action = box.addButton(self.t("upd_install" if view else "retry_check"), QMessageBox.ActionRole)
        action.setEnabled(view or self.check is None)
        box.exec()
        if box.clickedButton() is action:
            if view:
                self.start_update()
            else:
                self.check_for_updates()

    def reveal_output(self):
        if self.last_output:
            subprocess.run(["open", "-R", str(self.last_output)], check=False)

    def _maybe_close(self):
        if self._close_when_idle and self.thread is None and self.check is None:
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        if self.storage_dialog is not None and self.storage_dialog.downloader is not None:
            event.ignore()
            self.storage_dialog.legacy.setText(self.t("busy_dl"))
            return
        if self.thread is not None or self.check is not None:
            event.ignore()
            if self._close_when_idle:
                return
            if self.thread is not None:
                ans = QMessageBox.question(self, self.t("close_q"), self.t("close_body"),
                                           QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if ans != QMessageBox.Yes:
                    return
            self._close_when_idle = True
            self._stop_after_file()
            # A thread can finish while the native confirmation runs its own
            # event loop. Recheck rather than waiting synchronously.
            self._maybe_close()
            return
        super().closeEvent(event)


def register_bundled_fonts() -> list[str]:
    added: list[str] = []
    if not BUNDLED_DIR.is_dir():
        return added
    for path in sorted(BUNDLED_DIR.iterdir()):
        if path.suffix.lower() not in (".ttf", ".otf"):
            continue
        fid = QFontDatabase.addApplicationFont(str(path))
        if fid >= 0:
            added += QFontDatabase.applicationFontFamilies(fid)
    return added


def icon_pixmap(size: int) -> QPixmap:
    if ICON_PNG.exists():
        pm = QPixmap(str(ICON_PNG))
        if not pm.isNull():
            return pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return QPixmap()


def splash_pixmap(theme: str) -> QPixmap:
    tok = THEMES[theme]
    w, h = 580, 340
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)

    p.setPen(QPen(QColor(tok["border"]), 1.0))
    p.setBrush(QColor(tok["card"]))
    p.drawRoundedRect(QRectF(6, 6, w - 12, h - 12), 24, 24)

    art = icon_pixmap(136)
    if not art.isNull():
        p.drawPixmap(int((w - art.width()) / 2), 30, art)

    family = QApplication.instance().font().family()
    p.setPen(QColor(tok["text"]))
    p.setFont(QFont(family, 24, QFont.Bold))
    p.drawText(QRectF(0, 178, w, 38), int(Qt.AlignCenter), APP_DISPLAY_NAME)
    p.setFont(QFont(family, 16))
    p.drawText(QRectF(0, 220, w, 28), int(Qt.AlignCenter), APP_DISPLAY_NAME_FA)

    p.setPen(QColor(tok["muted"]))
    p.setFont(QFont(family, 12))
    p.drawText(
        QRectF(0, 258, w, 22),
        int(Qt.AlignCenter),
        "RTL EPUB · Word (.docx) · Markdown · HTML · Searchable PDF",
    )
    p.drawText(
        QRectF(0, 288, w, 20),
        int(Qt.AlignCenter),
        f"{STRINGS['en']['credit']}  ·  {STRINGS['fa']['credit']}",
    )
    p.end()
    return pm


class Splash(QSplashScreen):
    def mousePressEvent(self, event):
        self.hide()
        event.accept()


def main(argv=None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setApplicationVersion(__version__)
    if ICON_PNG.exists():
        app.setWindowIcon(QIcon(str(ICON_PNG)))

    bundled = register_bundled_fonts()
    for family in (*bundled, "Vazirmatn", "IRANSans", "Sahel", "Shabnam", "Tahoma"):
        f = QFont(family, 13)
        if f.exactMatch() or family == "Tahoma":
            app.setFont(f)
            break

    theme = "dark" if app.palette().color(QPalette.Window).lightness() < 128 else "light"
    splash = Splash(splash_pixmap(theme))
    splash.show()
    app.processEvents()

    started = time.monotonic()
    win = MainWindow()
    win.show()
    win.raise_()
    win.activateWindow()
    win.check_for_updates()

    dwell = max(0, int((SPLASH_MIN - (time.monotonic() - started)) * 1000))
    QTimer.singleShot(dwell, lambda: splash.finish(win))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
