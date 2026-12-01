"""Local relational fixture verification; SQLite is NOT the PostgreSQL migration.
Uses original private Sage bytes, exact 1/10000 MAD units, FK and unique checks.
"""
from pathlib import Path
import sys,sqlite3,collections
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
from prepare_mpi_rc23 import build
from prepare_mpi_sql_rc24 import generate
s=build(ROOT/'private');assert generate(ROOT/'private')==(ROOT/'private'/'mpi_rc24_load.sql').read_text(encoding='utf-8')
db=sqlite3.connect(':memory:');db.execute('PRAGMA foreign_keys=ON');db.executescript('''
CREATE TABLE company(id TEXT PRIMARY KEY);
CREATE TABLE fy(co TEXT,id TEXT,PRIMARY KEY(co,id),FOREIGN KEY(co) REFERENCES company(id));
CREATE TABLE account(co TEXT,code TEXT,PRIMARY KEY(co,code),FOREIGN KEY(co) REFERENCES company(id));
CREATE TABLE journal(co TEXT,code TEXT,PRIMARY KEY(co,code),FOREIGN KEY(co) REFERENCES company(id));
CREATE TABLE batch(co TEXT,id TEXT,year TEXT,sha TEXT,PRIMARY KEY(co,id),UNIQUE(co,sha),UNIQUE(co,year,id),FOREIGN KEY(co,year) REFERENCES fy(co,id));
CREATE TABLE line(co TEXT,batch TEXT,n INT,account TEXT,journal TEXT,day TEXT,piece TEXT,debit INT NOT NULL,credit INT NOT NULL,PRIMARY KEY(co,batch,n),FOREIGN KEY(co,batch) REFERENCES batch(co,id),FOREIGN KEY(co,account) REFERENCES account(co,code),FOREIGN KEY(co,journal) REFERENCES journal(co,code),CHECK(debit>=0 AND credit>=0 AND (debit=0 OR credit=0)));
CREATE TABLE selection(co TEXT,year TEXT,batch TEXT,PRIMARY KEY(co,year),FOREIGN KEY(co,year,batch) REFERENCES batch(co,year,id));
''')
co=s['prefs']['company'];db.execute('INSERT INTO company VALUES (?)',(co,));db.execute("INSERT INTO company VALUES ('other')")
for form,table,key in [('core.fiscal_year','fy','id'),('accounting.account','account','code'),('accounting.journal','journal','code')]:
    db.executemany(f'INSERT INTO {table} VALUES (?,?)',[(co,r['id'] if key=='id' else r['values'][key]) for r in s['rows'][form]])
db.execute("INSERT INTO account VALUES ('other','9999999999')")
for b in s['imports']:
    db.execute('INSERT INTO batch VALUES (?,?,?,?)',(co,b['id'],b['year'],b['hash']))
    db.execute('INSERT INTO selection VALUES (?,?,?)',(co,b['year'],b['id']))
    db.executemany('INSERT INTO line VALUES (?,?,?,?,?,?,?,?,?)',[(co,b['id'],r[9],r[0],r[2],r[1],r[3],r[6],r[7]) for r in b['lines']])
    n,d,c,lo,hi,missing=db.execute('SELECT count(*),sum(debit),sum(credit),min(day),max(day),sum(piece=\'\') FROM line WHERE co=? AND batch=?',(co,b['id'])).fetchone()
    assert (n,d,c,lo,hi,missing)==(len(b['lines']),b['totD'],b['totC'],b['min'],b['max'],b['missing'])
    expected=collections.defaultdict(lambda:[0,0,0]);
    for r in b['lines']:
        v=expected[r[0]]
        if r[2].upper()=='RAN':v[0]+=r[6]-r[7]
        else:v[1]+=r[6];v[2]+=r[7]
    actual=db.execute("SELECT account,sum(CASE WHEN upper(journal)='RAN' THEN debit-credit ELSE 0 END),sum(CASE WHEN upper(journal)<>'RAN' THEN debit ELSE 0 END),sum(CASE WHEN upper(journal)<>'RAN' THEN credit ELSE 0 END) FROM line WHERE co=? AND batch=? GROUP BY account",(co,b['id'])).fetchall()
    assert {a:list(rest) for a,*rest in actual}==expected
    print('PASS',b['min'][:4],n,'lines; exact source totals, RAN/movements, source coverage, FK references')
assert db.execute('SELECT count(*) FROM line').fetchone()[0]==10380
assert db.execute('SELECT count(*) FROM account WHERE co=?',(co,)).fetchone()[0]==109
b=s['imports'][0];r=b['lines'][0]
checks=[('duplicate source line','INSERT INTO line SELECT * FROM line WHERE co=? AND batch=? AND n=?',(co,b['id'],r[9])),('cross company account','INSERT INTO line VALUES (?,?,?,?,?,?,?,?,?)',(co,b['id'],999999,'9999999999',r[2],r[1],'',1,0)),('duplicate SHA','INSERT INTO batch VALUES (?,?,?,?)',(co,'another',b['year'],b['hash'])),('wrong fiscal year','UPDATE selection SET batch=? WHERE co=? AND year=?',(s['imports'][1]['id'],co,b['year']))]
for label,sql,params in checks:
    try:db.execute(sql,params)
    except sqlite3.IntegrityError:print('PASS reject',label)
    else:raise AssertionError(label)
assert not db.execute('PRAGMA foreign_key_check').fetchall()
print('PASS source regeneration and 4 relational source fixtures. PostgreSQL execution still required.')
