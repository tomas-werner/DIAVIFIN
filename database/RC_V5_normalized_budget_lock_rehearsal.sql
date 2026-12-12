-- PROTOTYPE / disposable PostgreSQL recipe only. No production migration.
-- Exercises a proposed physical immutability rule, not approval authorization.
-- All DDL and all synthetic rows are rolled back; sequence gaps in the test
-- database are acceptable. Never run on Neon or any business database.
BEGIN;
SET LOCAL search_path=pg_catalog,public;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database()<>'diavifin_test_rc301_budget_unified'
    OR current_user<>'diavifin_test'
    OR inet_server_addr() IS DISTINCT FROM '127.0.0.1'::inet
    OR to_regclass('public.pilot_records') IS NOT NULL
 THEN RAISE EXCEPTION 'Dedicated local budget recipe required'; END IF;
END $$;

CREATE FUNCTION planning.recipe_v5_lock_scenario() RETURNS trigger
 LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='DELETE' THEN
  IF OLD.validation_status='validated' THEN RAISE EXCEPTION USING ERRCODE='PBL01',MESSAGE='Validated scenario immutable'; END IF;
  RETURN OLD;
 END IF;
 IF TG_OP='INSERT' THEN
  IF NEW.validation_status='validated' THEN RAISE EXCEPTION USING ERRCODE='PBL01',MESSAGE='Validated scenario cannot be inserted'; END IF;
  RETURN NEW;
 END IF;
 IF OLD.validation_status='validated' OR (OLD.company_id,OLD.id) IS DISTINCT FROM (NEW.company_id,NEW.id)
 THEN RAISE EXCEPTION USING ERRCODE='PBL01',MESSAGE='Scenario locked or identity changed'; END IF;
 IF NEW.validation_status='validated' AND
    (NEW.deleted_at IS NOT NULL OR NOT EXISTS(
      SELECT 1 FROM planning.budget_line b WHERE (b.company_id,b.scenario_id)=(NEW.company_id,NEW.id) AND b.deleted_at IS NULL)
     OR EXISTS(SELECT 1 FROM planning.budget_line b
       WHERE (b.company_id,b.scenario_id)=(NEW.company_id,NEW.id) AND b.deleted_at IS NULL AND b.validation_status<>'validated'))
 THEN RAISE EXCEPTION USING ERRCODE='PBL01',MESSAGE='Incomplete scenario'; END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION planning.recipe_v5_lock_line() RETURNS trigger
 LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE co bigint; sc bigint; status core.record_status;
BEGIN
 IF TG_OP='UPDATE' THEN
  IF (OLD.company_id,OLD.scenario_id,OLD.id) IS DISTINCT FROM (NEW.company_id,NEW.scenario_id,NEW.id)
  THEN RAISE EXCEPTION USING ERRCODE='PBL01',MESSAGE='Budget identity cannot change'; END IF;
 END IF;
 IF TG_OP='DELETE' THEN co:=OLD.company_id;sc:=OLD.scenario_id;
 ELSE co:=NEW.company_id;sc:=NEW.scenario_id; END IF;
 SELECT s.validation_status INTO status FROM planning.scenario s
 WHERE (s.company_id,s.id)=(co,sc) FOR UPDATE;
 IF NOT FOUND OR status='validated' THEN
  RAISE EXCEPTION USING ERRCODE='PBL01',MESSAGE='Parent scenario absent or locked';
 END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; END IF;
 RETURN NEW;
END $$;

CREATE TRIGGER recipe_v5_lock_scenario BEFORE INSERT OR UPDATE OR DELETE
 ON planning.scenario FOR EACH ROW EXECUTE FUNCTION planning.recipe_v5_lock_scenario();
CREATE TRIGGER recipe_v5_lock_line BEFORE INSERT OR UPDATE OR DELETE
 ON planning.budget_line FOR EACH ROW EXECUTE FUNCTION planning.recipe_v5_lock_line();

-- Match only the prototype's custom SQLSTATE, not unrelated FK/check failures.
CREATE FUNCTION planning.recipe_v5_expect_lock(stmt text) RETURNS void
 LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 BEGIN
  EXECUTE stmt;
 EXCEPTION WHEN SQLSTATE 'PBL01' THEN RETURN;
 END;
 RAISE EXCEPTION 'Expected budget lock rejection';
END $$;

DO $$
DECLARE org bigint; co bigint; fy bigint; per bigint; sc bigint; rev bigint;
 ac bigint; offset_ac bigint; cc bigint; pr bigint; bl bigint; j bigint; ent bigint;
 before_budget jsonb; before_scenario jsonb;
BEGIN
 INSERT INTO core.organization(name,code) VALUES ('Synthetic V5 lock','V5LOCK-'||txid_current()::text) RETURNING id INTO org;
 INSERT INTO core.company(organization_id,code,legal_name) VALUES(org,'LOCK','Synthetic budget lock') RETURNING id INTO co;
 INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(co,'2027','2027-01-01','2027-12-31') RETURNING id INTO fy;
 INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date)
 VALUES(co,fy,'Jan','month','2027-01-01','2027-01-31') RETURNING id INTO per;
 INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES(co,'6111000000','Charges','6','expense') RETURNING id INTO ac;
 INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES(co,'5141000000','Bank','5','asset') RETURNING id INTO offset_ac;
 INSERT INTO core.project(company_id,code,name) VALUES(co,'P','Project') RETURNING id INTO pr;
 INSERT INTO core.cost_center(company_id,code,name) VALUES(co,'CC','Centre') RETURNING id INTO cc;
 INSERT INTO planning.scenario(company_id,code,label,scenario_type,start_date,end_date)
 VALUES(co,'B','Budget','base','2027-01-01','2027-12-31') RETURNING id INTO sc;
 PERFORM planning.recipe_v5_expect_lock(format('UPDATE planning.scenario SET validation_status=''validated'' WHERE id=%s',sc));
 INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,project_id,cost_center_id,plan_type,amount,currency_code)
 VALUES(co,sc,per,ac,pr,cc,'budget',150,'MAD') RETURNING id INTO bl;
 PERFORM planning.recipe_v5_expect_lock(format('UPDATE planning.scenario SET validation_status=''validated'' WHERE id=%s',sc));
 -- Synthetic status transition only, no claim of historical or native approval.
 UPDATE planning.budget_line SET amount=200,validation_status='validated' WHERE id=bl;
 UPDATE planning.scenario SET validation_status='validated' WHERE id=sc;
 SELECT to_jsonb(b) INTO before_budget FROM planning.budget_line b WHERE id=bl;
 SELECT to_jsonb(s) INTO before_scenario FROM planning.scenario s WHERE id=sc;
 PERFORM planning.recipe_v5_expect_lock(format('UPDATE planning.budget_line SET amount=999 WHERE id=%s',bl));
 PERFORM planning.recipe_v5_expect_lock(format('UPDATE planning.budget_line SET deleted_at=now() WHERE id=%s',bl));
 PERFORM planning.recipe_v5_expect_lock(format('UPDATE planning.budget_line SET validation_status=''draft'' WHERE id=%s',bl));
 PERFORM planning.recipe_v5_expect_lock(format('DELETE FROM planning.budget_line WHERE id=%s',bl));
 PERFORM planning.recipe_v5_expect_lock(format('INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,project_id,cost_center_id,plan_type,amount,currency_code) VALUES(%s,%s,%s,%s,%s,%s,''forecast'',1,''MAD'')',co,sc,per,ac,pr,cc));
 PERFORM planning.recipe_v5_expect_lock(format('UPDATE planning.scenario SET validation_status=''draft'' WHERE id=%s',sc));
 PERFORM planning.recipe_v5_expect_lock(format('UPDATE planning.scenario SET end_date=''2027-11-30'' WHERE id=%s',sc));
 PERFORM planning.recipe_v5_expect_lock(format('DELETE FROM planning.scenario WHERE id=%s',sc));
 -- A new revision may be prepared without changing the historical budget.
 INSERT INTO planning.scenario(company_id,code,label,scenario_type,revision,start_date,end_date)
 VALUES(co,'B','Revision','base',2,'2027-01-01','2027-12-31') RETURNING id INTO rev;
 INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,project_id,cost_center_id,plan_type,amount,currency_code)
 VALUES(co,rev,per,ac,pr,cc,'budget',250,'MAD');
 PERFORM planning.recipe_v5_expect_lock(format('UPDATE planning.budget_line SET scenario_id=%s WHERE id=%s',rev,bl));
 -- Accounting intake after validation must remain separate. Only a balanced
 -- draft is inserted here; actual posting authority is not tested or granted.
 INSERT INTO accounting.journal(company_id,code,name,journal_type) VALUES(co,'OD','Synthetic journal','general') RETURNING id INTO j;
 INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label)
 VALUES(co,j,per,'0001','2027-01-15','Synthetic actual intake') RETURNING id INTO ent;
 INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,project_id,cost_center_id)
 VALUES(co,ent,1,ac,'Cost',60,0,pr,cc),(co,ent,2,offset_ac,'Counterpart',0,60,NULL,NULL);
 IF (SELECT count(*) FROM accounting.journal_line WHERE company_id=co AND entry_id=ent)<>2
 OR (SELECT sum(debit-credit) FROM accounting.journal_line WHERE company_id=co AND entry_id=ent)<>0
 OR (SELECT posting_state FROM accounting.journal_entry WHERE id=ent)<>'draft'
 OR before_budget IS DISTINCT FROM (SELECT to_jsonb(b) FROM planning.budget_line b WHERE id=bl)
 OR before_scenario IS DISTINCT FROM (SELECT to_jsonb(s) FROM planning.scenario s WHERE id=sc)
 THEN RAISE EXCEPTION 'Budget immutability or independent draft intake failed'; END IF;
END $$;
SELECT 'PASS sequential lock prototype and independent draft intake' AS result,
 false AS production_authorized;
ROLLBACK;
