"""Offscreen interaction tests. No network, OCR assets, real files, or native dialogs."""
import os
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from persian_ebook import gui
from persian_ebook.convert import ConvertResult
from persian_ebook.paths import JsonSettings
from persian_ebook.updates import ReleaseInfo


@pytest.fixture
def ui(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("QALAM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(gui, "discover", lambda: [
        gui.FontChoice("Fixture Serif", tmp_path / "fixture.ttf", persian_probe=9),
    ])
    monkeypatch.setattr(gui, "fetch_latest_release", lambda timeout: None)
    app = QApplication.instance() or QApplication([])
    prefs = JsonSettings(tmp_path / "prefs.json")
    windows = []
    def window():
        w = gui.MainWindow(prefs)
        windows.append(w)
        w.show()
        app.processEvents()
        return w
    yield app, prefs, window
    for w in windows:
        # Cleanup must not open a confirmation, or destroy a worker even when
        # an assertion failed before the expected finished signal.
        if w.thread is not None:
            until(app, lambda: w.thread is None, 25)
        w.close()
        w.deleteLater()
    app.processEvents()


def until(app, predicate, timeout=4):
    end = time.monotonic() + timeout
    while not predicate() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.012)  # allow Python-backed worker threads to acquire the GIL
    app.processEvents()
    assert predicate(), "timed out waiting for Qt"


def click(widget):
    QTest.mouseClick(widget, Qt.LeftButton)


def synthetic(directory, name):
    p = directory / name
    p.write_bytes(b"synthetic test; never passed to real OCR")
    return p


def test_persisted_font_survives_startup_and_language_switch(ui):
    _, prefs, new = ui
    prefs.setValue("font", "Fixture Serif")
    w = new()
    assert w.font_combo.currentData() == "Fixture Serif"
    click(w.lang_fa)
    assert w.font_combo.currentData() == prefs.value("font") == "Fixture Serif"


def test_file_picker_queues_each_real_supported_file_once(ui, tmp_path, monkeypatch):
    _, _, new = ui
    w = new()
    good = synthetic(tmp_path, "A.PDF")
    folder = tmp_path / "not-a-page.png"
    folder.mkdir()
    choices = (good, good, folder, tmp_path / "gone.pdf", synthetic(tmp_path, "notes.txt"))
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: ([str(x) for x in choices], ""))
    click(w.add_btn)
    assert w.list.paths() == [good]
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: ([], ""))
    click(w.add_btn)
    assert w.list.paths() == [good]


def test_format_and_selection_controls_recover(ui, tmp_path):
    app, _, new = ui
    w = new()
    w.list.add_paths([synthetic(tmp_path, "first.pdf")]); w._refresh()
    assert not w.remove_btn.isEnabled()
    w.list.setCurrentRow(0)
    assert w.remove_btn.isEnabled()
    for box in w.fmt_checks.values():
        if box.isChecked():
            click(box)
    assert not w.go.isEnabled() and w.status.text() == w.t("fmt_none")
    click(w.fmt_checks["epub"])
    assert w.go.isEnabled() and w.status.text() != w.t("fmt_none")
    w.list.setFocus()
    QTest.keyClick(w.list, Qt.Key_Delete)
    app.processEvents()
    assert not w.list.count() and not w.go.isEnabled()


@pytest.mark.parametrize("lang", ["en", "fa"])
def test_compact_reading_controls_show_full_choices_and_names(ui, lang):
    app, _, new = ui
    w = new()
    w.set_language(lang); w.resize(640, 760); app.processEvents()
    for field in ("engine_combo", "para_combo"):
        widget = getattr(w, field)
        assert widget.width() >= widget.minimumSizeHint().width(), field
    for field, label in (("engine_combo", "engine_lbl"), ("para_combo", "para_lbl"),
                         ("title_edit", "title_lbl"), ("author_edit", "author_lbl"),
                         ("font_combo", "font_lbl"), ("pages", "pages_lbl")):
        widget, lab = getattr(w, field), getattr(w, label)
        assert lab.buddy() is widget or widget.accessibleName() == lab.text(), field


def test_bad_preference_type_does_not_break_startup(ui):
    _, prefs, new = ui
    prefs.setValue("output_formats", None)
    w = new()
    assert set(w.selected_formats()) == {"epub", "docx", "md"}


def test_background_release_check_distinguishes_offline_and_can_retry(ui, monkeypatch):
    app, _, new = ui
    w = new()
    w.check_for_updates()
    until(app, lambda: w.check is None or w.check.isFinished())
    assert not w.checked, "an unanswered check must not say this is the latest release"
    release = ReleaseInfo("9.1.0", "v9.1.0", "", "", "")
    monkeypatch.setattr(gui, "fetch_latest_release", lambda timeout: release)
    w.check_for_updates()
    until(app, lambda: w.pending_release == release)
    assert w.banner.isVisible()
    monkeypatch.setattr(gui, "fetch_latest_release", lambda timeout: ReleaseInfo(gui.__version__, f"v{gui.__version__}", "", "", ""))
    until(app, lambda: w.check is None)
    w.check_for_updates()
    until(app, lambda: not w.banner.isVisible())
    assert w.pending_release is None and w.checked


def test_release_handoff_never_installs_or_quits(ui, monkeypatch):
    _, _, new = ui
    w = new()
    release = ReleaseInfo("9.1.0", "v9.1.0", "", "", "")
    w._on_release_answer(release)
    opened = []
    monkeypatch.setattr(gui.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
    monkeypatch.setattr(QMessageBox, "information", lambda *a: QMessageBox.Ok)
    click(w.banner_install)
    assert opened == ["https://github.com/aghamorad/qalam/releases/tag/v9.1.0"]
    assert w.isVisible()


def held_conversion(monkeypatch, app, directory, w):
    entered, finish = threading.Event(), threading.Event()
    calls = []
    def convert(source, **options):
        calls.append(source)
        entered.set()
        if not finish.wait(7):
            raise RuntimeError("test gate timed out")
        artifact = source.with_suffix(".epub")
        artifact.write_bytes(b"synthetic")
        return ConvertResult(source=source, epub_path=artifact)
    monkeypatch.setattr(gui, "convert", convert)
    jobs = [synthetic(directory, name) for name in ("one.pdf", "two.pdf")]
    w.list.add_paths(jobs); w._refresh()
    click(w.go)
    until(app, entered.is_set)
    return finish, calls, jobs


def test_active_batch_stops_at_file_boundary_and_preserves_output(ui, tmp_path, monkeypatch):
    app, _, new = ui
    w = new()
    finish, calls, jobs = held_conversion(monkeypatch, app, tmp_path, w)
    try:
        assert not w.storage_btn.isEnabled(), "cannot trash model files under active OCR"
        assert not w.list.acceptDrops()
        assert w.go.isEnabled() and w.go.text() != w.t("convert_n", n=2)
        click(w.go)
        assert not w.go.isEnabled()
    finally:
        finish.set(); until(app, lambda: w.thread is None)
    assert calls == jobs[:1]
    assert w.last_output == jobs[0].with_suffix(".epub") and w.last_output.is_file()
    assert "1" in w.status.text() and "not started" in w.status.text()
    assert w.storage_btn.isEnabled() and w.list.acceptDrops()


def test_close_during_ocr_waits_without_freezing_ui_or_starting_next_file(ui, tmp_path, monkeypatch):
    app, _, new = ui
    w = new()
    finish, calls, jobs = held_conversion(monkeypatch, app, tmp_path, w)
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.No)
    try:
        assert not w.close() and w.isVisible()
        monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
        now = time.monotonic()
        assert not w.close(), "must not destroy a live converter"
        assert time.monotonic() - now < .5, "do not block event processing on worker.wait"
    finally:
        finish.set(); until(app, lambda: w.thread is None)
    until(app, lambda: not w.isVisible())
    assert calls == jobs[:1]


def test_storage_cannot_be_removed_or_dismissed_mid_download(ui, tmp_path, monkeypatch):
    app, _, new = ui
    w = new()
    dlg = gui.StorageDialog(w)
    entered, finish = threading.Event(), threading.Event()
    def models(progress):
        entered.set()
        if not finish.wait(5):
            raise RuntimeError("test gate timed out")
        return tmp_path
    monkeypatch.setattr(gui.ketab_engine, "ensure_models", models)
    dlg.show()
    click(dlg.dl_btn); until(app, entered.is_set)
    try:
        assert not dlg.uninstall_btn.isEnabled() and not dlg.clear_models_btn.isEnabled()
        QTest.keyClick(dlg, Qt.Key_Escape)
        assert dlg.isVisible()
        assert not dlg.close()
    finally:
        finish.set()
        until(app, lambda: dlg.downloader is None)
    QTest.keyClick(dlg, Qt.Key_Escape)
    assert not dlg.isVisible()


def test_unanswered_release_and_declined_handoff_touch_no_network_or_installer(ui, monkeypatch):
    app, _, new = ui
    w = new()
    w._on_release_answer(ReleaseInfo("9.1.0", "v9.1.0", "", "", ""))
    opened = []
    monkeypatch.setattr(gui.QDesktopServices, "openUrl", lambda url: opened.append(url) and False)
    monkeypatch.setattr(QMessageBox, "information", lambda *a: QMessageBox.Ok)
    click(w.banner_later)
    assert not w.banner.isVisible() and not opened
    w._on_release_answer(ReleaseInfo("9.1.0", "v9.1.0", "", "", ""))
    click(w.banner_install)
    assert len(opened) == 1
    assert "Could not open" in w.status.text()
    assert w.isVisible() and w.banner_install.isEnabled()


def test_storage_failures_visible_and_recoverable(ui, monkeypatch):
    _, _, new = ui
    w = new()
    dlg = gui.StorageDialog(w)
    def denied(*args, **kwargs):
        raise ValueError("Synthetic refused storage location")
    with monkeypatch.context() as m:
        m.setattr(gui.paths, "storage_report", denied)
        dlg.refresh()
        assert "Synthetic refused" in dlg.summary.text()
        assert not dlg.uninstall_btn.isEnabled() and not dlg.dl_btn.isEnabled()
    dlg.refresh()
    assert dlg.uninstall_btn.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    monkeypatch.setattr(gui.paths, "clear_app_data", denied)
    click(dlg.uninstall_btn)
    assert "Synthetic refused" in dlg.legacy.text()


def test_stale_reveal_and_readable_error_between_success_then_failure(ui, tmp_path, monkeypatch):
    app, _, new = ui
    w = new()
    finish, calls, jobs = held_conversion(monkeypatch, app, tmp_path, w)
    finish.set()
    until(app, lambda: w.thread is None)
    assert w.reveal_btn.isEnabled()
    click(w.clear_btn)
    w.list.add_paths([jobs[0]])
    def bad(*args, **kwargs):
        raise ValueError("fixture failure: model needs manual download")
    monkeypatch.setattr(gui, "convert", bad)
    click(w.go)
    assert not w.reveal_btn.isEnabled()
    until(app, lambda: w.thread is None)
    assert not w.reveal_btn.isEnabled() and w.last_output is None
    assert "model needs manual download" in w.status.text()


def test_typing_metadata_in_rtl_single_to_batch_and_back(ui, tmp_path):
    app, prefs, new = ui
    w = new()
    click(w.lang_fa)
    QTest.keyClicks(w.title_edit, "Draft")
    a, b = [synthetic(tmp_path, x) for x in ("chapter-a.pdf", "chapter-b.pdf")]
    w.list.add_paths([a]); w._refresh()
    assert w.title_edit.isEnabled() and w.title_edit.text() == "Draft"
    w.list.add_paths([b]); w._refresh()
    assert not w.title_edit.isEnabled() and w.title_edit.toolTip()
    w.list.setCurrentRow(1)
    w.list.setFocus()
    QTest.keyClick(w.list, Qt.Key_Backspace)
    app.processEvents()
    assert w.list.paths() == [a]
    assert w.title_edit.isEnabled() and w.title_edit.text() == "Draft"
    assert w.layoutDirection() == Qt.RightToLeft and prefs.value("language") == "fa"


def test_repeated_release_check_is_single_flight_and_close_defers(ui, monkeypatch):
    app, _, new = ui
    w = new()
    entered, finish = threading.Event(), threading.Event()
    calls = []
    def fetch(timeout):
        calls.append(timeout); entered.set()
        if not finish.wait(6):
            raise RuntimeError("test gate timed out")
        return None
    monkeypatch.setattr(gui, "fetch_latest_release", fetch)
    w.check_for_updates()
    until(app, entered.is_set)
    w.check_for_updates()
    try:
        assert len(calls) == 1
        start = time.monotonic()
        assert not w.close() and time.monotonic() - start < .5
    finally:
        finish.set()
        until(app, lambda: w.check is None or w.check.isFinished())
    until(app, lambda: not w.isVisible())


def test_native_mirrored_text_layer_reports_missing_ocr_without_network(ui, tmp_path, monkeypatch):
    import subprocess
    import sys
    from persian_ebook.convert import _probe_needs_ketab
    from persian_ebook.extract import extract_pdf
    app, _, new = ui
    w = new()
    pdf = tmp_path / "qt-visual-order.pdf"
    script = Path(__file__).with_name("make_mirrored_fixture_pdf.py")
    subprocess.run([sys.executable, str(script), str(pdf)], check=True, capture_output=True)
    assert _probe_needs_ketab(extract_pdf(pdf, use_ocr=False)), "fixture no longer exercises OCR routing"
    acquisition = []
    def unexpected(*args, **kwargs):
        acquisition.append(True)
        raise AssertionError("an ordinary conversion must not acquire OCR weights")
    monkeypatch.setattr(gui.ketab_engine, "ensure_models", unexpected)
    w.list.add_paths([pdf]); w._refresh()
    click(w.go)
    until(app, lambda: w.thread is None, 15)
    assert not acquisition
    assert w.last_output is None and not w.reveal_btn.isEnabled()
    assert "Download OCR Models" in w.status.text()
    assert not list(tmp_path.rglob("*.epub")), "no substitute text should be silently published"


def test_real_qt_picker_escape_then_accept_from_synthetic_folder(ui, tmp_path, monkeypatch):
    from PySide6.QtCore import QTimer
    app, prefs, new = ui
    w = new()
    prefs.setValue("last_dir", str(tmp_path))
    good = synthetic(tmp_path, "sample.pdf")
    native_method = QFileDialog.getOpenFileNames
    # Keep the actual Qt file picker/modal event loop, not Finder/owner's display.
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda parent, title, start, filter_:
                        native_method(parent, title, start, filter_, "",
                                      QFileDialog.DontUseNativeDialog))
    observations = []
    def interact(accept):
        dlg = app.activeModalWidget()
        if not isinstance(dlg, QFileDialog):
            return
        observations.append((dlg.fileMode(), dlg.directory().absolutePath(), dlg.nameFilters()))
        if accept:
            filename = dlg.findChild(gui.QLineEdit, "fileNameEdit")
            if filename is not None:
                filename.setFocus()
                filename.selectAll()
                QTest.keyClicks(filename, good.name)
                QTest.keyClick(filename, Qt.Key_Return)
        else:
            QTest.keyClick(dlg, Qt.Key_Escape)
    for accepted in (False, True):
        # A guard also closes a broken picker so a regression can't hang CI.
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: app.activeModalWidget().reject() if app.activeModalWidget() else None)
        timer.start(3000)
        QTimer.singleShot(100, lambda answer=accepted: interact(answer))
        click(w.add_btn)
        timer.stop()
        assert w.list.paths() == ([good] if accepted else [])
    assert len(observations) == 2
    for mode, directory, filters in observations:
        assert mode == QFileDialog.ExistingFiles and Path(directory) == tmp_path
        assert "*.pdf" in filters[0] and "*.tiff" in filters[0]


def test_damaged_model_cache_is_recoverable_without_auto_removal(ui, monkeypatch):
    _, _, new = ui
    w = new()
    parent_report = gui.paths.storage_report
    parent_status = gui.ketab_engine.models_status
    monkeypatch.setattr(gui.paths, "storage_report", lambda: dict(parent_report(), models_bytes=10))
    monkeypatch.setattr(gui.ketab_engine, "models_status", lambda: dict(parent_status(), installed_count=0, ready=False))
    dlg = gui.StorageDialog(w)
    assert dlg.clear_models_btn.isEnabled()
    calls = []
    monkeypatch.setattr(gui.paths, "clear_model_cache", lambda: calls.append(True))
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.No)
    click(dlg.clear_models_btn)
    assert not calls


def test_reopen_storage_modal_returns_keyboard_focus_to_launcher(ui):
    from PySide6.QtCore import QTimer
    app, _, new = ui
    w = new()
    actual = []
    def escape_modal():
        modal = app.activeModalWidget()
        actual.append(isinstance(modal, gui.StorageDialog))
        if modal:
            QTest.keyClick(modal, Qt.Key_Escape)
    for _ in range(2):
        w.storage_btn.setFocus()
        QTimer.singleShot(50, escape_modal)
        QTest.keyClick(w.storage_btn, Qt.Key_Space)
        app.processEvents()
        assert not app.activeModalWidget()
        assert w.focusWidget() is w.storage_btn
    assert actual == [True, True]


def test_storage_return_key_defaults_to_keep_data(ui, monkeypatch):
    from PySide6.QtCore import QTimer
    app, _, new = ui
    dlg = gui.StorageDialog(new())
    dlg.show()
    calls, defaults = [], []
    monkeypatch.setattr(gui.paths, "clear_app_data", lambda **kw: calls.append(kw) or [])
    monkeypatch.setattr(QMessageBox, "information", lambda *args: QMessageBox.Ok)
    def press_return():
        box = app.activeModalWidget()
        if isinstance(box, QMessageBox):
            defaults.append(box.standardButton(box.defaultButton()))
            QTest.keyClick(box, Qt.Key_Return)
    QTimer.singleShot(60, press_return)
    click(dlg.uninstall_btn)
    assert defaults == [QMessageBox.No] and not calls
    dlg.close()
