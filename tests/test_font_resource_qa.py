import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from persian_ebook import fonts


def test_internal_fallback_filtered_before_loading_massive_cmap(tmp_path):
    p = tmp_path / 'internal.ttf'
    p.touch()
    with patch.object(fonts, '_sfnt_paths', return_value=[p]), \
         patch.object(fonts, 'family_name', return_value='.LastResort'), \
         patch.object(fonts, '_cmap_stats', side_effect=AssertionError('internal cmap must not be loaded')):
        assert fonts.discover() == []


def test_font_resources_closed_even_on_read_or_early_return(tmp_path):
    p = tmp_path / 'fixture.ttf'
    class Face:
        closed = False
        def __getitem__(self, key):
            if key == 'cmap':
                return SimpleNamespace(tables=[SimpleNamespace(cmap={ord('پ'): 1,ord('چ'):2,ord('ژ'):3,ord('گ'):4})])
            if key == 'name':
                return SimpleNamespace(names=[SimpleNamespace(nameID=1,toUnicode=lambda:'Example')])
            raise KeyError(key)
        def isLoaded(self, key): return False
        def close(self): self.closed = True
    import fontTools.ttLib
    for action, expected in [(fonts._cmap_stats,(4,4)),(fonts.family_name,'Example'),(fonts._license_allows_redistribution,False)]:
        face=Face()
        with patch.object(fontTools.ttLib,'TTFont',return_value=face):
            assert action(p)==expected
            assert face.closed, 'font file resource was not closed'
