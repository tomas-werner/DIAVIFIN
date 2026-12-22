"""Synthetic monthly import -> approved budget -> Sage and manual actuals.
Isolated SQLite or explicitly selected empty loopback PostgreSQL test DB; no production data.
"""
import copy
import json
import os
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import H,row

# A coherent cumulative January Sage export with a separate purchase entry.
RAW = ('1111000000\t010127\tRAN\tR001\tCapital\t\t\t1000\t-1000\n'
       '5141000000\t010127\tRAN\tR001\tOpening bank\t\t1000\t\t1000\n'
       '6121000000\t150127\tBQ\tS001\tSynthetic purchase\t\t60\t\t60\n'
       '5141000000\t150127\tBQ\tS001\tSynthetic payment\t\t\t60\t940').encode('ascii')
FEB = RAW + ('\n6121000000\t150227\tBQ\tS002\tSynthetic purchase\t\t20\t\t80\n'
             '5141000000\t150227\tBQ\tS002\tSynthetic payment\t\t\t20\t920').encode('ascii')


def main(browser_check=None, incremental_check=False):
    with tempfile.TemporaryDirectory() as td:
        pg=os.getenv('DIAVIFIN_TEST_DATABASE_URL')
        if pg:
            from sqlalchemy import create_engine, inspect
            from backend.pg_recipe_url import recipe_url
            u=recipe_url(pg)
            if (os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or
                u.host!='127.0.0.1' or u.database!=('diavifin_test_sage_incremental' if incremental_check else 'diavifin_test_actual_allocation')):
                raise RuntimeError('Dedicated disposable loopback PostgreSQL database required.')
            probe=create_engine(u)
            try:
                with probe.connect() as conn:
                    if inspect(conn).get_table_names(schema='public'):
                        raise RuntimeError('PostgreSQL test database must be empty.')
            finally:
                probe.dispose()
        os.environ['DIAVIFIN_RECIPE_NO_DOTENV']='1'
        os.environ['DIAVIFIN_DATABASE_URL']=pg or 'sqlite:///'+str(Path(td)/'isolated.sqlite3')
        check_backend='postgresql' if pg else 'sqlite'
        if c.engine().dialect.name!=check_backend:
            raise RuntimeError('Unexpected database backend.')
        clients={};checks=[]
        pw='Synthetic-postbudget-1!'
        for name in ('admin','editor','reviewer','director','viewer','outside'):
            uid=c.create_account('postbudget-'+name,name,pw,name=='admin')
            client=TestClient(app)
            client.post('/api/collab/login',headers=H,json={'login':'postbudget-'+name,'password':pw}).raise_for_status()
            clients[name]=(uid,client)
        a,e,r,d,v,o=[clients[n][1] for n in ('admin','editor','reviewer','director','viewer','outside')]
        res=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic budget actual'});res.raise_for_status();wid=res.json()['id']
        url='/api/collab/workspaces/'+wid;adm='/api/collab/admin/workspaces/'+wid
        for name in ('editor','reviewer','director','viewer'):
            role='reviewer' if name=='director' else name
            a.put(adm+'/members',headers=H,json={'user_id':clients[name][0],'role':role}).raise_for_status()
        def rr(id,values,year=''):return row(id,values,'co',year)
        state=c.empty_state();state['rows']={
            'core.company':[row('co',dict(code='SYN',legal_name='Synthetic',currency_code='MAD',country_code='MA',accounting_standard='CGNC'))],
            'core.fiscal_year':[rr('fy',dict(label='2027',start_date='2027-01-01',end_date='2027-12-31'))],
            'core.period':[rr('jan',dict(fiscal_year_id='fy',period_type='month',label='Jan',start_date='2027-01-01',end_date='2027-01-31'),'fy'),
                           rr('feb',dict(fiscal_year_id='fy',period_type='month',label='Feb',start_date='2027-02-01',end_date='2027-02-28'),'fy'),
                           rr('ytd',dict(fiscal_year_id='fy',period_type='custom',label='Cumulative',start_date='2027-01-01',end_date='2027-02-28'),'fy')],
            'core.project':[rr('project',dict(code='P1',name='Synthetic project',start_date='2027-01-01',end_date='2027-12-31',status='planned'))],
            'core.cost_center':[rr('center',dict(code='C01',name='Synthetic center',active=True)),rr('center2',dict(code='C02',name='Synthetic second center',active=True)),rr('inactive',dict(code='INACTIVE',name='Inactive center',active=False))],
            'accounting.account':[rr('cost',dict(code='6121000000',name='Synthetic cost',account_class='6',nature='expense',active=True)),
                                  rr('bank',dict(code='5141000000',name='Synthetic bank',account_class='5',nature='asset',active=True)),
                                  rr('cap',dict(code='1111000000',name='Synthetic capital',account_class='1',nature='equity',active=True))],
            'accounting.journal':[rr('bq',dict(code='BQ',name='Synthetic bank',journal_type='bank')),rr('od',dict(code='OD',name='Synthetic journal',journal_type='general'))],
            'planning.scenario':[rr('sc',dict(code='B',label='Synthetic budget',revision=1,scenario_type='base',start_date='2027-01-01',end_date='2027-02-28'),'fy')]}
        a.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status()
        a.put(adm+'/workflow-policy',headers=H,json=dict(expected_version=0,rules={'planning.scenario':dict(reviewers=[clients['reviewer'][0]],approvers=[clients['director'][0]],distinct=True)},reason='Synthetic distinct budget approval')).raise_for_status()
        def current():return a.get(url).json()
        def rev():return current()['revision']
        def request(who,path,body,status=200,method='post'):
            res=getattr(who,method)(url+path,headers=H,json=body)
            assert res.status_code==status,(path,res.status_code,res.text[:1000])
            return res.json()
        def check(name,predicate):
            assert predicate,name
            checks.append(name)
        def frozen():
            rows=current()['state']['rows']
            return copy.deepcopy({k:rows[k] for k in ('planning.scenario','planning.budget_line')})
        def receipt():return request(v,'/budget-approval/receipt',dict(revision=rev(),scenario_id='sc'))
        def report(who=v,period='jan',status=200):return request(who,'/analytic-budget/report',dict(revision=rev(),scenario_id='sc',period_id=period,budget_scope='approved',plan_type='budget'),status)
        def selected(rep):return next(z for z in rep['rows'] if z['project_id']=='project' and z['cost_center_id']=='center')
        def amount(row,key):return Decimal(row[key]) if row[key] is not None else None
        def transition(who,action):
            q=dict(revision=rev(),scenario_id='sc');p=request(who,'/budget-approval/preview',q)
            return request(who,'/budget-approval/action',dict(q,digest=p['digest'],action=action))
        q=dict(revision=rev(),scenario_id='sc',plan_type='budget',lines=[
            dict(month=month,account_code='6121000000',project_code='P1',cost_center_code='C01',debit=cost,credit='0',justification='Synthetic budget')
            for month,cost in [('2027-01','100.01'),('2027-02','0')]])
        p=request(e,'/budget-builder/monthly-preview',q)
        check('exact_monthly_preview',p['can_create'] and p['net_total']=='100.01')
        saved=request(e,'/budget-builder/monthly-create-drafts',dict(q,digest=p['digest']))
        check('two_native_budget_drafts',saved['created_count']==2 and saved['status']=='draft')
        # Authorized monthly matrix, typed exports and stale / cross-company refusal.
        from io import BytesIO, StringIO
        from zipfile import ZipFile
        from csv import DictReader
        from openpyxl import load_workbook
        from backend.modules.budgeting.application import monthly_coverage
        sample = dict(period_id='jan',account_id='a',plan_type='budget',amount='-10.0001')
        partial = monthly_coverage.build([('jan','2027-01'),('feb','2027-02')],
            [dict(values=sample),dict(values=dict(sample,project_id='p',amount='0'))],
            {'a':dict(code='7121000000'), 'p':dict(code='P')})
        assert partial['incomplete_rows']==2 and partial['explicit_zeros']==1
        assert partial['rows'][0]['amounts']==['-10.0001',None]
        assert partial['rows'][1]['amounts']==['0.00',None] and partial['missing_cells']==2
        selection = dict(revision=rev(),scenario_id='sc')
        preview = request(v,'/budget-approval/preview',selection)
        grid = preview['monthly_coverage']
        assert grid['months']==['2027-01','2027-02'] and grid['rows'][0]['amounts']==['100.01','0.00']
        assert grid['explicit_zeros']==1 and grid['missing_cells']==0 and not grid['coverage_certified']
        export = dict(selection,format='xlsx',digest=preview['digest'])
        path = url+'/budget-approval/export'
        assert o.post(path,headers=H,json=export).status_code==404
        assert v.post(path,headers=H,json=dict(export,digest='0'*64)).status_code==409
        workbook = v.post(path,headers=H,json=export)
        assert workbook.status_code==200 and workbook.headers['cache-control']=='no-store'
        book = load_workbook(BytesIO(workbook.content))
        headers,values = tuple(book['Calendar'].values)
        line = dict(zip(headers,values))
        assert line['account_code']=='6121000000' and line['m_2027_01_exact']=='100.01'
        assert line['m_2027_02']==0 and line['entered_total_exact']=='100.01' and line['missing']==0
        with ZipFile(BytesIO(v.post(path,headers=H,json=dict(export,format='csv')).content)) as archive:
            text = archive.read('Calendar.csv').decode('utf-8-sig')
            csv_rows = list(DictReader(StringIO(text),delimiter=';'))
            assert csv_rows==[{k:str(line[k]) if not k.startswith('m_') and k!='entered_total' else line[k+'_exact']
                              for k in csv_rows[0]}]
        assert rev()==selection['revision']
        for who,action in ((e,'submit'),(r,'review'),(d,'approve')):transition(who,action)
        assert v.post(path,headers=H,json=export).status_code==409
        original=frozen();proof=receipt()
        check('three_distinct_budget_actors',len({x['actor_id'] for x in proof['timeline']})==3 and proof['historical_approval_recorded'])
        check('no_realised_before_posting',selected(report())['actual'] is None)
        # Approved budget cannot receive new monthly drafts or edited amounts.
        request(e,'/budget-builder/monthly-preview',dict(q,revision=rev()),422)
        bad=current();bad['state']['rows']['planning.budget_line'][0]['values']['amount']='999'
        res=a.put(url,headers=H,json={'revision':bad['revision'],'state':bad['state']})
        check('approved_budget_locked',res.status_code in (409,422) and frozen()==original)
        def source(action,raw=RAW,period='jan',extra=None,who=e):
            return who.post(url+'/sage-intake/'+action,headers=H,files={'file':('synthetic.txt',raw,'text/plain')},data={'period_id':period,'encoding':'utf8','opening_code':'RAN',**(extra or {})})
        def import_args(p):
            return dict(revision=p['summary']['workspace_revision'],preview_id=p['summary']['preview_id'],confirm_coverage='true',confirm_opening='true',detailed='true',confirm_groups='true',provisional='false')
        res=source('preview');res.raise_for_status();p=res.json()
        check('sage_after_budget_approved',p['distribution']['eligible'] and p['distribution']['entries']==2)
        res=source('commit',extra=import_args(p),who=v)
        check('viewer_cannot_import',res.status_code==403)
        res=source('commit',extra=import_args(p));res.raise_for_status();imp=res.json()
        check('sage_creates_drafts_only',imp['journal_entries']==2 and imp['journal_lines']==4 and selected(report())['actual'] is None)
        # Read-only incremental comparison against the exact sealed original.
        def delta(raw=FEB,previous=RAW,who=e,status=200,confirm=True,revision=None,period='ytd'):
            res=who.post(url+'/sage-intake/incremental-preview',headers=H,
                files={'previous':('old.txt',previous,'text/plain'),'current':('new.txt',raw,'text/plain')},
                data=dict(parent_batch_id=imp['batch_id'],period_id=period,revision=rev() if revision is None else revision,encoding='utf8',opening_code='RAN',confirm_groups=str(confirm).lower()))
            assert res.status_code==status,(res.status_code,res.text[:1000])
            return res.json()
        before=current();delta(status=422);check('increment_refuses_unposted_parent',current()==before)
        # Original import provenance prohibits editing the imported lines even in draft.
        raw=current();imported=raw['state']['rows']['accounting.journal_entry'];purchase=next(z for z in imported if z['values']['piece_reference']=='S001')
        lines=[z for z in raw['state']['rows']['accounting.journal_line'] if z['values']['entry_id']==purchase['id']]
        check('sage_axes_unassigned',all(not z['values'].get('project_id') and not z['values'].get('cost_center_id') for z in lines))
        bad=copy.deepcopy(raw);line=next(z for z in bad['state']['rows']['accounting.journal_line'] if z['values']['entry_id']==purchase['id'] and z['values']['account_id']=='cost');line['values'].update(project_id='project',cost_center_id='center')
        res=a.put(url,headers=H,json={'revision':bad['revision'],'state':bad['state']})
        check('import_provenance_no_silent_edit',res.status_code in (403,409,422) and current()==raw)
        def approve(eid):
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):request(who,'/accounting-ledger/entries/'+eid+'/action',dict(revision=rev(),action=action))
        for item in imported:approve(item['id'])
        z=report();unassigned=next(x for x in z['rows'] if x['state']=='actual_only')
        check('approved_sage_actual_separate',amount(unassigned,'actual')==60 and selected(z)['actual'] is None and not unassigned['project_id'])
        check('sage_receipt_preserved',v.get(url+'/sage-intake/receipts/'+imp['batch_id']).json()['matches_original'])
        check('budget_receipt_after_sage',receipt()==proof and frozen()==original)
        # Re-exported cumulative file: old source proof and complete groups.
        before=current();dr=delta()
        check('increment_unchanged_two_new_one',dr['counts']==dict(unchanged=2,changed=0,removed=0,late=0,new=1))
        check('increment_exact_new_amount',dr['new_debit']=='20.0000' and dr['new_credit']=='20.0000' and dr['additive_candidate'] and dr['can_commit'])
        check('increment_preview_read_only',current()==before and delta()==dr)
        rematched = FEB.replace(b'Synthetic payment\t\t\t60', b'Synthetic payment\tA\t\t60')
        changed_code = delta(raw=rematched)
        check('increment_matching_change_isolated',
              len(changed_code['changed']) == 1 and changed_code['changed'][0]['matching_only']
              and changed_code['changed'][0]['piece'] == 'S001'
              and 'CHANGED_GROUPS' in changed_code['blockers'] and not changed_code['can_commit'])
        other_change = delta(raw=rematched.replace(b'Synthetic payment', b'Other payment', 1))
        check('increment_distinct_change_not_matching', not other_change['changed'][0].get('matching_only'))
        if incremental_check:
            def commit_delta(digest,who=e,revision=None,confirm=True,raw=FEB):
                return who.post(url+'/sage-intake/incremental-commit',headers=H,files={'previous':('old.txt',RAW,'text/plain'),'current':('new.txt',raw,'text/plain')},data=dict(parent_batch_id=imp['batch_id'],period_id='ytd',revision=rev() if revision is None else revision,preview_digest=digest,encoding='utf8',opening_code='RAN',confirm_groups=str(confirm).lower(),confirm_coverage='true',confirm_opening='true'))
            check('increment_matching_change_refused',commit_delta(changed_code['digest'], raw=rematched).status_code==409 and current()==before)
            check('increment_wrong_digest_atomic',commit_delta('0'*64).status_code==409 and current()==before)
            check('increment_viewer_cannot_commit',commit_delta(dr['digest'],who=v).status_code==403 and current()==before)
            check('increment_requires_attestation',commit_delta(dr['digest'],confirm=False).status_code==422 and current()==before)
            saved_delta=commit_delta(dr['digest']);saved_delta.raise_for_status();out=saved_delta.json()
            check('increment_only_new_drafts',out['journal_entries']==1 and out['journal_lines']==2 and out['inherited_entries']==2 and not out['official_posting'])
            newstate=current();entries=newstate['state']['rows']['accounting.journal_entry'];new_entry=next(x for x in entries if x['values']['piece_reference']=='S002')
            check('increment_monthly_period',new_entry['values']['period_id']=='feb' and new_entry['status']=='draft')
            check('increment_previous_entries_frozen',all(x in entries for x in before['state']['rows']['accounting.journal_entry']))
            check('increment_budget_frozen',frozen()==original and receipt()==proof)
            check('increment_replay_refused',commit_delta(dr['digest'],revision=before['revision']).status_code==409 and current()==newstate)
            check('increment_cumulative_receipt',v.get(url+'/sage-intake/receipts/'+out['batch_id']).json()['matches_original'])
            check('increment_receipt_review_counts',v.get(url+'/sage-intake/receipts/'+out['batch_id']).json()['receipt']['review_at_import']['review_lines']==0)
            approve(new_entry['id']);check('increment_posted_only_after_approval',any(x['actual']=='20.0000' for x in report(period='feb')['rows'] if x['actual'] is not None) or any(Decimal(x['actual'])==20 for x in report(period='feb')['rows'] if x['actual'] is not None))
            print('PASS incremental commit: draft, immutable history, replay refusal, approved actual')
            c._engine.dispose();c._engine=None
            return
        if browser_check is not None:
            bid=browser_check(e,v,url,wid,imp,dr)
            entries=current()['state']['rows']['accounting.journal_entry']
            check('increment_browser_only_one_new_draft',len(entries)==len(before['state']['rows']['accounting.journal_entry'])+1 and any(x['values']['piece_reference']=='S002' and x['status']=='draft' for x in entries))
            check('increment_browser_frozen_budget',frozen()==original and receipt()==proof)
            check('increment_browser_old_entries_preserved',all(x in entries for x in before['state']['rows']['accounting.journal_entry']))
            check('increment_browser_receipt',v.get(url+'/sage-intake/receipts/'+bid).json()['matches_original'])
            c._engine.dispose();c._engine=None
            return
        check('increment_group_attestation_required','GROUP_IDENTITY_NOT_ATTESTED' in delta(confirm=False)['blockers'])
        delta(previous=RAW+b'\n',status=409);checks.append('increment_wrong_original_hash')
        delta(revision=rev()-1,status=409);checks.append('increment_stale_revision')
        delta(who=v,status=403);checks.append('increment_viewer_refused')
        delta(who=o,status=404);checks.append('increment_outsider_refused')
        check('increment_same_file_no_new','NO_NEW_GROUPS' in delta(raw=RAW,period='jan')['blockers'])
        changed=FEB.replace(b'60\t\t60',b'61\t\t61').replace(b'\t60\t940',b'\t61\t939').replace(b'20\t\t80',b'20\t\t81').replace(b'\t20\t920',b'\t20\t919')
        ch=delta(raw=changed);check('increment_changed_group_blocked',ch['counts']['changed']==1 and 'CHANGED_GROUPS' in ch['blockers'] and not ch['additive_candidate'])
        removed=b'\n'.join(FEB.splitlines()[:2]+[FEB.splitlines()[-2].replace(b'20\t\t80',b'20\t\t20'),FEB.splitlines()[-1].replace(b'\t20\t920',b'\t20\t980')])
        rm=delta(raw=removed);check('increment_removed_group_blocked',rm['counts']['removed']==1 and 'REMOVED_GROUPS' in rm['blockers'])
        late=FEB.replace(b'150227',b'200127');lt=delta(raw=late);check('increment_late_group_blocked',lt['counts']['late']==1 and 'LATE_GROUPS' in lt['blockers'])
        delta(raw=FEB.replace(b'920',b'921'),status=422);checks.append('increment_running_balance_refusal')
        check('increment_all_refusals_read_only',current()==before)
        def manual(value,number='MAN1',period='jan',date='2027-01-20',credit=None):
            return dict(revision=rev(),year_id='fy',period_id=period,journal_id='od',accounting_date=date,entry_number=number,piece_reference=number,label='Synthetic independent operation',lines=[dict(account_id='cost',label='Cost',debit=value,credit='0',project_id='project',cost_center_id='center'),dict(account_id='bank',label='Bank',debit='0',credit=value if credit is None else credit)])
        before=current();res=e.post(url+'/accounting-ledger/entries',headers=H,json=manual('120.01',credit='120'))
        check('unbalanced_manual_rejected',res.status_code==422 and current()==before)
        ent=request(e,'/accounting-ledger/entries',manual('120.01'))
        check('manual_after_approval_draft_excluded',selected(report())['actual'] is None)
        approve(ent['id']);z=report();line=selected(z)
        check('overspend_allowed',amount(line,'budget')==Decimal('100.01') and amount(line,'actual')==Decimal('120.01') and amount(line,'delta')==20 and line['assessment']=='unfavorable')
        check('unassigned_not_implicitly_allocated',amount(next(x for x in z['rows'] if x['state']=='actual_only'),'actual')==60)
        check('budget_receipt_after_manual',receipt()==proof and frozen()==original)
        check('increment_manual_overlap_blocked','UNRECONCILED_EXISTING_ENTRIES' in delta()['blockers'])
        # Allocation overlays are read-only and use native report as baseline.
        raw=current();source_line=next(x for x in raw['state']['rows']['accounting.journal_line'] if x['values']['entry_id']==purchase['id'] and x['values']['account_id']=='cost')
        lid=source_line['id'];bank_lid=next(x['id'] for x in raw['state']['rows']['accounting.journal_line'] if x['values']['entry_id']==purchase['id'] and x['values']['account_id']=='bank')
        def split(amount='60',center='center',project='project',credit='0',justification='Synthetic cost allocation'):
            return dict(project_id=project,cost_center_id=center,debit=amount,credit=credit,justification=justification)
        aq=dict(revision=rev(),scenario_id='sc',period_id='jan',budget_scope='approved',plan_type='budget',assignments=[dict(line_id=lid,splits=[split()])])
        def ap(body=aq,who=e,status=200):return request(who,'/analytic-budget/allocation-preview',body,status)
        def with_splits(*splits):return dict(aq,assignments=[dict(line_id=lid,splits=list(splits))])
        def allocation_options(who=e,status=200,**changes):
            q={k:v for k,v in aq.items() if k!='assignments'}
            q.update(revision=rev());q.update(changes)
            return request(who,'/analytic-budget/allocation-options',q,status)
        options=allocation_options()
        check('allocation_options_eligible_only',options['total']==1 and [x['id'] for x in options['source_lines']]==[lid] and options['source_lines'][0]['debit']=='60.00' and {x['id'] for x in options['cost_centers']}=={'center','center2'})
        allocation_options(v,status=403);allocation_options(o,status=404);allocation_options(status=409,revision=rev()-1)
        check('allocation_options_pagination',allocation_options(offset=200)['source_lines']==[] and current()==raw)
        p=ap();target=next(x for x in p['rows'] if x['project_id']=='project' and x['cost_center_id']=='center')
        check('allocation_exact_projection',target['budget']=='100.01' and target['proposed_actual']=='180.01' and target['proposed_delta']=='80.00')
        check('allocation_debit_credit_conserved',p['before_debit']==p['after_debit']=='180.01' and p['before_credit']==p['after_credit']=='0.00' and p['amounts_conserved'])
        check('allocation_no_official_write',not p['persisted'] and not p['official_actual_modified'] and current()==raw and receipt()==proof)
        p2=ap(with_splits(split('25'),split('35','center2')))
        bycenter={x['cost_center_id']:x for x in p2['rows']};check('allocation_split_exact',bycenter['center']['proposed_actual']=='145.01' and bycenter['center2']['proposed_actual']=='35.00' and bycenter['center2']['budget'] is None)
        for name,body in [('under',with_splits(split('59.99'))),('over',with_splits(split('60.01'))),('duplicate_axis',with_splits(split('30'),split('30'))),('wrong_side',with_splits(split('0',credit='60'))),('unknown_axis',with_splits(split(center='missing'))),('inactive_axis',with_splits(split(center='inactive'))),('precision',with_splits(split('60.001'))),('blank_proof',with_splits(split(justification='  '))),('duplicate_source',dict(aq,assignments=aq['assignments']*2)),('bank_line',dict(aq,assignments=[dict(line_id=bank_lid,splits=[split('0',credit='60')])])),('wrong_period',dict(aq,period_id='feb'))]:
            ap(body,status=422);checks.append('allocation_reject_'+name)
        ap(dict(aq,revision=rev()-1),status=409);checks.append('allocation_stale_revision')
        ap(who=v,status=403);checks.append('allocation_viewer_refused')
        ap(who=o,status=404);checks.append('allocation_outsider_refused')
        check('allocation_all_refusals_read_only',current()==raw and amount(selected(report()),'actual')==Decimal('120.01') and receipt()==proof)

        # Dedicated server-owned allocation register: draft, submit, distinct
        # review and approval. The native journal and Sage evidence stay frozen.
        from backend.actual_allocation_store import FORM as allocation_form
        from sqlalchemy import select
        def journal_snapshot():
            rows=current()['state']['rows']
            return copy.deepcopy({k:rows[k] for k in ('accounting.journal_entry','accounting.journal_line','imports.batch','planning.scenario','planning.budget_line')})
        frozen_sources=journal_snapshot()
        def save_body():
            q=dict(with_splits(split('25'),split('35','center2')),revision=rev())
            p=ap(q)
            return dict(q,preview_digest=p['digest'])
        def store(q=None,who=e,status=200):return request(who,'/analytic-budget/allocation-save',q if q is not None else save_body(),status)
        def action(rec,act,who=e,status=200,revision=None):
            return request(who,'/analytic-budget/allocation-action',dict(revision=rev() if revision is None else revision,record_id=rec['id'],receipt_digest=rec['receipt_digest'],action=act),status)
        def load(rec,who=v,status=200):return request(who,'/analytic-budget/allocation-receipt',dict(revision=rev(),record_id=rec['id']),status)
        def overlay(who=v,typ='budget',status=200):return request(who,'/analytic-budget/allocation-report',dict(revision=rev(),scenario_id='sc',period_id='jan',budget_scope='approved',plan_type=typ),status)
        q=save_body();before=current()
        store(dict(q,preview_digest='0'*64),status=409);store(q,who=v,status=403);store(q,who=o,status=404)
        check('allocation_store_invalid_refusals_atomic',current()==before)
        acl=adm+'/members/'+clients['editor'][0]+'/write-policy'
        a.put(acl,headers=H,json={'restricted':True,'families':{'17':['create']},'special':[]}).raise_for_status()
        before=current();store(q,status=403);check('allocation_requires_import_authority',current()==before)
        a.put(acl,headers=H,json={'restricted':True,'families':{'17':['create']},'special':['imports']}).raise_for_status()
        saved=store(q)['receipt'];check('allocation_draft_persistent',saved['status']=='draft' and len(saved['timeline'])==1 and load(saved)==saved)
        action(saved,'submit',status=403);checks.append('allocation_explicit_submit_permission_required')
        a.put(acl,headers=H,json={'restricted':False}).raise_for_status()
        check('allocation_options_draft_reserved',allocation_options()['total']==0)
        check('draft_excluded_from_approved_overlay',overlay()['assigned_source_lines']==0 and overlay()['report']['rows']==report()['rows'])
        before=current();store(status=409);check('allocation_duplicate_source_refused',current()==before)
        forged=copy.deepcopy(before);forged['state']['rows'][allocation_form][0]['values']['author_id']='forged'
        res=a.put(url,headers=H,json={'revision':forged['revision'],'state':forged['state']})
        check('generic_allocation_edit_refused',res.status_code==403 and current()==before)
        forged=copy.deepcopy(before);forged['state']['rows'][allocation_form][0]['status']='submitted'
        res=a.put(url,headers=H,json={'revision':forged['revision'],'state':forged['state']})
        check('generic_allocation_transition_refused',res.status_code==403 and current()==before)
        action(saved,'review',r,status=409);action(saved,'submit',r,status=403);action(saved,'submit',e,status=409,revision=rev()-1)
        check('allocation_transition_refusals_atomic',current()==before)
        saved=action(saved,'submit')['receipt'];check('allocation_submitted',saved['status']=='submitted')
        saved=action(saved,'review',r)['receipt'];check('allocation_reviewed',saved['status']=='reviewed')
        action(saved,'approve',r,status=403);action(saved,'approve',e,status=403)
        saved=action(saved,'return',d)['receipt'];check('allocation_returned_without_edit',saved['status']=='draft' and saved['timeline'][-1]['action']=='draft')
        saved=action(saved,'cancel')['receipt'];check('allocation_cancel_preserves_receipt',saved['cancelled'] and load(saved)==saved and overlay()['assigned_source_lines']==0)
        saved2=store()['receipt'];check('cancelled_assignment_can_be_reprepared',saved2['id']!=saved['id'])
        saved2=action(saved2,'submit')['receipt'];saved2=action(saved2,'review',r)['receipt'];saved2=action(saved2,'approve',d)['receipt']
        check('allocation_distinct_three_actors',saved2['status']=='approved' and [x['action'] for x in saved2['timeline']]==['create','submitted','reviewed','approved'] and len({x['actor_id'] for x in saved2['timeline']})==3)
        rep=overlay();rows={x['cost_center_id']:x for x in rep['report']['rows']}
        check('approved_overlay_reconciles_exactly',rep['approved_receipts']==[saved2['id']] and rep['assigned_source_lines']==1 and rows['center']['proposed_actual']=='145.01' and rows['center2']['proposed_actual']=='35.00' and rep['report']['before_debit']==rep['report']['after_debit']=='180.01')
        check('approved_allocation_shared_across_plan_types',overlay(typ='forecast')['approved_receipts']==[saved2['id']])
        check('original_journal_and_budget_unchanged',journal_snapshot()==frozen_sources and receipt()==proof and amount(selected(report()),'actual')==Decimal('120.01'))
        before=current();store(status=409);action(saved2,'cancel',status=409);load(saved2,who=o,status=404);overlay(o,status=404)
        check('approved_allocation_immutable_and_scoped',current()==before)
        with c.engine().connect() as conn:
            evs=list(conn.execute(select(c.record_events.c.action).where(c.record_events.c.workspace_id==wid,c.record_events.c.record_id==saved2['id']).order_by(c.record_events.c.revision)).scalars())
            check('native_sql_event_history',evs==['create','submitted','reviewed','approved'])
        c._engine.dispose();c._engine=None
        check('allocation_survives_engine_reconnect',load(saved2)==saved2 and overlay()==rep and journal_snapshot()==frozen_sources)
        inv=request(v,'/analytic-budget/allocation-inventory',dict(revision=rev(),period_id='jan'))
        check('allocation_inventory_ui_permissions_viewer',inv['permitted_actions']==[] and inv['period_open'] and inv['actor_id']==clients['viewer'][0])
        editor_inv=request(e,'/analytic-budget/allocation-inventory',dict(revision=rev(),period_id='jan'))
        check('allocation_inventory_ui_permissions_editor',set(editor_inv['permitted_actions'])=={'create','submit','cancel'} and editor_inv['actor_id']==clients['editor'][0])
        check('allocation_inventory_includes_cancelled_history',len(inv['receipts'])==2 and sum(z['cancelled'] for z in inv['receipts'])==1 and sum(z['status']=='approved' for z in inv['receipts'])==1)

        # Separate, immutable withdrawal receipt; no modification to the source allocation.
        from backend.actual_allocation_store import WITHDRAWAL_FORM
        def withdraw(target,who=e,status=200,**changes):
            body=dict(revision=rev(),record_id=target['id'],receipt_digest=target['receipt_digest'],reason='Synthetic allocation correction')
            body.update(changes)
            return request(who,'/analytic-budget/allocation-withdrawal-save',body,status)
        old_allocation=saved2
        before=current()
        withdraw(old_allocation,who=v,status=403)
        withdraw(old_allocation,who=o,status=404)
        withdraw(old_allocation,status=409,receipt_digest='0'*64)
        withdraw(old_allocation,status=409,revision=rev()-1)
        withdraw(old_allocation,status=422,reason='  ')
        check('withdrawal_invalid_requests_atomic',current()==before)
        wd=withdraw(old_allocation)['receipt']
        check('withdrawal_draft_keeps_approved_overlay',wd['status']=='draft' and overlay()['approved_receipts']==[old_allocation['id']] and load(old_allocation)==old_allocation)
        before=current()
        withdraw(old_allocation,status=409);store(status=409)
        forged=copy.deepcopy(before);forged['state']['rows'][WITHDRAWAL_FORM][0]['values']['reason']='forged'
        res=a.put(url,headers=H,json={'revision':forged['revision'],'state':forged['state']})
        check('withdrawal_generic_edit_and_duplicate_refused',res.status_code==403 and current()==before)
        wd=action(wd,'submit')['receipt'];wd=action(wd,'review',r)['receipt']
        action(wd,'approve',r,status=403);action(wd,'approve',e,status=403)
        check('withdrawal_review_keeps_overlay',overlay()['approved_receipts']==[old_allocation['id']])
        wd=action(wd,'approve',d)['receipt']
        dropped=overlay()
        check('withdrawal_three_actors',wd['status']=='approved' and len({x['actor_id'] for x in wd['timeline']})==3)
        check('withdrawal_excludes_only_analytic_overlay',dropped['approved_receipts']==[] and dropped['withdrawn_receipts']==[old_allocation['id']] and dropped['report']['rows']==report()['rows'])
        check('withdrawal_preserves_all_original_sources',load(old_allocation)==old_allocation and journal_snapshot()==frozen_sources and receipt()==proof)
        action(wd,'cancel',status=409)
        check('allocation_options_released_after_withdrawal',[x['id'] for x in allocation_options()['source_lines']]==[lid])
        # Re-allocate the same source, now exclusively to the second cost centre.
        q=dict(with_splits(split('60','center2')),revision=rev())
        p=ap(q)
        saved2=store(dict(q,preview_digest=p['digest']))['receipt']
        saved2=action(saved2,'submit')['receipt'];saved2=action(saved2,'review',r)['receipt'];saved2=action(saved2,'approve',d)['receipt']
        rep=overlay();rows={x['cost_center_id']:x for x in rep['report']['rows']}
        check('replacement_only_active_receipt',rep['approved_receipts']==[saved2['id']] and rep['withdrawn_receipts']==[old_allocation['id']] and rep['assigned_source_lines']==1)
        check('replacement_exact_amounts_no_double_count',Decimal(rows['center']['proposed_actual'])==Decimal('120.01') and Decimal(rows['center2']['proposed_actual'])==Decimal('60') and rep['report']['before_debit']==rep['report']['after_debit']=='180.01')
        inv=request(v,'/analytic-budget/allocation-inventory',dict(revision=rev(),period_id='jan'))
        check('withdrawal_visible_in_inventory',any(x['id']==old_allocation['id'] and x['withdrawn'] for x in inv['receipts']) and inv['withdrawals'][0]==wd)
        check('replacement_preserves_budget_journal',journal_snapshot()==frozen_sources and receipt()==proof)

        from backend import allocation_migration as am
        preflight_path=url+'/allocation-migration-audit'
        before=current()
        def migration_audit(who=r,status=200):
            res=who.get(preflight_path,headers=H)
            assert res.status_code==status,(res.status_code,res.text[:1000])
            return res.json()
        m=migration_audit()
        check('allocation_migration_audit_verified',m['receipt_count']==4 and m['allocation_count']==3 and m['withdrawal_count']==1 and m['active_approved_receipts']==1 and m['current_valid_receipts']==1 and m['history_verified'] and m['target_rows_written']==0 and not m['production_authorized'])
        all_rows=before['state']['rows']
        expected_events=sum(x['version'] for f in (allocation_form,WITHDRAWAL_FORM) for x in all_rows[f])
        check('allocation_migration_audit_event_coverage',m['audit_events_verified']==expected_events and m['independent_revisions_verified']>0)
        unmapped=am.prepare(before['state'],'co',before['revision'],mapped=set(),ledger_lines=set())
        check('allocation_migration_missing_mapping_detected',unmapped['status']=='blocked_mapping' and unmapped['unmapped_active_receipts']==1)
        mapped=am.prepare(before['state'],'co',before['revision'],mapped=set(c.record_map(before['state'])),ledger_lines={lid})
        check('allocation_migration_complete_mapping_candidate',mapped['status']=='inventory_prepared' and mapped['unmapped_active_receipts']==0 and mapped['mapping_checked'] and not mapped['history_verified'])
        migration_audit(v,status=403);migration_audit(o,status=404)
        check('allocation_migration_audit_read_only',current()==before)
        projection_url=os.getenv('DIAVIFIN_ALLOCATION_PROJECTION_TEST_URL')
        if projection_url:
            from backend import allocation_projection as projection
            from sqlalchemy import text
            from sqlalchemy.exc import DBAPIError
            with c.engine().begin() as source_conn:
                c.serialize_workspace(source_conn,wid)
                bundle=projection.capture(source_conn,wid,before['state'],'co',before['revision'])
                proof_projection=projection.rehearse(source_conn,wid,before['state'],'co',before['revision'],projection_url)
            check('allocation_projection_exact_readback',proof_projection['exact_readback'] and proof_projection['post_commit_readback'] and proof_projection['receipt_count']==4 and proof_projection['active_debit']=='60.00' and proof_projection['active_credit']=='0.00' and not proof_projection['production_authorized'])
            target=projection.target_engine(projection_url)
            try:
                with target.begin() as conn:
                    projection.verify(conn,bundle)
                try:
                    with target.begin() as conn:
                        conn.execute(text('UPDATE allocation_projection.receipt SET source_status=source_status'))
                    raise AssertionError('Mutation accepted')
                except DBAPIError:pass
                try:
                    with target.begin() as conn:
                        conn.execute(text('TRUNCATE allocation_projection.event'))
                    raise AssertionError('Truncate accepted')
                except DBAPIError:pass
                with target.begin() as conn:
                    projection.verify(conn,bundle)
                check('allocation_projection_immutable',current()==before)
            finally:target.dispose()

        normalized_url=os.getenv('DIAVIFIN_ALLOCATION_NORMALIZED_TEST_URL')
        if normalized_url:
            from sqlalchemy import create_engine, text
            from sqlalchemy.engine import make_url
            from backend import unified_projection, unified_read, normalized_allocation_links as links
            target_url=make_url(normalized_url)
            assert pg and target_url.drivername=='postgresql+psycopg' and target_url.host=='127.0.0.1' and target_url.database=='diavifin_test_allocation_normalized' and not target_url.query
            result=unified_projection.apply_synthetic(before['state'],wid,before['revision'],target_url)
            link_proof=result['report']['allocation_link_readback']
            check('allocation_normalized_links_verified',link_proof['status']=='verified_candidate' and link_proof['active_receipts']==1 and link_proof['links_verified']==1 and link_proof['active_debit']=='60.00' and link_proof['active_credit']=='0.00' and not link_proof['production_authorized'])
            target=create_engine(target_url,hide_parameters=True)
            try:
                with target.begin() as conn:
                    conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                    readback=unified_read.read_verified(conn,before['state'],wid,before['revision'],journal_limit=2)
                    check('allocation_normalized_postcommit_readback',readback['evidence']['allocation_links']==link_proof and not readback['official_posting'])
                with target.begin() as conn:
                    company=conn.execute(text('SELECT company_id FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),dict(w=wid)).scalar_one()
                    savepoint=conn.begin_nested()
                    try:
                        conn.execute(text("DELETE FROM pilot_bridge.source_map WHERE workspace_id=:w AND source_id='center2'"),dict(w=wid))
                        missing=links.verify(conn,before['state'],wid,before['revision'],company,'co')
                        check('allocation_normalized_missing_axis_blocked',missing['status']=='blocked_mapping' and missing['links_verified']==0)
                    finally:savepoint.rollback()
                    savepoint=conn.begin_nested()
                    try:
                        conn.execute(text("UPDATE pilot_bridge.source_map SET row_sha256=:bad WHERE workspace_id=:w AND source_id='center2'"),dict(w=wid,bad='0'*64))
                        try:links.verify(conn,before['state'],wid,before['revision'],company,'co');raise AssertionError('Invalid reference proof accepted')
                        except ValueError as exc:assert 'reference proof mismatch' in str(exc)
                    finally:savepoint.rollback()
                    check('allocation_normalized_mapping_integrity',links.verify(conn,before['state'],wid,before['revision'],company,'co')==link_proof)
                    check('allocation_normalized_no_official_posting',conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0)
            finally:target.dispose()
            from backend import normalized_allocation_candidates as candidates
            from sqlalchemy.exc import DBAPIError
            from unittest.mock import patch
            with c.engine().begin() as source_conn:
                c.serialize_workspace(source_conn,wid)
                # Prove the entire candidate publication rolls back on a failed readback.
                with patch.object(candidates,'verify',side_effect=ValueError('Synthetic candidate rollback')):
                    try:candidates.rehearse(source_conn,before['state'],wid,before['revision'],'co',target_url);raise AssertionError('Expected rollback')
                    except ValueError as exc:assert 'Synthetic candidate rollback' in str(exc)
                target=create_engine(target_url,hide_parameters=True)
                try:
                    with target.begin() as conn:
                        check('allocation_candidate_atomic_rollback',all(conn.execute(text('SELECT count(*) FROM allocation_candidate.'+t)).scalar_one()==0 for t in candidates.TABLES))
                finally:target.dispose()
                candidate=candidates.rehearse(source_conn,before['state'],wid,before['revision'],'co',target_url)
                check('allocation_candidate_exact_readback',candidate['receipt_count']==1 and candidate['line_count']==1 and candidate['active_debit']=='60.00' and candidate['active_credit']=='0.00' and candidate['post_commit_readback'] and candidate['validation_status']=='draft' and not candidate['approvals_transferred'])
                try:candidates.rehearse(source_conn,before['state'],wid,before['revision'],'co',target_url);raise AssertionError('Duplicate publication accepted')
                except DBAPIError:pass
            target=create_engine(target_url,hide_parameters=True)
            try:
                for statement in ("UPDATE allocation_candidate.receipt SET validation_status='approved'","TRUNCATE allocation_candidate.line"):
                    try:
                        with target.begin() as conn:conn.execute(text(statement))
                        raise AssertionError('Candidate mutation accepted')
                    except DBAPIError:pass
                with target.begin() as conn:
                    check('allocation_candidate_draft_only',conn.execute(text("SELECT count(*) FROM allocation_candidate.receipt WHERE validation_status='draft'")).scalar_one()==1)
                    check('allocation_candidate_no_official_posting',conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0)
            finally:target.dispose()
            check('allocation_normalized_source_unchanged',current()==before)

        check('explicit_zero_distinct_from_absent',amount(selected(report(period='feb')),'budget')==0 and selected(report(period='feb'))['actual'] is None)
        # A later cumulative Sage file cannot be appended over an already covered period.
        res=source('preview');res.raise_for_status();dup=res.json()
        check('same_sage_file_duplicate_blocked',not dup['distribution']['eligible'] and 'DUPLICATE_JOURNAL' in {x['code'] for x in dup['distribution']['issues']})
        res=source('preview',FEB,'ytd');res.raise_for_status();overlap=res.json()
        check('new_cumulative_file_overlap_blocked',overlap['summary']['eligible'] and not overlap['distribution']['eligible'] and 'OVERLAPPING_JOURNAL' in {x['code'] for x in overlap['distribution']['issues']})
        before=current();res=source('commit',FEB,'ytd',import_args(overlap))
        check('overlapping_import_atomic_refusal',res.status_code==422 and current()==before)
        report(o,status=404);checks.append('outsider_no_comparison')
        # Closing a distinct month blocks new accounting movements but not historic proof.
        raw=current();st=raw['state'];next(x for x in st['rows']['core.period'] if x['id']=='feb')['values']['closed']=True
        a.put(url,headers=H,json={'revision':raw['revision'],'state':st}).raise_for_status()
        before=current();res=e.post(url+'/accounting-ledger/entries',headers=H,json=manual('1',number='MAN2',period='feb',date='2027-02-15'))
        check('closed_period_refuses_new_actual',res.status_code==422 and current()==before)
        check('increment_closed_period_blocked','PERIOD_UNAVAILABLE' in delta()['blockers'])
        check('historical_budget_after_close',receipt()==proof and frozen()==original)

        from sqlalchemy import delete
        if not pg:
            # Actual SQLite backup and restoration into a new isolated DB: re-login,
            # verify the allocation proof, then reject a missing early audit event.
            from backend.backup import backup
            from backend.restore_copy import restore_copy
            root=Path(td);backup(root/'isolated.sqlite3',root/'allocation-backup.sqlite3')
            restore_copy(root/'allocation-backup.sqlite3',root/'allocation-restored.sqlite3')
            c._engine.dispose();c._engine=None;os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(root/'allocation-restored.sqlite3')
            for name,(uid,client) in clients.items():
                client.post('/api/collab/login',headers=H,json={'login':'postbudget-'+name,'password':pw}).raise_for_status()
            check('allocation_receipt_restored_from_backup',load(saved2)==saved2 and overlay()['approved_receipts']==[saved2['id']] and receipt()==proof)
        else:
            # PostgreSQL keeps its own storage; do not call SQLite backup tools.
            check('allocation_postgresql_persistent_proof',load(saved2)==saved2 and overlay()['approved_receipts']==[saved2['id']] and receipt()==proof)
        # A reversal must never cause the existing allocation to be silently
        # re-applied to the new source. Native ledger remains authoritative.
        reversal=request(e,'/accounting-ledger/entries/'+purchase['id']+'/reverse',dict(revision=rev(),year_id='fy',period_id='jan',journal_id='od',accounting_date='2027-01-25',entry_number='REV1',piece_reference='REV1',label='Synthetic correction'))
        approve(reversal['id'])
        overlay(status=409)
        check('allocation_stale_after_reversal_refused',load(saved2)==saved2 and receipt()==proof and amount(selected(report()),'actual')==Decimal('120.01'))
        check('allocation_migration_stale_blocker',migration_audit()['status']=='blocked_source' and migration_audit()['stale_active_receipts']==1)
        # The stale receipt can itself be withdrawn without reallocating a reversed line.
        stale_wd=withdraw(saved2)['receipt']
        stale_wd=action(stale_wd,'submit')['receipt'];stale_wd=action(stale_wd,'review',r)['receipt'];stale_wd=action(stale_wd,'approve',d)['receipt']
        fixed=overlay()
        check('stale_overlay_recovered_by_approved_withdrawal',fixed['approved_receipts']==[] and set(fixed['withdrawn_receipts'])=={old_allocation['id'],saved2['id']} and fixed['report']['rows']==report()['rows'])
        ap(dict(aq,revision=rev()),status=422)
        check('reversed_source_cannot_be_reallocated',receipt()==proof)
        m=migration_audit();check('allocation_migration_retired_history_preserved',m['receipt_count']==5 and m['active_approved_receipts']==0 and m['history_verified'])
        with c.engine().begin() as conn:
            conn.execute(delete(c.record_events).where(c.record_events.c.workspace_id==wid,c.record_events.c.record_id==stale_wd['id'],c.record_events.c.action=='create'))
        overlay(status=503)
        check('withdrawal_missing_audit_event_refused',True)
        migration_audit(status=503);checks.append('allocation_migration_incomplete_history_refused')
        with c.engine().begin() as conn:
            conn.execute(delete(c.record_events).where(c.record_events.c.workspace_id==wid,c.record_events.c.record_id==saved2['id'],c.record_events.c.action=='create'))
        load(saved2,status=503)
        check('allocation_missing_early_audit_event_refused',True)
        print(json.dumps(dict(status='PASS',checks=len(checks),checks_detail=checks,example=dict(budget='100.01',allocated_actual='120.01',unallocated_actual='60.00',allocated_variance='20.00'),production_authorized=False,scope='synthetic isolated PostgreSQL pilot' if pg else 'synthetic local SQLite pilot',limitations=(['PostgreSQL native backup/restore not covered by this test'] if pg else [])+['cumulative detailed Sage import rejects overlapping journals','approved analytical overlay is separate from native ledger; normalized SQL target not activated']),ensure_ascii=False))
        c._engine.dispose();c._engine=None

if __name__=='__main__':main()
