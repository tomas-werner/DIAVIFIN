"""Browser against actual FastAPI in-process; does not execute a network or PG."""
import json,shutil,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from playwright.sync_api import sync_playwright
from tests.test_unified_projection_rc312 import setup
from tests.test_analytic_budget_rc321e import fixture
from tests.test_records import H,row
from backend import collaboration

def policy_workspace(admin):
    wid = admin.post('/api/collab/admin/workspaces', headers=H,
                     json={'label':'Codes fictifs'}).raise_for_status().json()['id']
    url='/api/collab/workspaces/'+wid
    state=collaboration.empty_state()
    state['rows']={'core.company':[row('co',dict(code='POLICY51', legal_name='Codes fictifs',
                  currency_code='MAD', country_code='MA', accounting_standard='CGNC'))]}
    state['rows']['reference.exchange_rate']=[row('fx',dict(base_currency='EUR',quote_currency='MAD',
        rate='10',rate_date='2026-01-06',source_reference='Fictif confidentiel'))]
    admin.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status()
    rev=admin.get(url).raise_for_status().json()['revision']
    selection=dict(revision=rev,general_length=10,party_length=6,source_reference='Reference not for display')
    preview=admin.post(url+'/account-code-policy/preview',headers=H,json=selection).raise_for_status().json()
    admin.post(url+'/account-code-policy/activate',headers=H,
               json=dict(selection,confirm=True,preview_digest=preview['digest'])).raise_for_status()
    return wid

with tempfile.TemporaryDirectory() as td:
 a,e,o,wid,url,eid=setup(td,analytic=True)
 fixture(a,e,url)
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1360,'height':900});errors=[];page.on('pageerror',lambda x:errors.append(str(x)));actor=[a]
  def transport(path):
   r=actor[0].get(path);return {'status':r.status_code,'text':r.text}
  page.expose_function('transport',transport);html=a.get('/workspace/'+wid+'/normalized').text.replace("parts=location.pathname.split('/')",'parts='+json.dumps(['','workspace',wid,'normalized']));html=html.replace('<script>',"<script>window.fetch=async(path)=>{let r=await window.transport(path);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script><script>",1)
  page.set_content(html);page.locator('#unifiedRun').click();page.locator('#unifiedStatus:has-text("contrôle commun terminé")').wait_for(timeout=15000)
  for label in ('Statuts de tiers à conserver','Origines de règlements à conserver','Origines d’avoirs à conserver'):
   assert page.locator('#unifiedMetrics .metric').filter(has_text=label).locator('b').inner_text()=='0'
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
  assert 'Comptes tiers · chiffres' not in page.locator('#unifiedMetrics').inner_text()
  actor[0]=e;page.locator('#unifiedRun').click();page.locator('#unifiedStatus:has-text("réservé au contrôleur")').wait_for(timeout=10000);assert page.locator('#unifiedMetrics').inner_text()=='' and page.locator('#unifiedRows tr').count()==0
  # Second workspace with independently configured lengths, on a mobile viewport.
  actor[0]=a
  new_id=policy_workspace(a)
  other=browser.new_page(viewport={'width':390,'height':844})
  other.on('pageerror',lambda x:errors.append(str(x)))
  other.expose_function('transport',transport)
  other_html=a.get('/workspace/'+new_id+'/normalized').raise_for_status().text
  other_html=other_html.replace("parts=location.pathname.split('/')",'parts='+json.dumps(['','workspace',new_id,'normalized']))
  other.set_content(other_html.replace('<script>',"<script>window.fetch=async(path)=>{let r=await window.transport(path);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script><script>",1))
  other.locator('#unifiedRun').click()
  other.locator('#unifiedStatus:has-text("contrôle commun terminé")').wait_for(timeout=15000)
  for label,number in [('Comptes généraux · chiffres','10'),('Comptes tiers · chiffres','6'),
                       ('Rattachements supplémentaires','0')]:
      assert other.locator('#unifiedMetrics .metric').filter(has_text=label).locator('b').inner_text()==number
  assert 'Reference not for display' not in other.locator('body').inner_text()
  assert 'Bascule bloquée' in other.locator('#cutoverStatus').inner_text()
  assert other.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
  assert 'Fictif confidentiel' not in other.locator('body').inner_text()
  before=other.locator('#unifiedRows tr:visible').count()
  other.locator('#onlyGaps').check()
  visible=other.locator('#unifiedRows tr:visible')
  assert before>1 and visible.count()==1 and 'couple de devises' in visible.inner_text()
  other.locator('#onlyGaps').uncheck()
  assert visible.count()==before
  other.locator('#onlyGaps').check()
  actor[0]=o
  other.locator('#unifiedRun').click()
  other.locator('#unifiedMetrics .metric').first.wait_for(state='detached')
  assert other.locator('#unifiedRows tr').count()==0
  assert not other.locator('#onlyGaps').is_visible() and not other.locator('#onlyGaps').is_checked()
  assert not errors,errors;browser.close()
 print('PASS RC31.2 common diagnostic browser, actual API, mobile, clearing after denial')
