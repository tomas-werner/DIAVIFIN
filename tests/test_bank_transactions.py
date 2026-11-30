"""Bank controls exercised through real FastAPI/SQLite workspace transactions."""
import copy,os,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'}
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'bank.sqlite3')
    adminid=c.create_account('bank-admin','Admin','Synthetic-test-1!',True)
    eid=c.create_account('bank-editor','Editor','Synthetic-test-2!')
    admin=TestClient(app);editor=TestClient(app)
    for t,login,pw in [(admin,'bank-admin','Synthetic-test-1!'),(editor,'bank-editor','Synthetic-test-2!')]:t.post('/api/collab/login',headers=H,json={'login':login,'password':pw}).raise_for_status()
    res=admin.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic banking'});res.raise_for_status();wid=res.json()['id'];url='/api/collab/workspaces/'+wid
    admin.put('/api/collab/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':eid,'role':'editor'}).raise_for_status()
    def rr(id,v,permanent=False):return row(id,v,'co','' if permanent else 'fy')
    s=c.empty_state();s['rows']={'core.company':[row('co',{'code':'C','legal_name':'Synthetic','currency_code':'MAD'})],
      'core.fiscal_year':[rr('fy',{'label':'2025','start_date':'2025-01-01','end_date':'2025-12-31'},True)],
      'accounting.account':[rr('account',{'code':'51410000','name':'Bank'},True),rr('wrong',{'code':'51420000','name':'Other'},True)],
      'treasury.bank_account':[rr('bank',{'code':'B','currency_code':'MAD','account_id':'account'},True)],
      'treasury.bank_statement':[rr('s',{'bank_account_id':'bank','start_date':'2025-02-01','end_date':'2025-02-28','opening_balance':'1000','closing_balance':'950'})],
      'accounting.journal_entry':[rr('e',{'accounting_date':'2025-02-05'})],
      'accounting.journal_line':[rr('j',{'entry_id':'e','account_id':'account','debit':'0','credit':'50'}),rr('j2',{'entry_id':'e','account_id':'account','debit':'0','credit':'50'}),rr('jbad',{'entry_id':'e','account_id':'wrong','debit':'0','credit':'50'}),rr('jopposite',{'entry_id':'e','account_id':'account','debit':'50','credit':'0'})]}
    r=editor.put(url,headers=H,json={'revision':0,'state':s});assert r.status_code==200,r.text
    def change(code,r,rev=None):return {'form_code':code,'record':r,'expected_revision':rev}
    def patch(t,rev,changes,expected):
        res=t.patch(url+'/records',headers=H,json={'base_revision':rev,'changes':changes});assert res.status_code==expected,(res.status_code,res.text);return res.json()
    tx=rr('tx',{'statement_id':'s','line_number':'1','operation_date':'2025-02-05','original_label':'Cheque 000123','debit':'50','credit':'0','reported_balance':'950'})
    bad=copy.deepcopy(tx);bad['values']['credit']='1';patch(editor,1,[change('treasury.bank_transaction',bad)],422)
    bad=copy.deepcopy(tx);bad['values']['operation_date']='2025-03-01';patch(editor,1,[change('treasury.bank_transaction',bad)],422)
    patch(editor,1,[change('treasury.bank_transaction',tx)],200)
    dup=copy.deepcopy(tx);dup['id']='tx2';patch(admin,1,[change('treasury.bank_transaction',dup)],422)
    def rec(id,j,n):return rr(id,{'bank_transaction_id':'tx','journal_line_id':j,'matched_on':'2025-02-06','matched_amount_base':n,'method':'manual'})
    patch(editor,2,[change('treasury.reconciliation',rec('a','jbad','20'))],422)
    patch(editor,2,[change('treasury.reconciliation',rec('a','jopposite','20'))],422)
    patch(editor,2,[change('treasury.reconciliation',rec('a','j','30'))],200)
    patch(admin,2,[change('treasury.reconciliation',rec('b','j2','30'))],422)
    patch(admin,2,[change('treasury.reconciliation',rec('b','j2','20'))],200)
    assert editor.get(url).json()['revision']==4
    reduced=copy.deepcopy(tx);reduced['values']['debit']='40';patch(editor,4,[change('treasury.bank_transaction',reduced,2)],422)
    # Wrong closing balance prevents submission of the statement.
    stmt=copy.deepcopy(s['rows']['treasury.bank_statement'][0]);stmt['values']['closing_balance']='949';patch(editor,4,[change('treasury.bank_statement',stmt,1)],200)
    stmt['status']='submitted';patch(editor,5,[change('treasury.bank_statement',stmt,5)],422)
    stmt['status']='draft';stmt['values']['closing_balance']='950';patch(editor,5,[change('treasury.bank_statement',stmt,5)],200)
    stmt['status']='submitted';patch(editor,6,[change('treasury.bank_statement',stmt,6)],200)
    reduced=copy.deepcopy(tx);reduced['values']['original_label']='Changed';patch(editor,7,[change('treasury.bank_transaction',reduced,2)],422)
    assert editor.get(url).json()['revision']==7
    c._engine.dispose();c._engine=None
    print('PASS server bank validation, dates, duplicate row, account and sign, concurrent overallocations, partial matching, statement balance submission and parent lock')
