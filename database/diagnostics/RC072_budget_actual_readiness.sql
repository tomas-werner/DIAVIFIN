-- RC07.2 read-only normalized budget/actual diagnostic, not an approval report.
-- Validated CGNC/MAD scenarios, monthly periods, class 6/7, exact analytic grain.
-- Signed convention: debit-credit (expenses positive, revenues negative).
-- No implicit allocation or substitution of zero for missing observations.
-- The output is preliminary; no historical approval or completeness is certified.
-- Run only against the authorized recipe database, without modifying business rows.
WITH scope AS (
    SELECT s.company_id,s.id AS scenario_id,s.code AS scenario_code,s.revision,
           c.code AS company_code,p.id AS period_id,p.start_date,p.end_date,
           (SELECT count(*) FROM core.period q
            WHERE q.company_id=p.company_id AND q.fiscal_year_id=p.fiscal_year_id
              AND q.period_type='month' AND q.start_date<=p.end_date AND q.end_date>=p.start_date) AS overlapping_months
    FROM planning.scenario s
    JOIN core.company c ON c.id=s.company_id
    JOIN core.period p ON p.company_id=s.company_id
    JOIN core.fiscal_year y ON (y.company_id,y.id)=(p.company_id,p.fiscal_year_id)
    WHERE c.active AND c.currency_code='MAD' AND c.accounting_standard='CGNC'
      AND s.validation_status='validated' AND s.deleted_at IS NULL
      AND p.period_type='month' AND p.start_date>=s.start_date AND p.end_date<=s.end_date
      AND p.start_date>=y.start_date AND p.end_date<=y.end_date
), budget_rows AS (
    SELECT s.company_id,s.scenario_id,s.period_id,b.account_id,b.project_id,b.cost_center_id,
           b.amount AS budget_amount,NULL::numeric AS actual_amount,
           1 AS budget_rows,0 AS actual_rows,
           CASE WHEN b.currency_code='MAD' AND b.fx_rate_to_base=1
                     AND b.amount=round(b.amount,2)
                     AND b.amount::text NOT IN ('NaN','Infinity','-Infinity')
                     AND a.active AND a.deleted_at IS NULL AND a.validation_status='validated'
                     AND a.code ~ '^[67][0-9]{3,15}$' AND left(a.code,1)=a.account_class
                THEN 0 ELSE 1 END AS budget_issues
    FROM scope s
    JOIN planning.budget_line b ON (b.company_id,b.scenario_id,b.period_id)=(s.company_id,s.scenario_id,s.period_id)
    JOIN accounting.account a ON (a.company_id,a.id)=(b.company_id,b.account_id)
    WHERE b.plan_type='budget' AND b.validation_status='validated' AND b.deleted_at IS NULL
      AND a.account_class IN ('6','7')
), entry_checks AS (
    SELECT s.company_id,s.scenario_id,s.period_id,e.id AS entry_id,j.journal_type,
           (e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL
             AND e.period_id=s.period_id AND e.accounting_date BETWEEN s.start_date AND s.end_date
             AND j.validation_status='validated' AND j.deleted_at IS NULL
             AND j.journal_type IN ('purchase','sale','bank','cash','general','opening','closing','result_closing','year_end_closing','result_transfer','result_allocation')
             AND count(l.id)>=2 AND count(DISTINCT l.account_id)>=2
             AND count(DISTINCT l.line_number)=count(l.id)
             AND min(l.line_number)=1 AND max(l.line_number)=count(l.id)
             AND sum(l.debit)=sum(l.credit) AND sum(l.debit)>0
             AND bool_and(l.validation_status='validated' AND l.deleted_at IS NULL
                     AND l.debit::text NOT IN ('NaN','Infinity','-Infinity')
                     AND l.credit::text NOT IN ('NaN','Infinity','-Infinity')
                     AND l.debit=round(l.debit,2) AND l.credit=round(l.credit,2)
                     AND ((l.debit>0 AND l.credit=0) OR (l.credit>0 AND l.debit=0))
                     AND a.active AND a.deleted_at IS NULL AND a.validation_status='validated'
                     AND a.code ~ '^[1-8][0-9]{3,15}$' AND left(a.code,1)=a.account_class)
           ) IS TRUE AS valid_entry
    FROM scope s
    JOIN accounting.journal_entry e ON e.company_id=s.company_id
        AND (e.period_id=s.period_id OR e.accounting_date BETWEEN s.start_date AND s.end_date)
    JOIN accounting.journal j ON (j.company_id,j.id)=(e.company_id,e.journal_id)
    LEFT JOIN accounting.journal_line l ON (l.company_id,l.entry_id)=(e.company_id,e.id)
    LEFT JOIN accounting.account a ON (a.company_id,a.id)=(l.company_id,l.account_id)
    GROUP BY s.company_id,s.scenario_id,s.period_id,s.start_date,s.end_date,e.id,j.id
    HAVING e.posting_state IN ('posted','reversed') OR e.validation_status='validated'
        OR coalesce(bool_or(l.validation_status='validated'),false)
), actual_rows AS (
    SELECT e.company_id,e.scenario_id,e.period_id,l.account_id,l.project_id,l.cost_center_id,
           NULL::numeric AS budget_amount,l.debit-l.credit AS actual_amount,
           0 AS budget_rows,1 AS actual_rows,0 AS budget_issues
    FROM entry_checks e
    JOIN accounting.journal_line l ON (l.company_id,l.entry_id)=(e.company_id,e.entry_id)
    JOIN accounting.account a ON (a.company_id,a.id)=(l.company_id,l.account_id)
    WHERE e.valid_entry AND e.journal_type IN ('purchase','sale','bank','cash','general')
      AND a.account_class IN ('6','7')
), grain AS (
    SELECT company_id,scenario_id,period_id,account_id,project_id,cost_center_id,
           sum(budget_amount) AS budget_amount,sum(actual_amount) AS actual_amount,
           sum(budget_rows) AS budget_rows,sum(actual_rows) AS actual_rows,
           sum(budget_issues) AS budget_issues
    FROM (SELECT * FROM budget_rows UNION ALL SELECT * FROM actual_rows) z
    GROUP BY company_id,scenario_id,period_id,account_id,project_id,cost_center_id
), checks AS (
    SELECT company_id,scenario_id,period_id,count(*) FILTER (WHERE NOT valid_entry) AS invalid_entries
    FROM entry_checks GROUP BY company_id,scenario_id,period_id
)
SELECT s.company_code,s.scenario_code,s.revision,s.start_date,s.end_date,
       a.code AS account_code,g.project_id,g.cost_center_id,g.budget_rows,g.actual_rows,
       g.budget_amount,g.actual_amount,
       CASE WHEN g.budget_rows=1 AND g.actual_rows>0 AND g.budget_issues=0
                 AND s.overlapping_months=1 AND coalesce(k.invalid_entries,0)=0
            THEN g.actual_amount-g.budget_amount END AS signed_delta,
       CASE WHEN s.overlapping_months<>1 OR coalesce(k.invalid_entries,0)>0
                   OR g.budget_issues>0 OR g.budget_rows>1 THEN 'review'
            WHEN g.account_id IS NULL THEN 'no_observation'
            WHEN g.budget_rows=0 THEN 'actual_only'
            WHEN g.actual_rows=0 THEN 'budget_only'
            ELSE 'comparable' END AS comparison_status,
       s.overlapping_months,coalesce(k.invalid_entries,0) AS invalid_entries,
       coalesce(g.budget_issues,0) AS budget_issues,
       false AS approval_certified,false AS completeness_certified,false AS production_authorized
FROM scope s
LEFT JOIN grain g USING(company_id,scenario_id,period_id)
LEFT JOIN checks k USING(company_id,scenario_id,period_id)
LEFT JOIN accounting.account a ON (a.company_id,a.id)=(g.company_id,g.account_id)
ORDER BY s.company_code,s.scenario_code,s.revision,s.start_date,a.code,g.project_id,g.cost_center_id;
