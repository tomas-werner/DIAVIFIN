"""Local tests of normalized chart import contract and calendar; no physical PostgreSQL."""
import copy
import json
from datetime import date
from pathlib import Path
import sys
from unittest.mock import patch
from sqlalchemy.engine import URL
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import normalized_chart_batch as m, normalized_accounting_setup as s

HEADER='code;name;nature;expected_side;parent_code\n'
RAW=(HEADER+'0123;Compte fictif;other;mixed;01\n01;Collectif fictif;other;mixed;\n').encode()
SCOPE=['127.0.0.1',5432,'diavifin_test_normalized_cloud4','test_user']
SOURCE='Document fictif de recette'
YEAR=dict(id=1,label='2024',start_date='2024-01-01',end_date='2024-12-31',closed=False)

def account(id,code,name,parent=None,active=False,version=1):
    return dict(id=id,code=code,name=name,account_class=code[0],parent_id=parent,nature='other',expected_side='mixed',active=active,validation_status='validated' if active else 'draft',row_version=version)

def period(id,start,end,kind='month',year=1,closed=False):
    return dict(id=id,fiscal_year_id=year,label=str(id),start_date=start,end_date=end,period_type=kind,closed=closed)


def main():
    refused=0
    def reject(f):
        nonlocal refused
        try:f()
        except (ValueError,TypeError):refused+=1;return
        raise AssertionError('Expected refusal')
    assert [r['code'] for r in m.parse_csv(RAW)]==['01','0123']
    assert m.parse_csv(b'\xef\xbb\xbf'+RAW)==m.parse_csv(RAW)
    for bad in (b'',b'\xff',b'x;y\n1;2',HEADER.encode(),RAW+b'01;Duplicate;other;mixed;\n',RAW+b'0777;Bad;other;mixed;99\n',RAW+b'0777;Bad;other;mixed;0777\n',RAW+b'01234;Bad;other;mixed;01235\n',RAW+b'77A;Bad;other;mixed;\n',RAW+b'4444;Bad;asset;invalid;\n',RAW+b'4444;Bad;invalid;debit;\n',RAW+b'4444;;asset;debit;\n',RAW+b'4444;Bad\x00name;asset;debit;\n',RAW+b'4444;Bad;asset;debit;extra;extra\n',b'x'*(m.MAX_INPUT+1), (HEADER+''.join(f'{1000+i};N;asset;debit;\n' for i in range(m.MAX_BATCH+1))).encode()):
        reject(lambda:m.parse_csv(bad))
    def plan(raw=RAW,inventory=None,scope=SCOPE,source=SOURCE):return m.preview_plan(raw,inventory or [],1,scope,source)
    p=plan();assert p['counts']=={'create':2,'match':0,'conflict':0} and p['eligible']
    assert plan()['preview_sha256']==p['preview_sha256']
    for kwargs in ({'scope':[*SCOPE[:-1],'other']},{'source':'Other proof'},{'raw':b'\xef\xbb\xbf'+RAW},{'inventory':[account(3,'9999','Other')]}):assert plan(**kwargs)['preview_sha256']!=p['preview_sha256']
    root=account(1,'01','Collectif fictif');child=account(2,'0123','Compte fictif',1)
    assert plan(inventory=[root])['counts']=={'create':1,'match':1,'conflict':0}
    assert plan(inventory=[child,root])['counts']=={'create':0,'match':2,'conflict':0}
    assert not plan(inventory=[child,root])['eligible']
    assert plan(inventory=[{**root,'name':'Divergent'}])['counts']['conflict']==2
    assert plan(inventory=[child])['counts']['conflict']==1
    assert plan(raw=(HEADER+'0777;Missing;other;mixed;07\n').encode())['counts']['conflict']==1
    assert plan(raw=(HEADER+'07;Short;other;mixed;\n').encode())['counts']['conflict']==1
    reject(lambda:plan(inventory=[root,root]));reject(lambda:plan(inventory=[root,{**child,'id':1}]))
    reject(lambda:plan(inventory=[{**root,'account_class':'9'}]));reject(lambda:plan(source=' '))
    q=m.coverage(YEAR,[period(1,'2024-01-01','2024-01-31'),period(2,'2024-01-20','2024-02-29',closed=True),period(3,'2024-03-02','2024-12-31'),period(4,'2024-01-01','2024-12-31','year')],'month')
    assert (q['year_days'],q['uncovered_days'],q['overlap_days'])==(366,1,12) and q['gaps']==[dict(start_date='2024-03-01',end_date='2024-03-01',days=1)]
    assert q['overlaps']==[dict(start_date='2024-01-20',end_date='2024-01-31',days=12)]
    assert m.coverage(YEAR,[period(4,'2024-01-01','2024-12-31','year')],'year')['exact_coverage']
    assert m.coverage(YEAR,[],'month')['uncovered_days']==366
    assert m.coverage(YEAR,[period(1,'2023-12-01','2025-01-01')],'month')['out_of_bounds_ids']==[1]
    assert not m.coverage(YEAR,[period(1,'2023-12-01','2025-01-01')],'month')['exact_coverage']
    reject(lambda:m.coverage(YEAR,[period(1,'2024-01-01','2024-01-31',year=2)],'month'))
    reject(lambda:m.coverage(YEAR,[period(1,'2024-01-01','2024-01-31')]*2,'month'))
    reject(lambda:m.coverage(YEAR,[],'unknown'))
    # Compare sweep-line to a direct per-day count over many overlapping intervals.
    import random
    rng=random.Random(222)
    for _ in range(80):
        a=date(2024,1,1).toordinal();b=date(2024,12,31).toordinal();intervals=[]
        for i in range(rng.randrange(15)):
            x,y=sorted([rng.randint(a-20,b+20),rng.randint(a-20,b+20)])
            intervals.append(period(i+1,date.fromordinal(x).isoformat(),date.fromordinal(y).isoformat()))
        q=m.coverage(YEAR,intervals,'month')
        counts=[sum(x['start_date']<=date.fromordinal(d).isoformat()<=x['end_date'] for x in intervals) for d in range(a,b+1)]
        assert q['uncovered_days']==counts.count(0) and q['overlap_days']==sum(v>1 for v in counts)
    # Simulate transaction boundary, immutable plan, readback and hidden conflicts.
    target=URL.create('postgresql+psycopg',username=SCOPE[3],password='fixture',host=SCOPE[0],port=SCOPE[1],database=SCOPE[2])
    class Result:
        def __init__(self,val):self.val=val
        def one(self):return self.val
        def scalar_one(self):return self.val
    class Conn:
        def __init__(self,initial=(),role=True,pilot=False,fail_at=0,wrong_readback=False):
            self.initial=copy.deepcopy(list(initial));self.rows=copy.deepcopy(self.initial);self.role=role;self.pilot=pilot;self.fail_at=fail_at;self.wrong_readback=wrong_readback;self.writes=0;self.committed=False
        def __enter__(self):return self
        def __exit__(self,typ,*a):
            self.committed=typ is None
            if typ:self.rows=self.initial
        def execute(self,q,args=None):
            q=str(q)
            if 'current_database()' in q:return Result((target.database,160000,target.username,target.username,self.role,False,False,False,False,False))
            if 'to_regclass' in q:return Result(self.pilot)
            if 'acctsetup_list' in q:
                rows=[r for r in self.rows if r['id']>args['after_id']]
                rows.sort(key=lambda x:x['id']);page=copy.deepcopy(rows[:args['limit']]);nxt=page[-1]['id'] if len(rows)>args['limit'] else None
                if self.wrong_readback and self.writes and page:page[-1]['name']='Changed after insert'
                return Result(dict(form_code=s.ACCOUNT,rows=page,next_after_id=nxt))
            if 'acctsetup_create' in q:
                self.writes+=1
                if self.writes==self.fail_at:raise ValueError('Simulated uniqueness conflict')
                d=json.loads(args['data']);r=account(max([x['id'] for x in self.rows]+[0])+1,d['code'],d['name'],d['parent_id']);self.rows.append(r)
                return Result(copy.deepcopy(r))
            return Result(None)
    class Engine:
        def __init__(self,c):self.c=c;self.disposed=False
        def begin(self):return self.c
        def dispose(self):self.disposed=True
    def execute(action,conn,**kw):
        e=Engine(conn)
        with patch.object(m.cloud_journal,'target_url',return_value=target),patch.object(m,'create_engine',return_value=e) as factory:
            try:return m.execute(action,1,raw=RAW,source_reference=SOURCE,**kw)
            finally:assert e.disposed and factory.call_args.kwargs['isolation_level']=='SERIALIZABLE'
    c=Conn();p=execute('preview',c);assert c.writes==0 and c.committed
    c=Conn();out=execute('commit',c,expected=p['preview_sha256']);assert c.committed and out['readback_verified'] and len(out['created'])==2 and c.rows[1]['parent_id']==c.rows[0]['id']
    for c,expected in [(Conn(),'0'*64),(Conn([account(8,'9999','Concurrent')]),p['preview_sha256']),(Conn(fail_at=2),p['preview_sha256']),(Conn(wrong_readback=True),p['preview_sha256']),(Conn(role=False),p['preview_sha256']),(Conn(pilot=True),p['preview_sha256'])]:
        reject(lambda:execute('commit',c,expected=expected));assert not c.committed and c.rows==c.initial
    inv=[account(i+1,str(1000+i),'Synthetic') for i in range(201)];c=Conn(inv);assert execute('preview',c)['visible_inventory_sha256']==m.digest(inv)
    print(f'PASS local: {refused} refusals, 80 randomized coverage comparisons, parent order, stable fingerprint, simulated atomic commit/rollback, pagination. No physical PostgreSQL.')

if __name__=='__main__':main()
