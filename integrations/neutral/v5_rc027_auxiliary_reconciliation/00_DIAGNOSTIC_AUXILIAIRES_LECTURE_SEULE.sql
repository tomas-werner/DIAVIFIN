-- RC02.7: diagnostic candidate, read only. PostgreSQL execution not verified.
-- Branch de recette uniquement. No DDL or DML. No certification of balances.
-- Use a restricted role and verify RLS/company scope before running.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
-- Net debit-credit by account/auxiliary for valid posted lines. All visible
-- periods included; not an as-of statement and not matched to commercial sources.
SELECT l.company_id, a.code AS account_code, l.auxiliary_code,
       count(*) AS line_count, sum(l.debit) AS debit, sum(l.credit) AS credit,
       sum(l.debit-l.credit) AS net_debit_credit
FROM accounting.journal_line l
JOIN accounting.journal_entry e ON e.company_id=l.company_id AND e.id=l.entry_id
JOIN accounting.account a ON a.company_id=l.company_id AND a.id=l.account_id
WHERE e.posting_state='posted' AND e.validation_status='validated'
  AND l.validation_status='validated' AND e.deleted_at IS NULL AND l.deleted_at IS NULL
  AND (a.code LIKE '3421%' OR a.code LIKE '4421%' OR a.code LIKE '4411%' OR a.code LIKE '3411%')
GROUP BY l.company_id,a.code,l.auxiliary_code
ORDER BY l.company_id,a.code,l.auxiliary_code;
-- Exceptions: posted/validated control-account lines with missing auxiliaries,
-- or a mismatch of journal/line status, including soft-deleted lines.
SELECT l.company_id,l.id AS line_id,l.entry_id,a.code AS account_code,
       CASE WHEN e.id IS NULL THEN 'missing_header'
            WHEN e.posting_state IS DISTINCT FROM 'posted' OR e.validation_status IS DISTINCT FROM 'validated'
              OR l.validation_status IS DISTINCT FROM 'validated' OR e.deleted_at IS NOT NULL OR l.deleted_at IS NOT NULL THEN 'status_conflict'
            WHEN nullif(btrim(l.auxiliary_code),'') IS NULL THEN 'missing_auxiliary'
            ELSE 'review' END AS issue
FROM accounting.journal_line l
LEFT JOIN accounting.journal_entry e ON e.company_id=l.company_id AND e.id=l.entry_id
JOIN accounting.account a ON a.company_id=l.company_id AND a.id=l.account_id
WHERE (a.code LIKE '3421%' OR a.code LIKE '4421%' OR a.code LIKE '4411%' OR a.code LIKE '3411%')
  AND (e.posting_state='posted' OR e.validation_status='validated' OR l.validation_status='validated')
  AND (e.id IS NULL OR e.posting_state IS DISTINCT FROM 'posted' OR e.validation_status IS DISTINCT FROM 'validated'
       OR l.validation_status IS DISTINCT FROM 'validated' OR e.deleted_at IS NOT NULL OR l.deleted_at IS NOT NULL OR nullif(btrim(l.auxiliary_code),'') IS NULL)
ORDER BY l.company_id,l.id;
ROLLBACK;
