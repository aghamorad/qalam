"""Headless smoke test for Qalam — Persian OCR & Converter GUI wiring."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from persian_ebook import APP_DISPLAY_NAME, APP_DISPLAY_NAME_FA, __version__, paths
from persian_ebook.gui import MainWindow, StorageDialog
from persian_ebook.updates import ReleaseInfo


def run_gui_smoke(sample: Path | None = None) -> None:
    tmp = Path(tempfile.mkdtemp(prefix="qalam-gui-smoke-"))
    prev_dir = os.environ.get("QALAM_DATA_DIR")
    os.environ["QALAM_DATA_DIR"] = str(tmp / "data")
    try:
        _run_gui_smoke_inner(sample, tmp)
    finally:
        if prev_dir is None:
            os.environ.pop("QALAM_DATA_DIR", None)
        else:
            os.environ["QALAM_DATA_DIR"] = prev_dir


def _run_gui_smoke_inner(sample: Path | None, tmp: Path) -> None:
    prefs = paths.JsonSettings(tmp / "settings.json")

    app = QApplication.instance() or QApplication([])
    win = MainWindow(settings=prefs)

    assert win.font_combo.count() >= 1, "font combo did not populate"
    assert not win.go.isEnabled(), "convert button enabled with empty list"
    assert win.credit.text() in ("Made by Morad", "ساختهٔ مراد")

    win.set_language("en")
    assert win.windowTitle() == APP_DISPLAY_NAME
    assert win.go.text() == "Convert"
    assert app.layoutDirection() == Qt.LeftToRight
    assert set(win.fmt_checks) == {"epub", "docx", "md", "html", "pdf", "mobi"}

    win.set_language("fa")
    assert win.windowTitle() == APP_DISPLAY_NAME_FA
    assert app.layoutDirection() == Qt.RightToLeft

    # Version & update banner states
    win.set_language("en")
    assert win.version.text() == f"v{__version__}"
    assert win.banner.isHidden()
    assert win.checked is False and win.check is None
    assert "not completed" in win._version_note()
    win.checked = True
    assert "latest release" in win._version_note()
    fake = ReleaseInfo("9.9.9", "v9.9.9", "Qalam-9.9.9.zip", "https://github.com/a/b", "https://github.com/a/c")
    win._on_release_answer(fake)
    assert not win.banner.isHidden()
    assert "9.9.9" in win.version.text()

    # Storage & observability dialog builds cleanly without crashing
    dlg = StorageDialog(win)
    assert str(tmp / "data") in dlg.summary.text()
    dlg.close()

    if sample is not None:
        assert sample.exists(), sample
        win.pages.setValue(2)
        win.list.add_paths([sample])
        win._refresh()
        assert win.go.isEnabled()

        state = {"timed_out": False}
        win.start()

        poll = QTimer()
        poll.setInterval(25)
        poll.timeout.connect(lambda: app.quit() if win.thread is None else None)
        poll.start()

        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(lambda: (state.update(timed_out=True), app.quit()))
        timeout.start(120_000)

        app.exec()
        assert not state["timed_out"], "conversion timed out"
        assert win.last_output is not None and win.last_output.exists(), win.status.text()
        assert win.reveal_btn.isEnabled()


def test_gui_smoke_headless():
    run_gui_smoke(None)


if __name__ == "__main__":
    sample_arg = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    run_gui_smoke(sample_arg)
    print("all passed")
