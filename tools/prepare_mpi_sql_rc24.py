#!/usr/bin/env python3
"""Generate private PostgreSQL test-only load script from original Sage bytes.
No network, no database access, no official postings. Output contains private data.
"""
from pathlib import Path
import argparse
from decimal import Decimal
from prepare_mpi_rc23 import build
ROOT=Path(__file__).resolve().parents[1]

def lit(s):
    if s is None:return 'NULL'
    if isinstance(s,bool):return 'true' if s else 'false'
    if isinstance(s,(int,Decimal)):return str(s)
    if '\x00' in s:raise ValueError('NUL source interdit')
    return "'"+s.replace("'","''")+"'"
def amount(n):return None if n is None else Decimal(n)/10000
def values(items):return '('+','.join(map(lit,items))+')'
def generate(source):
    state=build(source);rows=state['rows'];imports=state['imports']
    # No identifiers from untrusted source enter SQL identifier positions.
    out=['''-- CONFIDENTIEL MPI. PostgreSQL de recette prive uniquement, apres migration RC24.
-- Ne jamais publier, ni executer sur la base pilote ou la production.
\\set ON_ERROR_STOP on
BEGIN;
SET LOCAL standard_conforming_strings=on;
SET LOCAL search_path=pg_catalog,public;
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$' OR to_regclass('accounting.sage_line') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL THEN RAISE EXCEPTION 'Isolated normalized RC24 test database required'; END IF;
END $$;
CREATE TEMP TABLE mpi_rc24_accounts(code text,name text,account_class text,nature text) ON COMMIT DROP;
CREATE TEMP TABLE mpi_rc24_journals(code text,name text,journal_type text) ON COMMIT DROP;
CREATE TEMP TABLE mpi_rc24_batches(year_label text,source_name text,sha text,first_on date,last_on date,n integer,d numeric(20,4),c numeric(20,4)) ON COMMIT DROP;
CREATE TEMP TABLE mpi_rc24_lines(year_label text,account_code text,accounting_date date,journal_code text,piece_reference text,label text,matching_code text,debit numeric(20,4),credit numeric(20,4),reported_balance numeric(20,4),source_line integer) ON COMMIT DROP;''']
    for table,keys,code in [('accounts',('code','name','account_class','nature'),'accounting.account'),('journals',('code','name','journal_type'),'accounting.journal')]:
        out.append('INSERT INTO mpi_rc24_'+table+' VALUES\n'+',\n'.join(values([r['values'][k] for k in keys]) for r in rows[code])+';')
    for b in imports:
        y=b['min'][:4];out.append('INSERT INTO mpi_rc24_batches VALUES '+values([y,b['name'],b['hash'],b['min'],b['max'],len(b['lines']),amount(b['totD']),amount(b['totC'])])+';')
        for start in range(0,len(b['lines']),500):
            out.append('INSERT INTO mpi_rc24_lines VALUES\n'+',\n'.join(values([y,*r[:6],amount(r[6]),amount(r[7]),amount(r[8]),r[9]]) for r in b['lines'][start:start+500])+';')
    out.append('''DO $$
DECLARE org bigint; co bigint; fy bigint; per bigint; bid bigint; b record;
BEGIN
 -- Separate organization; a second execution fails at the unique key, not an overwrite.
 INSERT INTO core.organization(code,name) VALUES('MPI_RC24_RECIPE','MPI - recette privee RC24') RETURNING id INTO org;
 INSERT INTO core.company(organization_id,code,legal_name,country_code,currency_code,accounting_standard,main_activity)
 VALUES(org,'MPI','MY PROMOTION IMMOBILIÈRE','MA','MAD','CGNC','Promotion immobilière') RETURNING id INTO co;
 INSERT INTO accounting.account(company_id,code,name,account_class,nature,source_type,validation_status)
 SELECT co,code,name,account_class,nature,'import','draft' FROM mpi_rc24_accounts;
 INSERT INTO accounting.journal(company_id,code,name,journal_type,source_type,validation_status)
 SELECT co,code,name,journal_type,'import','draft' FROM mpi_rc24_journals;
 FOR b IN SELECT * FROM mpi_rc24_batches ORDER BY year_label LOOP
  INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(co,b.year_label,make_date(b.year_label::int,1,1),make_date(b.year_label::int,12,31)) RETURNING id INTO fy;
  INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(co,fy,'Couverture Sage '||b.year_label,'custom',b.first_on,b.last_on) RETURNING id INTO per;
  INSERT INTO imports.batch(company_id,period_id,format,target_code,row_count,error_count,state,source_type,validation_status) VALUES(co,per,'other','accounting.sage_line',b.n,0,'processing','import','draft') RETURNING id INTO bid;
  INSERT INTO accounting.sage_batch(company_id,batch_id,fiscal_year_id,period_id,source_sha256,source_name,coverage_start,coverage_end,expected_lines,expected_debit,expected_credit)
  VALUES(co,bid,fy,per,b.sha,b.source_name,b.first_on,b.last_on,b.n,b.d,b.c);
  INSERT INTO accounting.sage_line(company_id,batch_id,source_line,account_code,journal_code,accounting_date,piece_reference,label,matching_code,debit,credit,reported_balance)
  SELECT co,bid,source_line,account_code,journal_code,accounting_date,piece_reference,label,matching_code,debit,credit,reported_balance FROM mpi_rc24_lines l WHERE l.year_label=b.year_label ORDER BY source_line;
  UPDATE accounting.sage_batch SET sealed_at=clock_timestamp() WHERE (company_id,batch_id)=(co,bid);
  UPDATE imports.batch SET state='completed' WHERE (company_id,id)=(co,bid);
  INSERT INTO accounting.sage_selection(company_id,fiscal_year_id,batch_id) VALUES(co,fy,bid);
 END LOOP;
 IF (SELECT count(*) FROM accounting.sage_line WHERE company_id=co)<>10380 OR (SELECT count(*) FROM accounting.account WHERE company_id=co)<>109 OR (SELECT count(*) FROM accounting.sage_selection WHERE company_id=co)<>4 OR EXISTS(SELECT 1 FROM accounting.journal_entry WHERE company_id=co) THEN RAISE EXCEPTION 'MPI reconciliation failed'; END IF;
END $$;
COMMIT;
-- Source files remain in the private archive. No fake document-vault identifiers.
-- For consultation, as authorized migration administrator only:
SELECT y.label,v.source_name,v.line_count,v.debit,v.credit,v.difference,v.ran_lines,v.missing_piece,v.coverage_end
FROM accounting.v_sage_batch_control v JOIN core.fiscal_year y ON (y.company_id,y.id)=(v.company_id,v.fiscal_year_id)
JOIN core.company c ON c.id=v.company_id JOIN core.organization o ON o.id=c.organization_id
WHERE o.code='MPI_RC24_RECIPE' ORDER BY y.start_date;''')
    return '\n'.join(out)+'\n'
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,default=ROOT/'private');p.add_argument('--output',type=Path,default=ROOT/'private'/'mpi_rc24_load.sql');a=p.parse_args();a.output.write_text(generate(a.source),encoding='utf-8');print('Generated private load SQL: four batches, 10380 lines, no posting')
