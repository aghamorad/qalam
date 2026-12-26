"""Offline corruption/roundtrip regressions. All documents and output are synthetic."""
from pathlib import Path
import hashlib
import io
import xml.etree.ElementTree as ET
import zipfile

import pikepdf
import pytest
from PIL import Image
from persian_ebook import convert as c, epub, ketab_engine as k, render, ocr
from persian_ebook.extract import Span
from persian_ebook.structure import Structure, Block


TEXT = "ALPHA This is an original selectable text layer for a mixed document."
def document(path, contents=(TEXT,)):
    """Create PDF from vector text strings and blank placeholders."""
    with pikepdf.Pdf.new() as out:
        for i, t in enumerate(contents):
            page = out.add_blank_page(page_size=(360 + i*10, 450 + i*10))
            if t:
                font = pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica)
                page.obj.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
                page.obj.Contents = out.make_stream(f'BT /F1 8 Tf 10 400 Td ({t}) Tj ET'.encode())
        out.save(path)
    return path

@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    monkeypatch.setenv("QALAM_DATA_DIR", str(tmp_path / "synthetic-settings"))
    monkeypatch.setattr(c, 'pick', lambda *args: None)

def test_searchable_pdf_keeps_all_three_pages_in_original_order(tmp_path, monkeypatch):
    from ketab_ocr.book.page import Page, Line, Source
    from ketab_ocr.book.layout import analyze
    from importlib import import_module; upstream=import_module('ketab_ocr.book.convert')
    from types import SimpleNamespace
    import pypdfium2 as pdfium
    orig = document(tmp_path/'mixed.pdf', (TEXT, None, TEXT.replace('ALPHA', 'OMEGA')))
    monkeypatch.setattr(k, 'require_models', lambda: tmp_path, raising=False)
    monkeypatch.setattr(upstream, 'load_models', lambda **kw: None)
    middle = 'CENTER searchable text'
    def synthetic_reader(models, name, image, source):
        line = Line((20,40,340,65), middle, middle)
        page = Page(name,*image.size,[line],[0],[],[],source)
        return SimpleNamespace(page=page,crops={})
    monkeypatch.setattr(analyze, 'analyze_page', synthetic_reader)
    result = c.convert(orig, output_format="pdf",ocr_engine="ketab")
    with pdfium.PdfDocument(result.searchable_pdf_path) as f:
        assert len(f) == 3
        assert [pg.get_size() for pg in f] == [(360,450),(370,460),(380,470)]
        for pg, expected in zip(f,['ALPHA',middle,'OMEGA']):
            assert expected in pg.get_textpage().get_text_bounded()

def test_late_writer_failure_does_not_leave_an_earlier_export(tmp_path, monkeypatch):
    src = document(tmp_path/'input.pdf')
    out = tmp_path/'exports'
    def bad_write(st, dst, opts):
        dst.write_text('incomplete')
        raise OSError("test: disk full")
    monkeypatch.setattr(c.exporters, 'write_docx', bad_write)
    with pytest.raises(OSError):
        c.convert(src,out,output_format="epub,docx",ocr_engine="none")
    assert not list(out.glob("*"))

def test_existing_export_is_never_replaced(tmp_path):
    src = document(tmp_path/'input.pdf'); dst=tmp_path/'book.md'
    dst.write_text("Personal annotations.")
    with pytest.raises(FileExistsError):
        c.convert(src,dst,output_format='md',ocr_engine='none')
    assert dst.read_text()=='Personal annotations.'

def test_dotted_output_directory_not_treated_as_a_filename(tmp_path):
    src = document(tmp_path/'input.pdf')
    dst=tmp_path/'drafts.v2';dst.mkdir()
    r=c.convert(src,dst,output_format='md',ocr_engine='none')
    assert r.md_path == dst/'input.md' and r.md_path.is_file()

def test_digital_pdf_is_already_searchable_and_subset_really_honored(tmp_path):
    import pypdfium2 as pdfium
    src = document(tmp_path/'input.pdf',(TEXT,TEXT+' PAGE 2'))
    r=c.convert(src,tmp_path/'subset.pdf',max_pages=1,output_format='pdf',ocr_engine='none')
    assert r.searchable_pdf_path == tmp_path/'subset.pdf'
    with pdfium.PdfDocument(r.searchable_pdf_path) as out:
        assert len(out) == 1 and 'ALPHA' in out[0].get_textpage().get_text_bounded()

def test_no_empty_ebook_for_blank_scan_with_ocr_off(tmp_path):
    with pytest.raises(ValueError,match=r'(?i)text|OCR'):
        c.convert(document(tmp_path/'blank.pdf',(None,)),output_format='md',ocr_engine='none')

def test_negative_page_count_rejected_before_an_ocr_job(tmp_path,monkeypatch):
    monkeypatch.setattr(k,'run_ketab_ocr',lambda *a,**kw: pytest.fail('started unbounded OCR'))
    with pytest.raises(ValueError, match=r'(?i)page'):
        c.convert(document(tmp_path/'x.pdf'),output_format='md',ocr_engine='ketab',max_pages=-1)

def test_multiframe_tiff_never_drops_later_pages(tmp_path,monkeypatch):
    from importlib import import_module; upstream=import_module('ketab_ocr.book.convert')
    from ketab_ocr.book.layout import analyze
    from ketab_ocr.book.page import Page, Line
    from types import SimpleNamespace
    src=tmp_path/'two.tiff'
    Image.new('L',(400,400),100).save(src,save_all=True,append_images=[Image.new('L',(400,400),150)])
    monkeypatch.setattr(k,'require_models',lambda: tmp_path,raising=False)
    monkeypatch.setattr(upstream,'load_models',lambda **kw: None)
    def synthetic(models,name,image,source):
        text='صفحه اول' if image.getpixel((0,0))==100 else 'صفحه دوم'
        return SimpleNamespace(page=Page(name,*image.size,[Line((10,20,180,60),text,text)],[0],[],[],source),crops={})
    monkeypatch.setattr(analyze,'analyze_page',synthetic)
    r=c.convert(src,tmp_path/'full.md',output_format='md')
    assert r.pages_read == r.pages_total == 2
    md=r.md_path.read_text(); assert 'صفحه اول' in md and 'صفحه دوم' in md
    r=c.convert(src,tmp_path/'part.md',output_format='md',max_pages=1)
    assert r.pages_read == 1 and r.pages_total == 2 and 'صفحه دوم' not in r.md_path.read_text()

def test_quoted_persian_figure_metadata_and_asset_iri_roundtrip(tmp_path):
    from urllib.parse import unquote
    src='assets/تصویر & "Study" #1.png'
    caption='تابلو "A & B"؛ نگارهٔ ۱۲'
    st=Structure([Block('figure', [Span(caption,14,'Sans',0,(0,0,20,20))], 0, meta={'caption':caption,'rel_src':src})],14,{})
    buf=io.BytesIO(); Image.new('RGB',(16,16)).save(buf,format='PNG')
    path=epub.build(st,tmp_path/'quotes.epub',render.RenderOptions(title='کتاب A & B'),asset_bytes={src:buf.getvalue()})
    with zipfile.ZipFile(path) as z:
        opf=ET.fromstring(z.read('OEBPS/content.opf'))
        chapters=[ET.fromstring(z.read(n)) for n in z.namelist() if n.endswith('.xhtml')]
        image=next(e for ch in chapters for e in ch.findall('.//{*}img'))
        assert image.get('alt') == caption
        href=next(e.get('href') for e in opf.findall('.//{*}item') if e.get('id')=='asset-1')
        assert unquote(href)==src and 'OEBPS/'+src in z.namelist()
        assert image.get('src')=='../'+href and '#' not in href

def test_invalid_pdf_does_not_publish(tmp_path):
    src=tmp_path/'bad.pdf'; src.write_bytes(b'Not a PDF')
    with pytest.raises(ValueError):
        c.convert(src,tmp_path/'exports',ocr_engine='none')
    assert not (tmp_path/'exports').exists()

def test_auto_defective_page_routes_to_ketab_without_releasing_box_glyphs(tmp_path, monkeypatch):
    from persian_ebook import extract
    old = extract._extract_page
    def mark_defect(*args):
        pg = old(*args)
        pg.defect = "replacement"
        return pg
    monkeypatch.setattr(extract, "_extract_page", mark_defect)
    class NeedsOCR(Exception): pass
    def record(*args, **kwargs): raise NeedsOCR()
    monkeypatch.setattr(k, 'run_ketab_ocr', record)
    with pytest.raises(NeedsOCR):
        c.convert(document(tmp_path/'problem.pdf'), output_format='md')
    with pytest.raises(ValueError,match='not readable'):
        c.convert(document(tmp_path/'problem2.pdf'), output_format='md',ocr_engine='none')

def test_large_tesseract_page_capped_before_allocation(monkeypatch,tmp_path):
    from types import SimpleNamespace
    pg=SimpleNamespace(boundsForBox_=lambda box: SimpleNamespace(size=SimpleNamespace(width=12000.,height=9000.)))
    dims=[]
    monkeypatch.setattr(ocr,'_context',lambda w,h: dims.append((w,h)) or None)
    with pytest.raises(ocr.OcrError):
        ocr.rasterize_to(pg,tmp_path/'page.jpg')
    assert dims and max(dims[0]) <= 4096 and dims[0][0]/dims[0][1] == pytest.approx(4/3)

def test_sibling_file_race_preserves_competing_writer_and_rolls_back(tmp_path,monkeypatch):
    src=document(tmp_path/'packet.pdf')
    out=tmp_path/'out'
    original=c.exporters.write_docx
    def other_writer(st, dst, opts):
        value=original(st,dst,opts)
        (out/'packet.docx').write_bytes(b"other writer")
        return value
    monkeypatch.setattr(c.exporters,'write_docx',other_writer)
    with pytest.raises(FileExistsError):
        c.convert(src,out,output_format='epub,docx',ocr_engine='none')
    assert (out/'packet.docx').read_bytes()==b"other writer"
    assert list(out.iterdir())==[out/'packet.docx']

def test_implicit_gui_rerun_creates_a_copy(tmp_path):
    src=document(tmp_path/'book.pdf')
    first=c.convert(src,output_format='md',ocr_engine='none')
    first.md_path.write_text('annotations')
    second=c.convert(src,output_format='md',ocr_engine='none')
    assert first.md_path.read_text()=='annotations'
    assert second.md_path!=first.md_path and 'ALPHA' in second.md_path.read_text()

def test_no_conversion_side_effects_for_wrong_suffix_or_input_alias(tmp_path):
    src=document(tmp_path/'book.pdf')
    before=src.read_bytes()
    with pytest.raises(ValueError,match='extension'):
        c.convert(src,tmp_path/'essay.docx',output_format='md',ocr_engine='none')
    with pytest.raises(FileExistsError):
        c.convert(src,src,output_format='pdf',ocr_engine='none')
    assert src.read_bytes()==before
    assert not (tmp_path/'essay.md').exists()

def test_check_layer_all_rows_unread_returns_failure(tmp_path,monkeypatch,capsys):
    from persian_ebook import cli,extract
    monkeypatch.setattr(extract,'check_layer',lambda path,sample:[extract.LayerSample(1,0.,200,0,"OCR unavailable")])
    assert cli.check_layer_report(tmp_path/'book.pdf',1)!=0
    assert "unread" in capsys.readouterr().out

def test_empty_model_store_never_attempts_an_implicit_download(tmp_path,monkeypatch):
    from PIL import Image
    src=tmp_path/'valid.png'; Image.new('L',(80,80),200).save(src)
    monkeypatch.setattr(k,'ensure_models',lambda **kw: pytest.fail('implicit download requested'))
    with pytest.raises(RuntimeError,match='download-models'):
        c.convert(src,tmp_path/'out',output_format='md')
    assert not (tmp_path/'out').exists()

def test_large_image_header_is_rejected_before_decode_and_models(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from contextlib import nullcontext
    src=tmp_path/'large.tif'; src.write_bytes(b'header stub')
    monkeypatch.setattr(Image,'open',lambda path: nullcontext(SimpleNamespace(width=7000,height=6000)))
    monkeypatch.setattr(k,'require_models',lambda: pytest.fail('model loaded before size check'),raising=False)
    with pytest.raises(ValueError,match='36 megapixels'):
        c.convert(src,output_format='md')
    assert not (tmp_path/'converted').exists()

def test_private_assets_for_markdown_survive_neighbor_books(tmp_path,monkeypatch):
    from urllib.parse import unquote
    import re
    srcs=[document(tmp_path/f'{name} (scan).pdf') for name in ('first','second')]
    rel='assets/فصل (1) #1.png'
    def read(source,dir,**kw):
        raw=source.stem.encode()
        block=Block('figure',[Span('نگاره',14,'Sans',0,(0,0,50,50))],0,
                    meta={'caption':'نگاره','rel_src':rel})
        return Structure([block],14,{}),1,1,None,{rel:raw}
    monkeypatch.setattr(k,'run_ketab_ocr',read)
    results=[c.convert(src,tmp_path/'out',output_format='md',ocr_engine='ketab').md_path for src in srcs]
    for src,md in zip(srcs,results):
        link=unquote(re.search(r'!\[[^]]*\]\(([^)]+)\)',md.read_text()).group(1))
        assert (md.parent/link).read_bytes()==src.stem.encode()

def test_no_searchable_pdf_success_with_zero_recognized_text(tmp_path,monkeypatch):
    from importlib import import_module
    from ketab_ocr.book.layout import analyze
    from ketab_ocr.book.page import Page
    from types import SimpleNamespace
    blank=document(tmp_path/'empty.pdf',(None,None))
    monkeypatch.setattr(k,'require_models',lambda: tmp_path,raising=False)
    monkeypatch.setattr(import_module('ketab_ocr.book.convert'),'load_models',lambda **kw:None)
    monkeypatch.setattr(analyze,'analyze_page',lambda models,name,image,source: SimpleNamespace(
        page=Page(name,*image.size,[],[],[],[],source),crops={}))
    with pytest.raises(ValueError,match=r'(?i)text'):
        c.convert(blank,tmp_path/'out',output_format='pdf',ocr_engine='ketab')
    assert not (tmp_path/'out').exists()

def test_short_native_title_requires_no_ocr_and_is_not_reported_as_a_scan(tmp_path, monkeypatch):
    src = document(tmp_path / 'short.pdf', ('Chapter one',))
    monkeypatch.setattr(k, 'run_ketab_ocr', lambda *args, **kw: pytest.fail('unnecessary OCR'))
    result = c.convert(src, output_format='md')
    assert result.engine_used == 'pdfkit' and result.scanned_pages == 0
    assert 'Chapter one' in result.md_path.read_text()


def test_short_native_folio_on_a_page_image_still_requires_ocr(tmp_path, monkeypatch):
    src = tmp_path / 'numbered-scan.pdf'
    backing = io.BytesIO()
    img = Image.new('RGB', (400, 500), 'white')
    # Stand in for a page of scanned print: a single page-sized raster object.
    img.paste((50, 50, 50), (25, 30, 200, 400))
    img.save(backing, format='PDF', resolution=72)
    backing.seek(0)
    with pikepdf.Pdf.open(backing) as pdf:
        page = pdf.pages[0]
        page.obj.Resources.Font = pikepdf.Dictionary(F1=pikepdf.Dictionary(
            Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica))
        page.contents_add(b'BT /F1 9 Tf 20 20 Td (Page one) Tj ET')
        pdf.save(src)
    class NeedsOCR(Exception): pass
    def mark(*args, **kwargs): raise NeedsOCR()
    monkeypatch.setattr(k, 'run_ketab_ocr', mark)
    with pytest.raises(NeedsOCR):
        c.convert(src, output_format='md')

def test_sparse_book_never_discards_every_indexed_leaf_as_furniture(tmp_path):
    import pypdfium2 as pdfium
    phrases=[f"Folio {i:04d} / A true indexed text leaf kept in the source book unchanged."
             for i in range(1,321)]
    src=document(tmp_path/'sparse-book.pdf',phrases)
    original=hashlib.sha256(src.read_bytes()).digest()
    result=c.convert(src,tmp_path/'sparse-out',output_format='md,pdf',ocr_engine='none')
    assert result.pages_read==result.pages_total==320
    text=result.md_path.read_text()
    assert all(f'Folio {i:04d}' in text for i in range(1,321))
    assert hashlib.sha256(result.searchable_pdf_path.read_bytes()).digest()==original
    excerpt=c.convert(src,tmp_path/'excerpt.pdf',max_pages=12,output_format='pdf',ocr_engine='none')
    with pdfium.PdfDocument(excerpt.searchable_pdf_path) as f:
        assert len(f)==12
        assert all(f'Folio {i:04d}' in pg.get_textpage().get_text_bounded()
                   for i,pg in enumerate(f,1))

def test_real_running_head_does_not_remove_its_words_from_body_text():
    from persian_ebook.extract import Document, Line, Page
    from persian_ebook.structure import build

    header = "عنوان تکراری"
    pages = []
    for i in range(6):
        lines = []
        for j, (text, y) in enumerate(((header, 12), (header, 200),
                                       (f"متن اصلی این برگ شماره {i} است.", 230))):
            box = (100., y, 400., y + 15)
            lines.append(Line([Span(text, 14., 'Sans', 0, box)], i, j, box, 500., 700.))
        pages.append(Page(i, 500., 700., lines))
    st = build(Document(Path("fixture.pdf"), pages, len(pages)))
    assert st.stats.get('dropped_running') == 6
    assert " ".join(b.text for b in st.blocks).count(header) == 6
