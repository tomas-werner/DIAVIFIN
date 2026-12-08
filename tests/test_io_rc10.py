"""Synthetic regression cases for RC10 import/export boundaries."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import sys, re
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from pptx import Presentation
from backend.server import app, validate_report, Report
from backend.release import RELEASE
from fastapi import HTTPException

c=TestClient(app)
assert c.get('/api/health').json()['version']=='3.0-rc32.0'
assert 'DIAVIFIN V'+RELEASE.replace('-rc',' RC')+' | Finance Workspace' in c.get('/').text

def workbook():
    w=Workbook();s=w.active;s.append(['code','amount','note']);s.append(['001',0,None]);s['C4']='last';b=BytesIO();w.save(b);w.close();return b.getvalue()
def altered(fn):
    out=BytesIO()
    with ZipFile(BytesIO(workbook())) as src, ZipFile(out,'w',ZIP_DEFLATED) as dst:
        for i in src.infolist():
            x=src.read(i.filename)
            if i.filename=='xl/worksheets/sheet1.xml':x=fn(x)
            dst.writestr(i.filename,x)
    return out.getvalue()
def read(data):return c.post('/api/xlsx',files={'file':('synthetic.xlsx',data,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')})
expected=[['code','amount','note'],['001','0',''],['','',''],['','','last']]
assert read(workbook()).json()['rows']==expected
for dim in [b'A1:A1',b'A1:XFD1048576']:
    r=read(altered(lambda x:re.sub(br'<dimension ref="[^"]+"\s*/>',b'<dimension ref="'+dim+b'"/>',x)))
    assert r.status_code==200 and r.json()['rows']==expected,r.text[:300]
r=read(altered(lambda x:re.sub(br'<dimension ref="[^"]+"\s*/>',b'',x)))
assert r.status_code==200 and r.json()['rows']==expected,r.text[:300]
assert read(altered(lambda x:x.replace(b'r="4"',b'r="100000"').replace(b'C4',b'C100000'))).status_code==413
assert read(altered(lambda x:x.replace(b'C4',b'ZZ4'))).status_code==413
assert read(altered(lambda x:x.replace(b'C4',b'C5'))).status_code==422
assert read(altered(lambda x:x.replace(b'r="4"',b'r="2"'))).status_code==422
assert read(altered(lambda x:x.replace(b'r="4"',b'r="50000"').replace(b'C4',b'GR50000'))).status_code==413
r=read(altered(lambda x:b'<!DOCTYPE worksheet [<!ENTITY x "PRIVATE_MARKER">]>'+x));assert r.status_code==422 and 'PRIVATE_MARKER' not in r.text
r=read(b'PRIVATE_MARKER_NOT_A_ZIP');assert r.status_code==422 and 'PRIVATE_MARKER' not in r.text
w=Workbook();b=BytesIO();w.save(b);assert read(b.getvalue()).status_code==422
print('PASS RC10: actual dimensions, missing dimension, sparse cells, blank versus zero, malformed coordinates, bounded rectangle, invalid ZIP and DTD.')

base={'title':'Synthetic report','note':'Indicative','rows':[['Item','2026'],['Zero',0],['Missing',None]]}
for fmt in ('xlsx','docx','pptx'):
    def exp(rows,**kwargs):return c.post('/api/export/'+fmt,json={**base,'rows':rows,**kwargs})
    for invalid in ([],[[]],[['a'],['b','c']]):assert exp(invalid).status_code==400,(fmt,invalid)
    assert exp([['a'],['x\x00y']]).status_code==422
    assert exp([['a'],['x'*5001]]).status_code==413
    assert exp([['a']]*5001).status_code==400
    assert exp([['x']*51]).status_code==400
    assert exp(base['rows'],title='t\x01').status_code==422
    assert exp(base['rows']).status_code==200
for n in [float('nan'),float('inf'),float('-inf')]:
    try:validate_report(Report(title='test',rows=[['x'],[n]]),'xlsx')
    except HTTPException as e:assert e.status_code==422
    else:raise AssertionError('accepted non-finite value')
r=c.post('/api/export/xlsx',json={**base,'rows':[['Item','2026'],['  =1+2',-3],['@SUM(A1)',None]]});assert r.status_code==200
w=load_workbook(BytesIO(r.content),data_only=False);s=w.active
assert s['A5'].data_type=='s' and s['A5'].value=="'  =1+2" and s['B5'].value==-3 and s['B6'].value is None
w.close()
r=c.post('/api/export/pptx',json={**base,'rows':[['Only header','2026']]});assert r.status_code==200
p=Presentation(BytesIO(r.content));assert len(p.slides)==1 and any(s.has_table and s.table.cell(0,0).text=='Only header' for s in p.slides[0].shapes)
assert c.post('/api/export/pptx',json={**base,'rows':[['x']]*1002}).status_code==413
assert c.post('/api/export/docx',json={**base,'rows':[['x']*13]}).status_code==413
print('PASS RC10: invalid/empty reports, bounds, XML characters, finite numbers, literal Excel strings, blank values, header-only PPTX.')
