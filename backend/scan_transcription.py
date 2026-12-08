"""Bounded scanned-bank-PDF OCR assistance, never inferred accounting columns.
The operator transcribes and confirms CSV; keep the original and the transcription.
Restoration checks bytes and the historical plan without rerunning OCR.
"""
from contextlib import contextmanager
from hashlib import sha256
import shutil

from . import source_formats as sf

MAX_SCAN_PAGES = 3
MAX_TRANSCRIPTION = 24000
MAX_SCAN_ROWS = 100


@contextmanager
def pages(raw, first, last):
    import fitz
    try:
        doc = fitz.open(stream=raw, filetype='pdf')
    except Exception:
        sf.fail('PDF scanne illisible.')
    with doc:
        if doc.needs_pass or not 1 <= first <= last <= doc.page_count <= sf.MAX_PAGES or last-first+1 > MAX_SCAN_PAGES:
            sf.fail('Scan : selection de trois pages maximum dans un PDF de 20 pages maximum.')
        selected = [doc[i-1] for i in range(first,last+1)]
        for p in selected:
            if not (0 < p.rect.width <= 3000 and 0 < p.rect.height <= 3000) or p.get_text().strip() or not p.get_images():
                sf.fail('Selection reservee aux pages scannees sans texte natif.')
        yield selected


def selected(selection, kind):
    raw, fmt = sf.read_raw(selection)
    if fmt != 'pdf' or kind != 'bank' or selection.sheet or selection.table != 1 or selection.header_row != 1 or selection.last_row:
        sf.fail('Transcription : PDF bancaire scanne, sans mapping de tableau.')
    first,last = selection.page, selection.last_page or selection.page
    return raw,first,last


def extract(selection, kind):
    raw,first,last = selected(selection, kind)
    if not shutil.which('tesseract'):
        sf.fail('OCR indisponible : installer Tesseract fra et eng.',503)
    import fitz
    import pytesseract
    from PIL import Image
    result=[]
    with pages(raw, first, last) as pp:
        for i,p in enumerate(pp,first):
            factor=min(3, (8_000_000/(p.rect.width*p.rect.height))**.5)
            pix=p.get_pixmap(matrix=fitz.Matrix(factor,factor),colorspace=fitz.csGRAY,alpha=False)
            if pix.width*pix.height>8_100_000:
                sf.fail('Image OCR hors limite.',413)
            try:
                text=pytesseract.image_to_string(Image.frombytes('L',(pix.width,pix.height),pix.samples),lang='fra+eng',config='--psm 6',timeout=15)
            except Exception:
                sf.fail('OCR impossible ou delai depasse.',422)
            if not text.strip() or len(text)>MAX_TRANSCRIPTION:
                sf.fail('Texte OCR vide ou trop long.')
            result.append({'page':i,'text':text})
    return {'raw_sha256':sha256(raw).hexdigest(),'pages':result,'manual_transcription_required':True,'automatic_amounts':False}


def metadata(selection, kind, csv_text):
    raw,first,last=selected(selection,kind)
    if not selection.archive or selection.mapping or not selection.reviewed_scan:
        sf.fail('Original archive et transcription manuellement verifiee obligatoires.')
    with pages(raw,first,last):
        pass
    # Bound stored documentary evidence independently from the ordinary import.
    from .import_center import parse_csv, BANK_HEADER
    if len(csv_text.encode('utf-8'))>MAX_TRANSCRIPTION or len(parse_csv(csv_text,BANK_HEADER))>MAX_SCAN_ROWS:
        sf.fail('Transcription : 100 lignes et 24 000 octets maximum.',413)
    return {'format':'pdf','filename':selection.filename,'raw_sha256':sha256(raw).hexdigest(),
            'mode':'reviewed_scan_transcription','archive':True,'page':first,'scan_last_page':last,
            'mapping':{},'reviewed_csv':csv_text,'transcription_sha256':sha256(csv_text.encode('utf-8')).hexdigest()},raw


def validate_proof(src, source_hash):
    expected={'format','filename','raw_sha256','mode','archive','page','scan_last_page','mapping','reviewed_csv','transcription_sha256','vault_document_id'}
    csv_text=src.get('reviewed_csv')
    if (set(src)!=expected or src['mode']!='reviewed_scan_transcription' or src['format']!='pdf'
            or src['archive'] is not True or src['mapping']!={} or type(src['page']) is not int or type(src['scan_last_page']) is not int
            or not 1<=src['page']<=src['scan_last_page']<=sf.MAX_PAGES or src['scan_last_page']-src['page']+1>MAX_SCAN_PAGES
            or not isinstance(csv_text,str) or len(csv_text.encode('utf-8'))>MAX_TRANSCRIPTION
            or sha256(csv_text.encode('utf-8')).hexdigest()!=source_hash or src['transcription_sha256']!=source_hash):
        raise ValueError('Preuve de transcription invalide.')
    from .import_center import parse_csv, BANK_HEADER
    if len(parse_csv(csv_text,BANK_HEADER))>MAX_SCAN_ROWS:
        raise ValueError('Transcription hors limite.')


def restore_proof(src, raw, receipt, source_records):
    from .import_center import Preview, plan
    validate_proof(src,receipt['source_sha256'])
    if sha256(raw).hexdigest()!=src['raw_sha256']:
        raise ValueError('Scan original divergent.')
    with pages(raw,src['page'],src['scan_last_page']):
        pass
    proof={k:v for k,v in src.items() if k!='vault_document_id'}
    req=Preview(**receipt['context'], revision=receipt['source_revision'],csv_text=src['reviewed_csv'])
    reproduced=plan(source_records,receipt['company_id'],req,proof)
    if not reproduced['eligible'] or reproduced['preview_sha256']!=receipt['preview_sha256']:
        raise ValueError('Plan historique de transcription divergent.')
