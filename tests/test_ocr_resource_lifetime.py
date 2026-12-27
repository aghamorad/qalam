"""Conversion must retire decoded coverage maps without a global garbage sweep."""
import gc
import weakref
from unittest.mock import patch

from fontTools.ttLib import TTFont
from persian_ebook import fonts


def test_ephemeral_coverage_face_retires_without_cyclic_gc():
    from contextlib import contextmanager

    actual = fonts.BUNDLED_DIR / "Vazirmatn-Regular.ttf"
    face_refs = []

    @contextmanager
    def tracked(path):
        with TTFont(str(path), lazy=True) as f:
            face_refs.append(weakref.ref(f))
            yield [f]

    enabled = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        with patch.object(fonts, "_open_faces", tracked):
            for _ in range(3):
                coverage, persian = fonts._cmap_stats(actual)
                assert coverage >= fonts.MIN_ARABIC_COVERAGE and persian > 0
                assert face_refs[-1]() is None, "closed face still owns a decoded character map"
    finally:
        if enabled:
            gc.enable()
        gc.collect()


def test_repeat_convert_font_choice_is_current_and_caller_owned(tmp_path, monkeypatch):
    import shutil
    src = fonts.BUNDLED_DIR / "Vazirmatn-Regular.ttf"
    p = tmp_path / "example.ttf"
    shutil.copyfile(src, p)
    scan_calls = []
    get_family = fonts.family_name
    def counted(path):
        scan_calls.append(path)
        return get_family(path)
    monkeypatch.setattr(fonts, "family_name", counted)
    monkeypatch.setattr(fonts, "_sfnt_paths", lambda: sorted(tmp_path.glob("*.ttf")))
    c1 = fonts.discover()
    assert len(c1) == len(scan_calls) == 1
    expected = c1[0].family
    c1[0].family = "unrelated"
    c1[0].sources.clear()
    c2 = fonts.discover()
    assert c2[0].family == expected and c2[0].sources == [p]
    assert len(scan_calls) == 1, "unchanged catalog parsed a second time"
    # Same path and same length, different inode; never revive stale metadata.
    replacement = tmp_path / "other"
    replacement.write_bytes(bytes(src.stat().st_size))
    replacement.replace(p)
    assert fonts.discover() == [] and len(scan_calls) == 2
    p.unlink()
    assert fonts.discover() == []
    shutil.copyfile(src, p)
    assert fonts.discover()[0].family == expected and len(scan_calls) == 3
