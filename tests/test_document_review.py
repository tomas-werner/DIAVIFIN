from pathlib import Path
import sys, hashlib
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import pymupdf
from fastapi.testclient import TestClient
from backend.server import app
c=TestClient(app)
# Synthetic native text plus a ruled table; no MPI data.
doc=pymupdf.open();p=doc.new_page(width=595,height=842);p.insert_text((40,35),'Synthetic bank statement - document for tests only');p.insert_text((40,55),'Statement February 2025 - MAD')
xs=[40,120,320,410,500];ys=[90,120,150,180]
for x in xs:p.draw_line((x,ys[0]),(x,ys[-1]),color=(0,0,0))
for y in ys:p.draw_line((xs[0],y),(xs[-1],y),color=(0,0,0))
for i,row in enumerate([['Date','Libelle','Debit','Credit'],['01/02/2025','Client','0','200'],['02/02/2025','Cheque 000123','50','0']]):
    for j,txt in enumerate(row):p.insert_text((xs[j]+4,ys[i]+19),txt,fontsize=10)
data=doc.tobytes();doc.close()
r=c.post('/api/document-review',files={'file':('synthetic.pdf',data,'application/pdf')});assert r.status_code==200,r.text
v=r.json();assert v['sha256']==hashlib.sha256(data).hexdigest();assert v['pages'][0]['method']=='text';assert len(v['tables'])>=1,v;assert v['tables'][0]['rows'][1][1]=='Client',v['tables'];assert '000123' in v['text'];assert c.post('/api/document-review',files={'file':('x.pdf',data,'application/pdf')},data={'language':'bad'}).status_code==400
print('PASS PDF native table, text, SHA256 and language restriction')

# Synthetic raster: actual local OCR engine, no real data.
from PIL import Image,ImageDraw,ImageFont
from io import BytesIO
import shutil
if shutil.which('tesseract'):
    im=Image.new('RGB',(1000,350),'white');d=ImageDraw.Draw(im);font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',34)
    d.text((40,35),'Facture N 12345',fill='black',font=font);d.text((40,115),'Total TTC : 1200 MAD',fill='black',font=font);buf=BytesIO();im.save(buf,format='PNG');r=c.post('/api/document-review',files={'file':('synthetic.png',buf.getvalue(),'image/png')});assert r.status_code==200,r.text;v=r.json();assert v['pages'][0]['method']=='ocr' and '1200' in v['text'] and not v['tables'],v
    print('PASS local OCR on synthetic image; no invented scanned table')
