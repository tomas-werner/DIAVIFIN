-- PostgreSQL 15+ isolated acceptance, synthetic data, rolled back.
BEGIN;
SET LOCAL search_path=pg_catalog,public;
SET LOCAL statement_timeout='30s';
DO $$
DECLARE org bigint; co bigint; fy bigint; p bigint; sc bigint; ac bigint; cc bigint; pr bigint; old_id bigint; blocked boolean;
BEGIN
 IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$' OR to_regclass('public.pilot_workspaces') IS NOT NULL THEN RAISE EXCEPTION 'Isolated normalized recipe required'; END IF;
 INSERT INTO core.organization(name,code) VALUES ('Synthetic RC321E','RC321E-'||txid_current()::text) RETURNING id INTO org;
 INSERT INTO core.company(organization_id,code,legal_name) VALUES(org,'BUDGET','Synthetic budget') RETURNING id INTO co;
 INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(co,'2026','2026-01-01','2026-12-31') RETURNING id INTO fy;
 INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(co,fy,'2026','year','2026-01-01','2026-12-31') RETURNING id INTO p;
 INSERT INTO planning.scenario(company_id,code,label,scenario_type,start_date,end_date) VALUES(co,'B','Budget','base','2026-01-01','2026-12-31') RETURNING id INTO sc;
 INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES(co,'6111','Charges','6','expense') RETURNING id INTO ac;
 INSERT INTO core.cost_center(company_id,code,name) VALUES(co,'CC','Centre') RETURNING id INTO cc;
 INSERT INTO core.project(company_id,code,name) VALUES(co,'P','Projet') RETURNING id INTO pr;
 INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,plan_type,amount,currency_code) VALUES(co,sc,p,ac,'budget',150,'MAD') RETURNING id INTO old_id;
 blocked:=false;
 BEGIN
   INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,plan_type,amount,currency_code) VALUES(co,sc,p,ac,'budget',200,'MAD');
 EXCEPTION WHEN unique_violation THEN blocked:=true; END;
 IF NOT blocked THEN RAISE EXCEPTION 'Duplicate unassigned budget accepted'; END IF;
 INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,plan_type,amount,currency_code) VALUES(co,sc,p,ac,'forecast',200,'MAD');
 INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,project_id,cost_center_id,plan_type,amount,currency_code) VALUES(co,sc,p,ac,pr,cc,'budget',150,'MAD');
 blocked:=false;
 BEGIN
   INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,project_id,cost_center_id,plan_type,amount,currency_code) VALUES(co,sc,p,ac,pr,cc,'budget',200,'MAD');
 EXCEPTION WHEN unique_violation THEN blocked:=true; END;
 IF NOT blocked THEN RAISE EXCEPTION 'Duplicate assigned budget accepted'; END IF;
 UPDATE planning.budget_line SET deleted_at=now() WHERE id=old_id;
 INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,plan_type,amount,currency_code) VALUES(co,sc,p,ac,'budget',250,'MAD');
 IF (SELECT count(*) FROM planning.budget_line WHERE company_id=co AND deleted_at IS NULL)<>3 THEN RAISE EXCEPTION 'Unexpected budget grain count'; END IF;
END $$;
ROLLBACK;
