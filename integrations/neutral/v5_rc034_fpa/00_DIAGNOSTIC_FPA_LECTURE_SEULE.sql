-- RC03.4: run on a dedicated recipe branch. No DDL, DML or grants.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '30s';
-- 1. Managed assumptions: duplicates, units, validity, and missing justification.
SELECT a.company_id,a.scenario_id,a.period_id,a.code,count(*) AS row_count,
       count(*) FILTER (WHERE a.validation_status='validated') AS validated_count,
       count(*) FILTER (WHERE a.numeric_value IS NULL OR btrim(a.justification)='' OR a.unit <> CASE WHEN a.code='DF_PLAN_TAX_RATE' THEN 'fraction' ELSE 'MAD' END) AS incomplete_count
FROM planning.assumption a
WHERE a.deleted_at IS NULL AND (left(a.code,8)='DF_PLAN_' OR a.code='DF_FPA_FIXED_CASH_COST')
GROUP BY a.company_id,a.scenario_id,a.period_id,a.code
HAVING count(*)<>1 OR count(*) FILTER (WHERE a.validation_status='validated')<>1 OR count(*) FILTER (WHERE a.numeric_value IS NULL OR btrim(a.justification)='' OR a.unit <> CASE WHEN a.code='DF_PLAN_TAX_RATE' THEN 'fraction' ELSE 'MAD' END)>0
ORDER BY a.company_id,a.scenario_id,a.period_id,a.code;
-- 2. Expected opening and monthly drivers for validated central scenarios.
WITH scenarios AS (
 SELECT s.company_id,s.id AS scenario_id,s.start_date,s.end_date
 FROM planning.scenario s JOIN core.company c ON c.id=s.company_id
 WHERE s.deleted_at IS NULL AND s.validation_status='validated' AND s.scenario_type IN ('base','custom') AND c.active AND c.currency_code='MAD' AND c.accounting_standard='CGNC'
), expected AS (
 SELECT s.company_id,s.scenario_id,NULL::bigint AS period_id,k.code
 FROM scenarios s CROSS JOIN (VALUES ('OPEN_FIXED'),('OPEN_BFR'),('OPEN_CASH'),('OPEN_DEBT'),('OPEN_EQUITY')) k(code)
 UNION ALL
 SELECT s.company_id,s.scenario_id,p.id,k.code
 FROM scenarios s JOIN core.period p ON p.company_id=s.company_id AND p.period_type='month' AND p.start_date>=s.start_date AND p.end_date<=s.end_date
 CROSS JOIN (VALUES ('SALES'),('CASH_COST'),('DEPR'),('INTEREST'),('TAX_RATE'),('END_BFR'),('CAPEX'),('DEBT_DRAW'),('DEBT_REPAY'),('EQUITY_IN'),('DIVIDENDS')) k(code)
)
SELECT e.company_id,e.scenario_id,e.period_id,'DF_PLAN_'||e.code AS expected_code,count(a.id) AS eligible_count
FROM expected e LEFT JOIN planning.assumption a ON a.company_id=e.company_id AND a.scenario_id=e.scenario_id AND a.period_id IS NOT DISTINCT FROM e.period_id AND a.code='DF_PLAN_'||e.code AND a.deleted_at IS NULL AND a.validation_status='validated'
GROUP BY e.company_id,e.scenario_id,e.period_id,e.code
HAVING count(a.id)<>1 ORDER BY e.company_id,e.scenario_id,e.period_id,e.code;
-- 3. Horizon coverage: compare the exact expected calendar to declared months.
WITH horizon AS (
 SELECT s.company_id,s.id,s.start_date,s.end_date
 FROM planning.scenario s WHERE s.deleted_at IS NULL AND s.validation_status='validated' AND s.scenario_type IN ('base','custom')
), months AS (
 SELECT h.company_id,h.id AS scenario_id,h.start_date,h.end_date,p.id AS period_id,p.start_date AS period_start,p.end_date AS period_end
 FROM horizon h LEFT JOIN core.period p ON p.company_id=h.company_id AND p.period_type='month' AND p.start_date>=h.start_date AND p.end_date<=h.end_date
)
SELECT company_id,scenario_id,start_date,end_date,count(period_id) AS month_count,min(period_start) AS first_month,max(period_end) AS last_month,
       sum(period_end-period_start+1) AS covered_days
FROM months GROUP BY company_id,scenario_id,start_date,end_date
HAVING count(period_id) NOT BETWEEN 1 AND 36 OR min(period_start) IS DISTINCT FROM start_date OR max(period_end) IS DISTINCT FROM end_date OR sum(period_end-period_start+1) IS DISTINCT FROM (end_date-start_date+1)::bigint;
-- Coverage totals alone do not prove absence of overlaps. Runtime validates exact dates.
ROLLBACK;
