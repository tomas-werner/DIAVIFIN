"""Browser against actual FastAPI in-process; does not execute a network or PG."""
import json,shutil,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from playwright.sync_api import sync_playwright
from tests.test_unified_projection_rc312 import setup
from tests.test_analytic_budget_rc321e import fixture
with tempfile.TemporaryDirectory() as td:
 a,e,o,wid,url,eid=setup(td,analytic=True)
 fixture(a,e,url)
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1360,'height':900});errors=[];page.on('pageerror',lambda x:errors.append(str(x)));actor=[a]
  def transport(path):
   r=actor[0].get(path);return {'status':r.status_code,'text':r.text}
  page.expose_function('transport',transport);html=a.get('/workspace/'+wid+'/normalized').text.replace("parts=location.pathname.split('/')",'parts='+json.dumps(['','workspace',wid,'normalized']));html=html.replace('<script>',"<script>window.fetch=async(path)=>{let r=await window.transport(path);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script><script>",1)
  page.set_content(html);page.locator('#unifiedRun').click();page.locator('#unifiedStatus:has-text("contrôle commun terminé")').wait_for(timeout=15000)
  assert 'Axes analytiques' in page.locator('#unifiedMetrics').inner_text() and 'Affectations factures' in page.locator('#unifiedMetrics').inner_text()
  assert page.locator('#unifiedRows tr').count()>10
  assert 'Scénarios projetables' in page.locator('#unifiedMetrics').inner_text() and 'Lignes budget / forecast projetables' in page.locator('#unifiedMetrics').inner_text()
  assert page.locator('#unifiedMetrics .metric').filter(has_text='Lignes budget / forecast projetables').locator('b').inner_text()=='7'
  assert page.locator('#unifiedMetrics .metric').filter(has_text='Comparatifs à réconcilier').locator('b').inner_text()=='3'
  assert 'Immobilisations projetables' in page.locator('#unifiedMetrics').inner_text()
  assert 'reçus hors projection' in page.locator('#cutoverStatus').inner_text()
  assert 'Lots documentaires projetables' in page.locator('#unifiedMetrics').inner_text() and 'Erreurs import projetables' in page.locator('#unifiedMetrics').inner_text()
  assert 'Financements et échéanciers projetables' in page.locator('#unifiedMetrics').inner_text()
  assert 'Juridique, stratégie, risques, fiscalité et finance projetables' in page.locator('#unifiedMetrics').inner_text()
  assert 'Lignes analyse à préserver' in page.locator('#unifiedMetrics').inner_text()
  assert 'SHA-256 source :' in page.locator('#unifiedDigest').inner_text()
  assert 'Bascule bloquée' in page.locator('#cutoverStatus').inner_text() and 'PostgreSQL non validé' in page.locator('#cutoverStatus').inner_text()
  assert 'exercice de repli' in page.locator('#cutoverOperator').inner_text() and 'hors projection' in page.locator('#cutoverStatus').inner_text()
  page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
  actor[0]=e;page.locator('#unifiedRun').click();page.locator('#unifiedStatus:has-text("réservé au contrôleur")').wait_for(timeout=10000);assert page.locator('#unifiedMetrics').inner_text()=='' and page.locator('#unifiedRows tr').count()==0
  assert not errors,errors;browser.close()
 print('PASS RC31.2 common diagnostic browser, actual API, mobile, clearing after denial')
