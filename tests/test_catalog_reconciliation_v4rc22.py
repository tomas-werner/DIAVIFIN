"""Reconcile SQL metadata against actual checked-in catalogue and DDL.
Exercise metadata constraints in a disposable SQLite mirror, not PostgreSQL.
"""
import json
import sqlite3
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools import reconcile_catalog_rc22 as rc
from tools.audit_schema import parts


def main():
    c=rc.contract(); s=c['summary']; f,fields=rc.sql_seeds()
    assert (s['seeded_forms'],s['seeded_fields'],s['missing_forms'],s['missing_fields'])==(107,1593,8,52)
    assert all(not x[7] for x in c['new_forms']) and all(x[5] for x in c['new_fields'])
    assert [r[6] for r in c['new_fields'] if r[0]=='workflow.task']==[15,16,17]
    assert {'frontend_form':'local.collaborator','frontend_field':'function','sql_form':'core.collaborator_directory','sql_field':'job_function','table':'core.collaborator_directory'} in c['mappings']
    assert len({(r[0],r[6]) for r in c['new_fields']})==52
    with sqlite3.connect(':memory:') as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript('''CREATE TABLE form_definition(code TEXT PRIMARY KEY,family_code TEXT,label TEXT,target_schema TEXT,target_table TEXT,entry_mode TEXT,schema_version INTEGER,enabled INTEGER,UNIQUE(target_schema,target_table));
CREATE TABLE form_field(form_code TEXT REFERENCES form_definition(code),field_name TEXT,label TEXT,input_type TEXT,required INTEGER,read_only INTEGER,sort_order INTEGER,display_mode TEXT,settings TEXT,PRIMARY KEY(form_code,field_name),UNIQUE(form_code,sort_order));
CREATE TABLE form_family_link(form_code TEXT REFERENCES form_definition(code),family_code TEXT,PRIMARY KEY(form_code,family_code));''')
        # Use the actual seed rows for keys, family, targets and field ordering.
        forms=[tuple(v.strip("'") for v in x)+(1,1) for x in f.values()]
        old_fields=[tuple(v.strip("'") for v in x[:4])+(x[4]=='true',x[5]=='true',int(x[6]),x[7].strip("'"),x[8]) for x in fields.values()]
        db.executemany('INSERT INTO form_definition VALUES(?,?,?,?,?,?,?,?)',forms)
        db.executemany('INSERT INTO form_field VALUES(?,?,?,?,?,?,?,?,?)',old_fields)
        db.executemany('INSERT INTO form_family_link VALUES(?,?)',[(r[0],r[1]) for r in forms]);db.commit()
        old=db.execute('SELECT * FROM form_field ORDER BY form_code,field_name').fetchall()
        for trial in range(2):
            db.execute('SAVEPOINT recipe')
            db.executemany('INSERT INTO form_definition VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(code) DO NOTHING',c['new_forms'])
            db.executemany('INSERT INTO form_field VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(form_code,field_name) DO NOTHING',c['new_fields'])
            db.executemany('INSERT INTO form_family_link VALUES(?,?) ON CONFLICT DO NOTHING',[(r[0],r[1]) for r in c['new_forms']])
            assert db.execute('SELECT count(*) FROM form_definition').fetchone()[0]==115
            assert db.execute('SELECT count(*) FROM form_field').fetchone()[0]==1645
            assert db.execute('SELECT count(*) FROM form_definition WHERE enabled=0').fetchone()[0]==8
            assert db.execute('SELECT count(*) FROM form_family_link').fetchone()[0]==115
            assert all(db.execute('SELECT * FROM form_field WHERE form_code=? AND field_name=?',r[:2]).fetchone()==r for r in old)
            assert not db.execute('PRAGMA foreign_key_check').fetchall()
            if trial==0:db.execute('ROLLBACK TO recipe');assert db.execute('SELECT count(*) FROM form_field').fetchone()[0]==1593
            db.execute('RELEASE recipe')
        db.executemany('INSERT INTO form_field VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(form_code,field_name) DO NOTHING',c['new_fields'])
        assert db.execute('SELECT count(*) FROM form_field').fetchone()[0]==1645
    with tempfile.TemporaryDirectory() as td:
        p=Path(td);rc.generate(p)
        for name in ('00_DIAGNOSTIC_CATALOGUE.sql','01_SIMULATION_CATALOGUE_ROLLBACK.sql','02_INSTALLATION_CATALOGUE_RECETTE.sql'):
            sql=(p/name).read_text();commands=parts(sql)
            assert commands[-1]==('COMMIT' if name.startswith('02_') else 'ROLLBACK')
            assert not any(x.startswith(('DELETE','UPDATE','ALTER','DROP','TRUNCATE','GRANT')) for x in commands)
            assert 'diavifin_test_' in sql and 'public.pilot_records' in sql
            if not name.startswith('00_'):
                assert 'SHARE ROW EXCLUSIVE MODE' in sql and 'IS DISTINCT FROM' in sql
                assert 'configuration.form_family_link' in sql and 'ON COMMIT DROP' in sql
        assert json.loads((p/'03_CONTRAT_CATALOGUE.json').read_text())['summary']==s
    print('PASS 115 forms, 1645 mapped fields, 8 missing definitions, 52 missing fields, 8 family links; SQLite uniqueness, preservation, rollback and reapplication; PostgreSQL not executed')

if __name__=='__main__':main()
