"""Independently reopen and render an end-to-end synthetic mixed Persian PDF.
Runs without network if the eight verified OCR model files are already available.
"""
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import zipfile
from xml.etree import ElementTree as ET

import pikepdf as p
import pypdfium2 as f
import pytest
from docx import Document
from persian_ebook import convert as c, ketab_engine as k


def test_real_ocr_mixed_native_and_scanned_leaves(tmp_path):
    if not k.models_status()["ready"]:
        pytest.skip("Offline test requires the already-downloaded OCR models")
    R = tmp_path
    def digest(data):
        return hashlib.sha256(data).hexdigest()
    subprocess.run([sys.executable, str(Path(__file__).with_name('make_mirrored_fixture_pdf.py')),
                    str(R/'persian-vector.pdf')], check=True)
    # Deliberately rasterize the digit-bearing mirrored fixture; the separate
    # native fixture is for verifying PDFKit without OCR.
    raw=(R/'persian-vector.pdf').read_bytes()
    with f.PdfDocument(raw) as original:
        bitmap=original[0].render(scale=2.2); image=bitmap.to_pil().copy()
    buff=io.BytesIO(); image.save(buff,format='PDF',resolution=158.4);buff.seek(0)
    with p.Pdf.open(buff) as scan, p.Pdf.new() as out:
        for label in ('ALPHA','SCAN','OMEGA'):
            if label=='SCAN': out.pages.append(scan.pages[0]); continue
            page=out.add_blank_page(page_size=(360,450))
            font=p.Dictionary(Type=p.Name.Font,Subtype=p.Name.Type1,BaseFont=p.Name.Helvetica)
            page.obj.Resources=p.Dictionary(Font=p.Dictionary(F1=font))
            page.obj.Contents=out.make_stream(('BT /F1 8 Tf 10 400 Td ('+label+' original selectable vector leaf; preserve my content and position.) Tj ET').encode())
        out.save(R/'mixed-live.pdf')
    source=R/'mixed-live.pdf'; old=digest(source.read_bytes())
    r=c.convert(source,R/'out',output_format='all',ocr_engine='auto')
    rows=[]
    with f.PdfDocument(source) as a, f.PdfDocument(r.searchable_pdf_path) as b:
        assert len(a)==len(b)==3
        for i,(before,after) in enumerate(zip(a,b)):
            tx=after.get_textpage().get_text_bounded()
            pix_before=before.render(scale=1).to_pil().tobytes();pix_after=after.render(scale=1).to_pil().tobytes()
            assert pix_before==pix_after and before.get_size()==after.get_size()
            if i in (0,2): assert ('ALPHA' if i==0 else 'OMEGA') in tx
            else:
                assert 'فارسی' in tx and '۱۲۳۴' in tx
                assert after.get_textpage().search('فارسی').get_next() is not None
            rows.append((i+1, len(tx)))
    from Quartz import PDFDocument
    from Foundation import NSURL
    native = PDFDocument.alloc().initWithURL_(NSURL.fileURLWithPath_(str(r.searchable_pdf_path)))
    for expected_index, phrase in enumerate(('ALPHA', 'فارسی', 'OMEGA')):
        hits = native.findString_withOptions_(phrase, 0)
        assert hits
        assert {native.indexForPage_(p) for hit in hits for p in hit.pages()} == {expected_index}
    assert old==digest(source.read_bytes())
    for n in ('md_path','html_path'):
        s=getattr(r,n).read_text()
        assert 'فارسی' in s and '۱۲۳۴' in s and 'ALPHA' in s and 'OMEGA' in s
    doc=Document(r.docx_path); assert 'فارسی' in '\n'.join(x.text for x in doc.paragraphs)
    with zipfile.ZipFile(r.epub_path) as z:
        data=[ET.fromstring(z.read(x)) for x in z.namelist() if x.endswith(('.xml','.xhtml','.opf','.ncx'))]
        assert any('فارسی' in ''.join(x.itertext()) for x in data)
