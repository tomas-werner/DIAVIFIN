"""DIAVIFIN V3.0 RC27.1 API. Local-only by default; optional synthetic TLS pilot behind a trusted loopback proxy.
Run from project root: python -m backend.server. Never bind publicly.
"""
# A local direct module launch must use the same .env-aware entrypoint as the
# Windows/Linux scripts. TLS recipe processes deliberately use OS env only.
if __name__ == '__main__':
    import os
    if os.getenv('DIAVIFIN_DEPLOYMENT_MODE', 'local') != 'tls-pilot':
        from backend.cloud_start import main
        raise SystemExit(main())

from pathlib import Path
from contextlib import asynccontextmanager
from io import BytesIO
from datetime import date, datetime
import shutil
import re
from typing import Literal
from fastapi import FastAPI, File, Form, UploadFile, HTTPException, Request, Depends
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
from backend.deployment import settings,BodyAdmission
from backend.collaboration import require_user
@asynccontextmanager
async def recipe_lifespan(app):
    if settings.tls:
        from backend.commissioning import assess
        from starlette.concurrency import run_in_threadpool
        if settings.hosted_neon_recipe and not settings.proxy_token:
            raise RuntimeError('Hosted recipe requires its authenticated local proxy.')
        report=await run_in_threadpool(assess,require_configured=True)
        if not report['tls_recipe_precheck_passed']:
            raise RuntimeError('Recette TLS refusee. Verifier le profil et executer le diagnostic de mise en service.')
        if settings.hosted_neon_recipe:
            from backend.collaboration import engine
            await run_in_threadpool(engine)
    yield

app = FastAPI(lifespan=recipe_lifespan, title='DIAVIFIN recipe tools', version='3.0.0rc32.0', docs_url=None if settings.tls else '/docs', openapi_url=None if settings.tls else '/openapi.json', redoc_url=None)
app.add_middleware(BodyAdmission)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.hosts)

@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # FastAPI's default errors include rejected input. Never echo passwords,
    # OTPs, imported records or other sensitive values in a validation response.
    return JSONResponse({'detail':'Données invalides : vérifier les champs et le format de la requête.'},status_code=422)

from sqlalchemy.exc import DBAPIError, TimeoutError as PoolTimeout
from .db_runtime import failure_status


@app.exception_handler(DBAPIError)
@app.exception_handler(PoolTimeout)
async def database_failure(request: Request, exc):
    code=failure_status(exc)
    detail=('Base temporairement indisponible. Actualiser et verifier le resultat avant de relancer.'
            if code==503 else 'Erreur de base de donnees. Controle administrateur requis.')
    return JSONResponse({'detail':detail},status_code=code)


def auxiliary_access(request: Request):
    if settings.tls: return require_user(request)


@app.middleware('http')
async def local_only(request: Request, call_next):
    # Upstream stays loopback; the configured proxy must overwrite forwarded headers.
    if not request.client or request.client.host not in ({'127.0.0.1','::1'} if settings.tls else {'127.0.0.1','::1','testclient'}):
        return JSONResponse({'detail':'Local upstream only.'}, status_code=403)
    origin=request.headers.get('origin')
    if settings.tls:
        if not settings.proxy_authorized(request.headers.get('x-diavifin-proxy-token','')):
            return JSONResponse({'detail':'HTTPS proxy required.'},status_code=403)
        if request.headers.get('host','').lower()!=settings.authority or request.headers.get('x-forwarded-proto')!='https':
            return JSONResponse({'detail':'HTTPS proxy required.'},status_code=403)
        if (origin and origin!=settings.origin) or (request.method not in {'GET','HEAD','OPTIONS'} and origin!=settings.origin):
            return JSONResponse({'detail':'Origin denied.'},status_code=403)
    elif origin and not re.fullmatch(r'https?://(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?',origin):
        return JSONResponse({'detail':'Origin denied.'},status_code=403)
    response=await call_next(request)
    response.headers['Cache-Control']='no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['Permissions-Policy']='camera=(), microphone=(), geolocation=()'
    response.headers['Content-Security-Policy']="frame-ancestors 'none'; base-uri 'self'; object-src 'none'; form-action 'self'"
    if settings.tls:response.headers['Strict-Transport-Security']='max-age=86400'
    return response

@app.get('/')
def index():
    if settings.tls:return RedirectResponse('/collaboration',status_code=303)
    return FileResponse(ROOT/'DIAVIFIN.html', media_type='text/html; charset=utf-8')

@app.get('/api/public-config', include_in_schema=False)
def runtime_public_config():
    from .project_config import public_config
    return public_config('tls-pilot' if settings.tls else 'local-only')

@app.get('/assets/runtime-config.js', include_in_schema=False)
def runtime_config_asset():
    return FileResponse(ROOT/'frontend'/'runtime-config.js',media_type='text/javascript; charset=utf-8')

@app.get('/api/health')
def health():
    from .release import RELEASE
    return {'app':'DIAVIFIN','version':'3.0-rc32.0','release':RELEASE,'scope':'tls-pilot' if settings.tls else 'local-only','tesseract':bool(shutil.which('tesseract')),'financial_server':bool(shutil.which('node'))}

async def read_limited(file: UploadFile, limit: int=20*1024*1024):
    data=await file.read(limit+1)
    await file.close()
    if len(data)>limit: raise HTTPException(413,'Fichier trop volumineux (20 Mo max).')
    if not data: raise HTTPException(400,'Fichier vide.')
    return data

@app.post('/api/ocr',dependencies=[Depends(auxiliary_access)])
async def extract(file: UploadFile=File(...),language: str=Form('fra+eng')):
    if language not in {'fra+eng','fra+eng+ara'}: raise HTTPException(400,'Langue OCR non autorisée.')
    data=await read_limited(file)
    try:
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(extract_document,data,language)
    except HTTPException: raise
    except Exception: raise HTTPException(422,'Extraction impossible : document invalide ou non pris en charge.')

def extract_document(data,language):
    import pymupdf
    import pytesseract
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS=30_000_000
    pages=[]
    def perform_ocr(image):
        if not shutil.which('tesseract'): raise HTTPException(503,'Installer Tesseract et les langues fra, eng, ara.')
        return pytesseract.image_to_string(ImageOps.exif_transpose(image).convert('RGB'),lang=language,timeout=25)
    if data.startswith(b'%PDF-'):
        with pymupdf.open(stream=data,filetype='pdf') as doc:
            if doc.needs_pass: raise HTTPException(422,'PDF protégé par mot de passe.')
            if len(doc)>20: raise HTTPException(413,'20 pages maximum par traitement.')
            for idx,page in enumerate(doc):
                text=page.get_text('text',sort=True)
                if len(text.strip())>=30:
                    method='text'
                else:
                    factor=min(2.5, (20_000_000/max(1,page.rect.width*page.rect.height))**.5)
                    pix=page.get_pixmap(matrix=pymupdf.Matrix(factor,factor),alpha=False)
                    text=perform_ocr(Image.frombytes('RGB',(pix.width,pix.height),pix.samples));method='ocr'
                pages.append({'page':idx+1,'method':method,'text':text})
    else:
        from PIL import ImageSequence
        with Image.open(BytesIO(data)) as image:
            if image.format not in {'PNG','JPEG','TIFF'}: raise HTTPException(415,'Format image non pris en charge.')
            if getattr(image,'n_frames',1)>20: raise HTTPException(413,'20 images maximum.')
            for idx,frame in enumerate(ImageSequence.Iterator(image)):
                if frame.width*frame.height>30_000_000: raise HTTPException(413,'Image trop grande.')
                pages.append({'page':idx+1,'method':'ocr','text':perform_ocr(frame.copy())})
    return {'pages':pages,'text':'\n\n'.join(f'--- Page {p["page"]} ({p["method"]}) ---\n{p["text"]}' for p in pages)}

@app.post('/api/document-review',dependencies=[Depends(auxiliary_access)])
async def document_review(file: UploadFile=File(...), language: str=Form('fra+eng')):
    if language not in {'fra+eng','fra+eng+ara'}: raise HTTPException(400,'Langue OCR non autorisée.')
    data=await read_limited(file)
    from starlette.concurrency import run_in_threadpool
    try:
        return await run_in_threadpool(review_document,data,language)
    except HTTPException: raise
    except Exception: raise HTTPException(422,'Extraction impossible : document invalide ou non pris en charge.')

def review_document(data,language):
    import hashlib
    import pymupdf
    result=extract_document(data,language)
    result['sha256']=hashlib.sha256(data).hexdigest()
    result['tables']=[]
    result['warnings']=[]
    # Native ruled PDF tables only; no inferred debit/credit columns from OCR.
    if data.startswith(b'%PDF-'):
        with pymupdf.open(stream=data,filetype='pdf') as doc:
            for p in result['pages']:
                if p['method']!='text':continue
                page=doc[p['page']-1]
                try:
                    for t in page.find_tables(strategy='lines_strict').tables:
                        if len(result['tables'])>=30:
                            result['warnings'].append('Limite de 30 tableaux atteinte.');return result
                        if t.row_count>501 or t.col_count>30:
                            result['warnings'].append(f'Tableau page {p["page"]} trop grand.');continue
                        cells=t.extract()
                        if len(cells)<2 or t.col_count<2:continue
                        result['tables'].append({'page':p['page'],'rows':[[str(x or '')[:4000] for x in r] for r in cells]})
                except Exception:
                    result['warnings'].append(f'Détection de tableaux indisponible page {p["page"]}.')
    return result

@app.post('/api/xlsx',dependencies=[Depends(auxiliary_access)])
async def xlsx(file: UploadFile=File(...)):
    data=await read_limited(file)
    from starlette.concurrency import run_in_threadpool
    try: return await run_in_threadpool(read_workbook,data)
    except HTTPException: raise
    except Exception: raise HTTPException(422,'Classeur illisible ou non pris en charge.')

# A workbook's dimension metadata is not authoritative. Check actual worksheet
# coordinates before iterating, including sparse rows and understated dimensions.
XLSX_MAX_ROWS=50_001
XLSX_MAX_COLS=200
XLSX_MAX_CELLS=1_000_000
XLSX_MAX_TEXT=8*1024*1024

def worksheet_extent(z, path):
    from defusedxml.ElementTree import iterparse
    from openpyxl.utils.cell import coordinate_to_tuple
    ns='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    max_row=max_col=last_row=col=0
    in_row=False
    with z.open(path) as stream:
        for event, elem in iterparse(stream,events=('start','end'),forbid_dtd=True):
            if event=='start' and elem.tag==ns+'row':
                if in_row: raise ValueError('Nested row')
                row=int(elem.get('r',str(last_row+1)))
                if row<=last_row: raise ValueError('Unordered row')
                if row>XLSX_MAX_ROWS: raise HTTPException(413,'Limite de lignes Excel depassee.')
                last_row=row;max_row=row;col=0;in_row=True
            elif event=='end' and elem.tag==ns+'c':
                if not in_row: raise ValueError('Cell outside row')
                address=elem.get('r')
                if address:
                    r,c=coordinate_to_tuple(address)
                    if r!=last_row or c<=col: raise ValueError('Inconsistent cell coordinate')
                else:c=col+1
                if c>XLSX_MAX_COLS: raise HTTPException(413,'Limite de colonnes Excel depassee.')
                col=c;max_col=max(max_col,col)
                if max_row*max_col>XLSX_MAX_CELLS: raise HTTPException(413,'Limite de cellules Excel depassee.')
                elem.clear()
            elif event=='end' and elem.tag==ns+'row':
                if not in_row: raise ValueError('Unexpected row end')
                in_row=False;elem.clear()
                if max_row*max_col>XLSX_MAX_CELLS: raise HTTPException(413,'Limite de cellules Excel depassee.')
    return max_row,max_col

def read_workbook(data):
    from zipfile import ZipFile
    from openpyxl import load_workbook
    from openpyxl.worksheet._read_only import ReadOnlyWorksheet
    with ZipFile(BytesIO(data)) as z:
        entries=z.infolist()
        if len(entries)>2000 or sum(i.file_size for i in entries)>100*1024*1024:
            raise HTTPException(413,'Classeur decompresse trop volumineux.')
        if len({i.filename for i in entries})!=len(entries): raise ValueError('Duplicate ZIP entries')
        wb=load_workbook(BytesIO(data),read_only=True,data_only=True,keep_links=False)
        try:
            ws=wb.active
            if not isinstance(ws,ReadOnlyWorksheet): raise HTTPException(422,'Feuille active non tabulaire.')
            nrows,ncols=worksheet_extent(z,ws._worksheet_path)
            if not nrows or not ncols: raise HTTPException(422,'Feuille active vide.')
            ws.reset_dimensions()
            def val(x):
                if isinstance(x,datetime): return x.date().isoformat() if x.time()==datetime.min.time() else x.isoformat()
                if isinstance(x,date): return x.isoformat()
                return '' if x is None else str(x)
            rows=[];size=0
            for row in ws.iter_rows(min_row=1,max_row=nrows,min_col=1,max_col=ncols,values_only=True):
                out=[val(c) for c in row]
                size+=sum(len(c.encode('utf-8')) for c in out)
                if size>XLSX_MAX_TEXT: raise HTTPException(413,'Contenu texte Excel trop volumineux.')
                rows.append(out)
            while rows and not any(rows[-1]): rows.pop()
            if not rows: raise HTTPException(422,'Feuille active vide.')
            return {'sheet':ws.title,'rows':rows}
        finally: wb.close()

class Report(BaseModel):
    title: str
    rows: list[list[str|float|int|None]]
    note: str=''

def protect_excel(value):
    # Preserve numeric values; untrusted strings must remain inert.
    if isinstance(value,str) and (value.startswith(('\t','\r','\n')) or value.lstrip().startswith(('=','+','@','-'))): return "'"+value
    return value

def validate_report(report,fmt):
    import math
    if not report.rows or not report.rows[0] or len(report.rows)>5000 or len(report.rows[0])>50 or len(report.title)>250 or len(report.note)>3000:
        raise HTTPException(400,'Dimensions du rapport non prises en charge.')
    width=len(report.rows[0])
    if any(len(r)!=width for r in report.rows): raise HTTPException(400,'Table non rectangulaire.')
    if width*len(report.rows)>50_000: raise HTTPException(413,'Rapport trop volumineux.')
    if fmt=='docx' and (width>12 or len(report.rows)>1000): raise HTTPException(413,'Rapport Word trop volumineux. Utiliser Excel ou scinder le rapport.')
    if fmt=='pptx' and max(1,(len(report.rows)-1+9)//10)*max(1,(width-1+4)//5)>100:
        raise HTTPException(413,'Rapport PowerPoint trop volumineux. Scinder le rapport.')
    # XML 1.0 legal character range: reject, rather than silently strip input.
    invalid=re.compile(r'[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]')
    total=0
    for v in (report.title,report.note):
        if invalid.search(v): raise HTTPException(422,'Caractere non pris en charge dans le rapport.')
        total+=len(v)
    for row in report.rows:
        for v in row:
            if isinstance(v,str):
                if invalid.search(v): raise HTTPException(422,'Caractere non pris en charge dans le rapport.')
                if len(v)>5000: raise HTTPException(413,'Cellule du rapport trop longue.')
                total+=len(v)
            elif v is not None:
                try: valid=math.isfinite(v)
                except (ValueError,OverflowError,TypeError): valid=False
                if not valid: raise HTTPException(422,'Nombre non fini dans le rapport.')
            if total>1_000_000: raise HTTPException(413,'Contenu texte du rapport trop volumineux.')

@app.post('/api/export/{fmt}',dependencies=[Depends(auxiliary_access)])
def export(fmt: Literal['xlsx','docx','pptx'],report:Report):
    validate_report(report,fmt)
    buf=BytesIO()
    if fmt=='xlsx':
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
        wb=Workbook();ws=wb.active;ws.title='Analyse indicative'
        ws.append([protect_excel(report.title)]);ws.append([protect_excel(report.note)]);ws.append([])
        for r in report.rows: ws.append([protect_excel(v) for v in r])
        for c in ws[4]: c.fill=PatternFill('solid',fgColor='102B43');c.font=Font(color='FFFFFF',bold=True)
        ws.freeze_panes='B5';ws.auto_filter.ref=f'A4:{get_column_letter(len(report.rows[0]))}{len(report.rows)+3}'
        ws.column_dimensions['A'].width=40
        for i in range(2,len(report.rows[0])+1): ws.column_dimensions[get_column_letter(i)].width=20
        for row in ws.iter_rows(min_row=5):
            for c in row[1:]:
                if isinstance(c.value,(int,float)): c.number_format='#,##0.00;[Red]-#,##0.00'
        wb.save(buf);mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    elif fmt=='docx':
        from docx import Document
        from docx.shared import Inches,Pt,RGBColor
        doc=Document();doc.add_heading(report.title,0);doc.add_paragraph(report.note)
        table=doc.add_table(rows=0,cols=len(report.rows[0]));table.style='Light Shading Accent 1'
        for row in report.rows:
            cells=table.add_row().cells
            for c,v in zip(cells,row):c.text='' if v is None else (f'{v:,.2f}' if isinstance(v,(int,float)) else str(v))
        doc.save(buf);mime='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    else:
        from pptx import Presentation
        from pptx.util import Inches,Pt
        from pptx.dml.color import RGBColor
        prs=Presentation();prs.slide_width=Inches(13.333);prs.slide_height=Inches(7.5)
        # Paginate rows and year columns so the table stays legible.
        width=len(report.rows[0]); column_groups=[[0]+list(range(start,min(start+5,width))) for start in range(1,width,5)] or [[0]]
        for indices in column_groups:
            for offset in (range(1,len(report.rows),10) if len(report.rows)>1 else [1]):
                segment=[report.rows[0]]+report.rows[offset:offset+10]
                slide=prs.slides.add_slide(prs.slide_layouts[6]);bg=slide.background.fill;bg.solid();bg.fore_color.rgb=RGBColor(244,247,251)
                box=slide.shapes.add_textbox(Inches(.5),Inches(.35),Inches(12.3),Inches(.8));p=box.text_frame.paragraphs[0];p.text=report.title;p.font.size=Pt(25);p.font.bold=True;p.font.color.rgb=RGBColor(16,43,67)
                t=slide.shapes.add_table(len(segment),len(indices),Inches(.5),Inches(1.35),Inches(12.3),Inches(min(4.75,len(segment)*.43))).table
                t.columns[0].width=Inches(4.0)
                for j in range(1,len(indices)):t.columns[j].width=Inches(8.3/(len(indices)-1))
                for r,row in enumerate(segment):
                    for j,col in enumerate(indices):
                        c=t.cell(r,j);v=row[col];c.text='' if v is None else (f'{v:,.2f}' if isinstance(v,(int,float)) else str(v));c.fill.solid();c.fill.fore_color.rgb=RGBColor(16,43,67) if r==0 else RGBColor(255,255,255) if r%2 else RGBColor(235,242,247)
                        for p in c.text_frame.paragraphs:
                            p.font.size=Pt(12);p.font.bold=r==0;p.font.color.rgb=RGBColor(255,255,255) if r==0 else RGBColor(16,43,67)
                b=slide.shapes.add_textbox(Inches(.5),Inches(6.35),Inches(12.3),Inches(.75));b.text_frame.word_wrap=True;p=b.text_frame.paragraphs[0];p.text=report.note;p.font.size=Pt(11)
        if not len(prs.slides):
            slide=prs.slides.add_slide(prs.slide_layouts[5]);slide.shapes.title.text=report.title
        prs.save(buf);mime='application/vnd.openxmlformats-officedocument.presentationml.presentation'
    buf.seek(0)
    return StreamingResponse(buf,media_type=mime,headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_analyse.{fmt}"'})

# Collaborative pilot: same loopback-only boundary, separate from offline workspace.
from backend.collaboration import router as collaboration_router
from backend import financial_server  # Register RC3 routes before inclusion.
app.include_router(collaboration_router)
from backend.remote_grid import router as remote_grid_router
app.include_router(remote_grid_router)
from backend.integration_center import router as integration_center_router
app.include_router(integration_center_router)

@app.get('/workspace/{workspace_id}/integration-center', include_in_schema=False)
def integration_center_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.access(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'integration_center.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.workbench import router as workbench_router
app.include_router(workbench_router)

@app.get('/workspace/{workspace_id}/workbench', include_in_schema=False)
def workbench_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.access(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'workbench.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.form_center import router as form_center_router
app.include_router(form_center_router)

@app.get('/workspace/{workspace_id}/form-center', include_in_schema=False)
def form_center_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.access(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'form_center.html', media_type='text/html; charset=utf-8')

from backend.governance_center import router as governance_center_router
app.include_router(governance_center_router)

@app.get('/workspace/{workspace_id}/governance-center', include_in_schema=False)
def governance_center_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'governance_center.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.operations_center import router as operations_center_router
app.include_router(operations_center_router)

@app.get('/workspace/{workspace_id}/operations-center', include_in_schema=False)
def operations_center_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'governance_center.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.reporting_center import router as reporting_center_router
app.include_router(reporting_center_router)

@app.get('/workspace/{workspace_id}/reporting-center', include_in_schema=False)
def reporting_center_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'governance_center.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.analysis_data_center import router as analysis_data_center_router
app.include_router(analysis_data_center_router)

@app.get('/workspace/{workspace_id}/analysis-data-center', include_in_schema=False)
def analysis_data_center_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'governance_center.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.grid_preferences import router as grid_preferences_router
app.include_router(grid_preferences_router)

@app.get('/workspace/{workspace_id}/remote-grid', include_in_schema=False)
def remote_grid_page(workspace_id: str):
    return FileResponse(ROOT/'frontend'/'remote_grid.html', media_type='text/html; charset=utf-8')

from backend.write_access import router as write_policy_router
app.include_router(write_policy_router)
from backend.read_access import router as read_policy_router
app.include_router(read_policy_router)
from backend.access_matrix import router as access_matrix_router
app.include_router(access_matrix_router)

@app.get('/access-matrix')
def access_matrix_page():
    return FileResponse(ROOT/'frontend'/'access_matrix.html', media_type='text/html; charset=utf-8')
from backend.accounting_review import router as accounting_review_router
app.include_router(accounting_review_router)
from backend.document_vault import router as vault_router
app.include_router(vault_router)

@app.get('/collaboration')
def collaboration_portal():
    return FileResponse(ROOT/'frontend'/'collaboration.html', media_type='text/html; charset=utf-8')

@app.get('/workspace/{workspace_id}/vault')
def vault_page(workspace_id: str):
    return FileResponse(ROOT/'frontend'/'vault.html', media_type='text/html; charset=utf-8')

@app.get('/workspace/{workspace_id}')
def shared_workspace(workspace_id: str):
    # No data is embedded in HTML; API enforces authenticated membership.
    return FileResponse(ROOT/'DIAVIFIN.html', media_type='text/html; charset=utf-8')

from backend.operations_status import router as ops_router
app.include_router(ops_router)

@app.get('/operations')
def operations_page():
    return FileResponse(ROOT/'frontend'/'operations.html', media_type='text/html; charset=utf-8')


@app.get('/permissions')
def permissions_page():
    return FileResponse(ROOT/'frontend'/'permissions.html', media_type='text/html; charset=utf-8')

@app.get('/read-permissions')
def read_permissions_page():
    return FileResponse(ROOT/'frontend'/'read_permissions.html', media_type='text/html; charset=utf-8')

@app.get('/workspace/{workspace_id}/read')
def filtered_workspace_page(workspace_id: str):
    return FileResponse(ROOT/'frontend'/'filtered_read.html', media_type='text/html; charset=utf-8')

@app.get('/workspace/{workspace_id}/accounting-review')
def accounting_review_page(workspace_id: str):
    return FileResponse(ROOT/'frontend'/'accounting_review.html', media_type='text/html; charset=utf-8')

from backend.team_work import router as team_router
app.include_router(team_router)

@app.get("/workspace/{workspace_id}/team")
def team_page(workspace_id: str):
    return FileResponse(ROOT / "frontend" / "team_work.html", media_type="text/html; charset=utf-8")

from backend.sage_intake import router as sage_intake_router
app.include_router(sage_intake_router)

@app.get('/workspace/{workspace_id}/sage-intake')
def sage_intake_page(workspace_id: str):
    return FileResponse(ROOT/'frontend'/'sage_intake.html', media_type='text/html; charset=utf-8')

from backend.import_center import router as import_center_router
app.include_router(import_center_router)

from backend.import_followup import router as import_followup_router
app.include_router(import_followup_router)

@app.get('/workspace/{workspace_id}/import-center')
def import_center_page(workspace_id: str):
    return FileResponse(ROOT/'frontend'/'import_center.html', media_type='text/html; charset=utf-8')

from backend.normalized_read import router as normalized_router
app.include_router(normalized_router)

@app.get('/workspace/{workspace_id}/normalized')
def normalized_page(workspace_id: str):
    return FileResponse(ROOT/'frontend'/'normalized.html', media_type='text/html; charset=utf-8')

from backend.matching import router as matching_router
app.include_router(matching_router)

@app.get('/workspace/{workspace_id}/matching')
def matching_page(workspace_id: str):
    return FileResponse(ROOT/'frontend'/'matching.html', media_type='text/html; charset=utf-8')

from backend.business_cycle import router as business_cycle_router
app.include_router(business_cycle_router)

@app.get('/workspace/{workspace_id}/business-cycle')
def business_cycle_page(workspace_id: str):
    return FileResponse(ROOT/'frontend'/'business_cycle.html', media_type='text/html; charset=utf-8')

from backend.statement_builder import router as statement_builder_router
app.include_router(statement_builder_router)

@app.get('/workspace/{workspace_id}/statement-builder')
def statement_builder_page(workspace_id: str):
    return FileResponse(ROOT/'frontend'/'statement_builder.html', media_type='text/html; charset=utf-8')

from backend.financial_automation import router as financial_automation_router
app.include_router(financial_automation_router)

@app.get('/workspace/{workspace_id}/financial-automation')
def financial_automation_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'financial_automation.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.bi_portfolio import router as bi_router
app.include_router(bi_router)

@app.get('/bi')
def bi_page():
    return FileResponse(ROOT/'frontend'/'bi_portfolio.html', media_type='text/html; charset=utf-8')

from backend.real_estate import router as estate_router
app.include_router(estate_router)

@app.get('/workspace/{workspace_id}/real-estate')
def real_estate_page(workspace_id:str,user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.access(conn,workspace_id,user)
    return FileResponse(ROOT/'frontend'/'real_estate.html',media_type='text/html; charset=utf-8',headers={'Cache-Control':'no-store'})

from backend.finance_center import router as finance_center_router
app.include_router(finance_center_router)

@app.get('/workspace/{workspace_id}/finance-center', include_in_schema=False)
def finance_center_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.access(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'finance_center.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.management_center import router as management_center_router
app.include_router(management_center_router)

@app.get('/workspace/{workspace_id}/management-center', include_in_schema=False)
def management_center_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.access(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'management_center.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.commercial_center import router as commercial_center_router
app.include_router(commercial_center_router)

@app.get('/workspace/{workspace_id}/commercial-center', include_in_schema=False)
def commercial_center_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.access(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'commercial_center.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.accounting_center import router as accounting_center_router
app.include_router(accounting_center_router)

@app.get('/workspace/{workspace_id}/accounting-center', include_in_schema=False)
def accounting_center_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.access(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'accounting_center.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.accounting_ledger import router as ledger_router
app.include_router(ledger_router)

@app.get('/workspace/{workspace_id}/accounting-ledger')
def ledger_page(workspace_id:str,user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.access(conn,workspace_id,user)
    return FileResponse(ROOT/'frontend'/'accounting_ledger.html',media_type='text/html; charset=utf-8',headers={'Cache-Control':'no-store'})

from backend.ledger_bridge import router as ledger_projection_router
app.include_router(ledger_projection_router)

@app.get('/workspace/{workspace_id}/ledger-projection')
def ledger_projection_page(workspace_id:str):
    return FileResponse(ROOT/'frontend'/'ledger_projection.html', media_type='text/html; charset=utf-8')

from backend.accounting_proposals import router as proposal_router
app.include_router(proposal_router)

@app.get('/workspace/{workspace_id}/accounting-proposals')
def proposals_page(workspace_id:str):
    return FileResponse(ROOT/'frontend'/'accounting_proposals.html', media_type='text/html; charset=utf-8')

from backend.accounting_reference import router as accounting_reference_router
app.include_router(accounting_reference_router)
from backend.vat_reconciliation import router as vat_reconciliation_router
app.include_router(vat_reconciliation_router)
from backend.vat_register import router as vat_register_router
app.include_router(vat_register_router)
from backend.vat_timing import router as vat_timing_router
app.include_router(vat_timing_router)
from backend.vat_declaration_review import router as vat_declaration_review_router
app.include_router(vat_declaration_review_router)

@app.get('/workspace/{workspace_id}/accounting-reference')
def reference_page(workspace_id:str):
    return FileResponse(ROOT/'frontend'/'accounting_reference.html',media_type='text/html; charset=utf-8')

from backend.asset_register import router as asset_register_router
app.include_router(asset_register_router)

@app.get('/workspace/{workspace_id}/asset-register')
def asset_register_page(workspace_id:str):
    return FileResponse(ROOT/'frontend'/'asset_register.html',media_type='text/html; charset=utf-8')

from backend.closing_review import router as closing_review_router
app.include_router(closing_review_router)

@app.get('/workspace/{workspace_id}/closing-review')
def closing_review_page(workspace_id:str):
    return FileResponse(ROOT/'frontend'/'closing_review.html',media_type='text/html; charset=utf-8')

from backend.annual_close import router as annual_close_router
app.include_router(annual_close_router)
from backend.chart_import import router as chart_import_router
app.include_router(chart_import_router)

@app.get("/workspace/{workspace_id}/annual-close",include_in_schema=False)
def annual_close_page(workspace_id:str):
    return FileResponse(ROOT/"frontend"/"annual_close.html",media_type="text/html; charset=utf-8")

from backend.year_end_operations import router as year_end_operations_router
app.include_router(year_end_operations_router)

@app.get('/workspace/{workspace_id}/year-end-operations',include_in_schema=False)
def year_end_operations_page(workspace_id:str):
    return FileResponse(ROOT/'frontend'/'year_end_operations.html',media_type='text/html; charset=utf-8')

from backend.closing_operations import router as closing_operations_router
app.include_router(closing_operations_router)

@app.get("/workspace/{workspace_id}/closing-operations",include_in_schema=False)
def closing_operations_page(workspace_id:str):
    return FileResponse(ROOT/"frontend"/"closing_operations.html",media_type="text/html; charset=utf-8")


from backend.sage_exchange import router as sage_exchange_router
app.include_router(sage_exchange_router)
from backend.sage_supervision import router as sage_supervision_router
app.include_router(sage_supervision_router)

@app.get("/workspace/{workspace_id}/sage-exchange",include_in_schema=False)
def sage_exchange_page(workspace_id:str):
    return FileResponse(ROOT/"frontend"/"sage_exchange.html",media_type="text/html; charset=utf-8")


from backend.fpa_review import router as fpa_review_router
app.include_router(fpa_review_router)

@app.get("/workspace/{workspace_id}/fpa-review",include_in_schema=False)
def fpa_review_page(workspace_id:str,user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.access(conn,workspace_id,user)
    return FileResponse(ROOT/'frontend'/'fpa_review.html',media_type='text/html; charset=utf-8',headers={'Cache-Control':'no-store'})


from backend.analytic_budget import router as analytic_budget_router
app.include_router(analytic_budget_router)
from backend.actual_intake_preview import router as actual_intake_preview_router
app.include_router(actual_intake_preview_router)
from backend.actual_allocation_store import router as actual_allocation_store_router
app.include_router(actual_allocation_store_router)

@app.get("/workspace/{workspace_id}/analytic-budget",include_in_schema=False)
def analytic_budget_page(workspace_id:str,user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.access(conn,workspace_id,user)
    return FileResponse(ROOT/'frontend'/'analytic_budget.html',media_type='text/html; charset=utf-8',headers={'Cache-Control':'no-store'})


from backend.budget_builder import router as budget_builder_router
app.include_router(budget_builder_router)

from backend.budget_dashboard import router as budget_dashboard_router
app.include_router(budget_dashboard_router)

from backend.budget_commitments import router as budget_commitments_router
app.include_router(budget_commitments_router)

@app.get('/workspace/{workspace_id}/budget-commitments', include_in_schema=False)
def budget_commitments_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'budget_commitments.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.pilot_cost_price import router as pilot_cost_price_router
app.include_router(pilot_cost_price_router)
from backend.pilot_project_forecast import router as pilot_project_forecast_router
app.include_router(pilot_project_forecast_router)
from backend.pilot_cash_forecast import router as pilot_cash_forecast_router
app.include_router(pilot_cash_forecast_router)
from backend.pilot_budget_exports import router as pilot_budget_exports_router
app.include_router(pilot_budget_exports_router)
from backend.budget_approval import router as budget_approval_router
app.include_router(budget_approval_router)
from backend.account_code_policy import router as account_code_policy_router
app.include_router(account_code_policy_router)
from backend.party_account_links import router as party_account_links_router
app.include_router(party_account_links_router)
from backend.auxiliary_ledger import router as auxiliary_ledger_router
app.include_router(auxiliary_ledger_router)

@app.get('/workspace/{workspace_id}/auxiliary-ledger',include_in_schema=False)
def auxiliary_ledger_page(workspace_id:str,user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:c.indexed_read(conn,workspace_id,user)
    return FileResponse(ROOT/'frontend'/'auxiliary_ledger.html',media_type='text/html; charset=utf-8',headers={'Cache-Control':'no-store'})

@app.get('/workspace/{workspace_id}/party-account-links',include_in_schema=False)
def party_account_links_page(workspace_id:str,user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:c.indexed_read(conn,workspace_id,user)
    return FileResponse(ROOT/'frontend'/'party_account_links.html',media_type='text/html; charset=utf-8',headers={'Cache-Control':'no-store'})

@app.get('/workspace/{workspace_id}/account-code-policy', include_in_schema=False)
def account_code_policy_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'account_code_policy.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

@app.get('/workspace/{workspace_id}/budget-approval', include_in_schema=False)
def budget_approval_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'budget_approval.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

@app.get('/workspace/{workspace_id}/cash-forecast', include_in_schema=False)
def pilot_cash_forecast_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'cash_forecast.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

@app.get('/workspace/{workspace_id}/cost-price', include_in_schema=False)
def pilot_cost_price_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'cost_price.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.budget_revision import router as budget_revision_router
app.include_router(budget_revision_router)

@app.get('/workspace/{workspace_id}/budget-revision', include_in_schema=False)
def budget_revision_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'budget_revision.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

@app.get('/workspace/{workspace_id}/budget-dashboard', include_in_schema=False)
def budget_dashboard_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'budget_dashboard.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

# Budget design workbench: native pilot services. No additional approval
# route or production migration is introduced here.
from backend.operational_budget import router as operational_budget_router
from backend.capital_budget import router as capital_budget_router
from backend.working_capital_budget import router as working_capital_budget_router
from backend.budget_financial_statements import router as budget_financial_statements_router

for budget_router in (operational_budget_router, capital_budget_router,
                      working_capital_budget_router, budget_financial_statements_router):
    app.include_router(budget_router)

@app.get('/workspace/{workspace_id}/budget-workbench', include_in_schema=False)
def budget_workbench_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'budget_workbench.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

@app.get('/workspace/{workspace_id}/budget-builder', include_in_schema=False)
def budget_builder_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'budget_builder.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.direction_cockpit import router as direction_cockpit_router
app.include_router(direction_cockpit_router)

@app.get("/direction-cockpit",include_in_schema=False)
def direction_cockpit_page():
    return FileResponse(ROOT/"frontend"/"direction_cockpit.html",media_type="text/html; charset=utf-8")


from backend.operational_bi import router as operational_bi_router
app.include_router(operational_bi_router)

@app.get("/operational-bi",include_in_schema=False)
def operational_bi_page():
    return FileResponse(ROOT/"frontend"/"operational_bi.html",media_type="text/html; charset=utf-8")


from backend.management_reporting import router as management_reporting_router
app.include_router(management_reporting_router)

@app.get("/management-reporting",include_in_schema=False)
def management_reporting_page():
    return FileResponse(ROOT/"frontend"/"management_reporting.html",media_type="text/html; charset=utf-8")


from backend.group_review import router as group_review_router
app.include_router(group_review_router)

from backend.group_budget import router as group_budget_router
app.include_router(group_budget_router)

@app.get('/group-budget',include_in_schema=False)
def group_budget_page(user=Depends(require_user)):
    return FileResponse(ROOT/'frontend'/'group_budget.html',media_type='text/html; charset=utf-8',headers={'Cache-Control':'no-store'})

@app.get("/group-review",include_in_schema=False)
def group_review_page():
    return FileResponse(ROOT/"frontend"/"group_review.html",media_type="text/html; charset=utf-8")


from backend.financial_analysis import router as financial_analysis_router
app.include_router(financial_analysis_router)
from backend.financial_diagnostic import router as financial_diagnostic_router
app.include_router(financial_diagnostic_router)

@app.get("/workspace/{workspace_id}/financial-diagnostic",include_in_schema=False)
def financial_diagnostic_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'financial_diagnostic.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.financial_scoring import router as financial_scoring_router
app.include_router(financial_scoring_router)

@app.get("/workspace/{workspace_id}/financial-scoring",include_in_schema=False)
def financial_scoring_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'financial_scoring.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

from backend.valuation_review import router as valuation_review_router
app.include_router(valuation_review_router)

@app.get("/workspace/{workspace_id}/valuation-review",include_in_schema=False)
def valuation_review_page(workspace_id:str):
    return FileResponse(ROOT/"frontend"/"valuation_review.html",media_type="text/html; charset=utf-8")

from backend.advanced_finance import router as advanced_finance_router
app.include_router(advanced_finance_router)
from backend.funding_table import router as funding_table_router
app.include_router(funding_table_router)
from backend.etic_review import router as etic_review_router
app.include_router(etic_review_router)
from backend.income_tax_review import router as income_tax_review_router
app.include_router(income_tax_review_router)
from backend.withholding_review import router as withholding_review_router
app.include_router(withholding_review_router)
from backend.tax_calendar import router as tax_calendar_router
app.include_router(tax_calendar_router)
from backend.fiscal_risk import router as fiscal_risk_router
app.include_router(fiscal_risk_router)

@app.get("/workspace/{workspace_id}/fiscal-risk",include_in_schema=False)
def fiscal_risk_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'fiscal_risk.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})

@app.get("/workspace/{workspace_id}/tax-calendar",include_in_schema=False)
def tax_calendar_page(workspace_id: str, user=Depends(require_user)):
    from backend import collaboration as c
    with c.engine().begin() as conn:
        c.indexed_read(conn, workspace_id, user)
    return FileResponse(ROOT/'frontend'/'tax_calendar.html', media_type='text/html; charset=utf-8', headers={'Cache-Control':'no-store'})


@app.get("/workspace/{workspace_id}/withholding-review",include_in_schema=False)
def withholding_review_page(workspace_id:str):
    return FileResponse(ROOT/"frontend"/"withholding_review.html",media_type="text/html; charset=utf-8")


@app.get("/workspace/{workspace_id}/income-tax",include_in_schema=False)
def income_tax_review_page(workspace_id:str):
    return FileResponse(ROOT/"frontend"/"income_tax_review.html",media_type="text/html; charset=utf-8")


@app.get("/workspace/{workspace_id}/etic-review",include_in_schema=False)
def etic_review_page(workspace_id:str):
    return FileResponse(ROOT/"frontend"/"etic_review.html",media_type="text/html; charset=utf-8")


@app.get("/workspace/{workspace_id}/funding-table",include_in_schema=False)
def funding_table_page(workspace_id:str):
    return FileResponse(ROOT/"frontend"/"funding_table.html",media_type="text/html; charset=utf-8")


@app.get("/workspace/{workspace_id}/financial-analysis",include_in_schema=False)
def financial_analysis_page(workspace_id:str):
    return FileResponse(ROOT/"frontend"/"financial_analysis.html",media_type="text/html; charset=utf-8")


from backend.external_adapter import router as external_adapter_router
app.include_router(external_adapter_router)

@app.get("/workspace/{workspace_id}/external-adapter",include_in_schema=False)
def external_adapter_page(workspace_id:str):
    return FileResponse(ROOT/"frontend"/"external_adapter.html",media_type="text/html; charset=utf-8")


from backend.cycle_trace import router as cycle_trace_router
app.include_router(cycle_trace_router)

@app.get("/workspace/{workspace_id}/cycle-trace",include_in_schema=False)
def cycle_trace_page(workspace_id:str):
    return FileResponse(ROOT/"frontend"/"cycle_trace.html",media_type="text/html; charset=utf-8")

from backend.workflow_builder import router as workflow_router
app.include_router(workflow_router)

@app.get('/workflow-builder')
def workflow_builder_page():
    return FileResponse(ROOT/'frontend'/'workflow_builder.html', media_type='text/html; charset=utf-8')

from backend.legacy_normalization import router as migration_readiness_router
app.include_router(migration_readiness_router)

from backend.unified_projection import router as unified_projection_router
app.include_router(unified_projection_router)

if __name__=='__main__':
    import os,uvicorn
    port=int(os.environ.get('DIAVIFIN_PORT','8080'))
    if not 1024<=port<=65535:raise SystemExit('DIAVIFIN_PORT : port compris entre 1024 et 65535.')
    uvicorn.run(app,host='127.0.0.1',port=port,access_log=False,proxy_headers=False)

