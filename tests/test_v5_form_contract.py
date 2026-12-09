"""RC02.2 offline contract and CSV evidence checks, no physical PostgreSQL."""
import csv, io, json, re, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools import v5_form_contract as m


def rows(c, corrected=False):
    out=[]
    for f in c['forms']:
        for x in f['fields']:
            out.append(dict(zip(m.HEADERS,[f['form_code'],x['key'],f['sql_form'],x['sql_field'],
              'missing' if f['seed_missing'] and not corrected else 'ok',
              'missing' if x['seed_missing'] and not corrected else 'ok','ok',
              'missing' if f['seed_missing'] and not corrected else 'ok',0,0])))
    return out


def read(c, data):
    stream=io.StringIO();w=csv.DictWriter(stream,fieldnames=m.HEADERS);w.writeheader();w.writerows(data);stream.seek(0)
    return m.reconcile(c,stream)


def main():
    c=m.build();s=c['summary'];assert (s['forms'],s['fields'],s['missing_forms'],s['missing_fields'])==(115,1645,8,52)
    assert (s['historical_http_read_forms'],s['explicit_service_forms'],s['draft_create_forms'])==(19,25,8)
    assert (s['historical_http_read_fields'],s['draft_create_fields'])==(146,27)
    assert {(x['form'],x['field'],x['property']) for x in c['known_frontend_divergences']}=={('workflow.task','assigned_to','readonly'),('workflow.task','status','required')}
    forms={f['form_code']:f for f in c['forms']}
    assert next(x for x in forms['local.collaborator']['fields'] if x['key']=='function')['sql_field']=='job_function'
    assert not any('create_draft' in s['actions'] for s in forms['core.period']['explicit_services'])
    assert not any('create_draft' in s['actions'] for s in forms['core.fiscal_year']['explicit_services'])
    assert all(x['expected_readonly'] for f in c['forms'] for x in f['fields'] if x['seed_missing'])
    assert all(not f['runtime_verified'] for f in c['forms'])
    baseline=read(c,rows(c));assert baseline['summary']['forms_missing']==8 and baseline['summary']['fields_missing']==52 and baseline['summary']['forms_without_reported_discrepancies']==106
    corrected=read(c,rows(c,True));assert corrected['summary']['forms_without_reported_discrepancies']==115 and not corrected['production_authorized'] and not corrected['physical_postgresql_verified']
    assert corrected['source']=='operator_supplied_unverified_csv'
    bad=rows(c,True);bad[0]['field_state']='readonly_mismatch';bad[0]['column_state']='type_mismatch'
    for r in bad:
        if r['form_code']==bad[0]['form_code']:r['extra_fields']=1
    report=read(c,bad);assert report['summary']['forms_without_reported_discrepancies']==114 and report['forms'][0]['extra_fields']==1
    rejected=0
    for change in (lambda r:r.pop(),lambda r:r.append(r[0].copy()),lambda r:r[0].update(sql_field='fake'),lambda r:r[0].update(field_state='pass'),lambda r:r[0].update(extra_fields=-1),lambda r:r[0].update(extra_forms=1),lambda r:r[0].update(definition_state='missing'),lambda r:r[0].update(extra_fields=1)):
        data=rows(c);change(data)
        try:read(c,data)
        except ValueError:rejected+=1
        else:raise AssertionError('Malformed or partial report accepted')
    assert rejected==8
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);m.generate(p);a={f.name:f.read_bytes() for f in p.iterdir()};m.generate(p);assert a=={f.name:f.read_bytes() for f in p.iterdir()}
        assert json.loads(a['01_CONTRAT_FORMULAIRES.json'])==c
        sql=a['00_DIAGNOSTIC_FORMULAIRES.sql'].decode();assert 'READ ONLY;' in sql and sql.rstrip().endswith('ROLLBACK;')
        assert not re.search(r'(?im)^\s*(INSERT|UPDATE|DELETE|TRUNCATE|ALTER|DROP|CREATE|GRANT|REVOKE|COMMIT|DO|CALL)\b',sql)
        assert all(f['sql_form'] in sql for f in c['forms'])
    print('PASS 115 forms / 1645 fields, original and repaired metadata simulations, 8 invalid CSV rejected, deterministic read-only SQL; no physical PostgreSQL')
if __name__=='__main__':main()
