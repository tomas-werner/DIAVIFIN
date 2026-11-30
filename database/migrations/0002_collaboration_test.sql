-- Proposed rollback-only regression for 0002_collaboration_DRAFT.sql.
-- Not executed in the delivery environment.
BEGIN;
DO $$
DECLARE org bigint; u bigint; c bigint; c2 bigint; y bigint; y2 bigint; m bigint; t bigint; w bigint; blocked boolean; stamp text := txid_current()::text;
BEGIN
 INSERT INTO core.organization(name,code) VALUES ('Test collaboration','COLLAB-'||stamp) RETURNING id INTO org;
 INSERT INTO core.app_user(external_subject,email,display_name) VALUES ('collab-'||stamp,'test@example.invalid','Test') RETURNING id INTO u;
 PERFORM set_config('app.user_id',u::text,true);
 INSERT INTO core.organization_member VALUES(org,u,'analyst',true);
 INSERT INTO core.company(organization_id,code,legal_name) VALUES(org,'C1','Test A') RETURNING id INTO c;
 INSERT INTO core.company(organization_id,code,legal_name) VALUES(org,'C2','Test B') RETURNING id INTO c2;
 INSERT INTO core.company_access VALUES(org,c,u,'analyst');
 INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(c,'2026','2026-01-01','2026-12-31') RETURNING id INTO y;
 INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(c2,'2026','2026-01-01','2026-12-31') RETURNING id INTO y2;
 INSERT INTO workflow.mission(company_id,fiscal_year_id,code,label,coordinator_id) VALUES(c,y,'M1','Controle',u) RETURNING id INTO m;
 INSERT INTO workflow.task(company_id,fiscal_year_id,mission_id,module_code,label,assigned_to) VALUES(c,y,m,'accounting','Controle balance',u) RETURNING id INTO t;
 INSERT INTO workflow.work_log(company_id,fiscal_year_id,task_id,collaborator_id,work_date,summary,minutes) VALUES(c,y,t,u,'2026-03-01','Controle effectue',45) RETURNING id INTO w;
 blocked:=false;
 BEGIN
  INSERT INTO workflow.task(company_id,fiscal_year_id,mission_id,module_code,label) VALUES(c2,y2,m,'accounting','Cross company');
 EXCEPTION WHEN foreign_key_violation THEN blocked:=true; END;
 IF NOT blocked THEN RAISE EXCEPTION 'Cross-company mission permitted'; END IF;
 blocked:=false;
 BEGIN
  INSERT INTO workflow.work_log(company_id,fiscal_year_id,task_id,collaborator_id,work_date,summary) VALUES(c2,y2,t,u,'2026-03-01','Cross company');
 EXCEPTION WHEN foreign_key_violation THEN blocked:=true; END;
 IF NOT blocked THEN RAISE EXCEPTION 'Cross-company log permitted'; END IF;
 blocked:=false;
 BEGIN UPDATE workflow.work_log SET minutes=1441 WHERE id=w;
 EXCEPTION WHEN check_violation THEN blocked:=true; END;
 IF NOT blocked THEN RAISE EXCEPTION 'Invalid duration permitted'; END IF;
 UPDATE workflow.work_log SET minutes=50 WHERE id=w;
 IF (SELECT row_version FROM workflow.work_log WHERE id=w)<>2 THEN RAISE EXCEPTION 'Version increment failed'; END IF;
 IF NOT EXISTS(SELECT 1 FROM audit.change_log WHERE schema_name='workflow' AND table_name='work_log' AND record_id=w AND action='UPDATE' AND actor_id=u) THEN RAISE EXCEPTION 'Missing audit'; END IF;
END $$;
ROLLBACK;
