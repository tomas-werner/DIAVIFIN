import sys
from pathlib import Path
from io import BytesIO
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.server import app
from fastapi.testclient import TestClient
from openpyxl import Workbook
client=TestClient(app)
assert client.get('/api/health').json()['app']=='DIAVIFIN'
assert client.get('/').status_code==200
report={'title':'Test DIAVIFIN','note':'Indicatif','rows':[['Indicateur','2025'],['CA',100.5],['Résultat',20.0]]}
for fmt in ('xlsx','docx','pptx'):
    res=client.post('/api/export/'+fmt,json=report)
    assert res.status_code==200 and res.content[:2]==b'PK',res.text[:200]
wb=Workbook();wb.active.append(['code','name']);wb.active.append(['123','test']);buf=BytesIO();wb.save(buf)
res=client.post('/api/xlsx',files={'file':('synthetic.xlsx',buf.getvalue(),'application/octet-stream')})
assert res.status_code==200 and res.json()['rows'][1]==['123','test']
print('OK: health, HTML, XLSX import, XLSX/DOCX/PPTX export')
