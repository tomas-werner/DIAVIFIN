-- RC07.3 independent arithmetic cross-check, not a validator or writer.
-- Run between the existing proposal BEGIN and ROLLBACK on disposable CI.
-- Input must first be reconstructed by certificate_source and validated by
-- the complete Python engine. This function does not establish source
-- completeness, authorization, signed documents, tax policy or historical seals.
-- No table writes, public grant, production approval or invoice reconciliation.
CREATE FUNCTION market_rc073.amounts_crosscheck(p_inputs jsonb)
RETURNS jsonb LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog AS $fn$
WITH revisions AS (
 SELECT (r->>'revision_no')::integer AS rev, r->'items' AS items
 FROM jsonb_array_elements(p_inputs->'revisions') r
), items AS (
 SELECT r.rev,i->>'item_code' AS item_code,
 (i->>'contracted_quantity')::numeric AS quantity,
 (i->>'unit_price_ht')::numeric AS price,
 (i->>'tax_fraction')::numeric AS rate
 FROM revisions r CROSS JOIN LATERAL jsonb_array_elements(r.items) i
), heads AS (
 SELECT (c->>'certificate_no')::integer AS no,(c->>'revision_no')::integer AS rev,
 c->'lines' AS lines,c->'adjustments' AS adjustments
 FROM jsonb_array_elements(p_inputs->'certificates') c
), raw_lines AS (
 SELECT h.no,h.rev,l->>'item_code' AS item_code,(l->>'period_quantity')::numeric AS quantity
 FROM heads h CROSS JOIN LATERAL jsonb_array_elements(h.lines) l
), valued AS (
 SELECT l.*,round(l.quantity*i.price,2) AS ht,
 round(round(l.quantity*i.price,2)*i.rate,2) AS vat
 FROM raw_lines l JOIN items i USING(rev,item_code)
), line_totals AS (
 SELECT no,sum(ht) AS base_ht,sum(vat) AS base_tax FROM valued GROUP BY no
), adjustments AS (
 SELECT h.no,a->>'kind' AS kind,(a->>'amount_ht')::numeric AS ht,
 (a->>'amount_tax')::numeric AS vat,(a->>'settlement_ttc')::numeric AS cash
 FROM heads h CROSS JOIN LATERAL jsonb_array_elements(h.adjustments) a
), adjust_totals AS (
 SELECT no,
 coalesce(sum(CASE kind WHEN 'price_increase' THEN ht WHEN 'price_decrease' THEN -ht END),0) AS ph,
 coalesce(sum(CASE kind WHEN 'price_increase' THEN vat WHEN 'price_decrease' THEN -vat END),0) AS pt,
 coalesce(sum(cash) FILTER(WHERE kind='retention_withheld'),0) AS withheld,
 coalesce(sum(cash) FILTER(WHERE kind='retention_released'),0) AS released,
 coalesce(sum(cash) FILTER(WHERE kind='advance_recovery'),0) AS recovery,
 coalesce(sum(cash) FILTER(WHERE kind='penalty'),0) AS penalty,
 coalesce(sum(cash) FILTER(WHERE kind='other_deduction'),0) AS deduction,
 coalesce(sum(cash) FILTER(WHERE kind='other_addition'),0) AS addition
 FROM adjustments GROUP BY no
), period AS (
 SELECT h.no,coalesce(l.base_ht,0) AS base_ht,coalesce(l.base_tax,0) AS base_tax,
 coalesce(a.ph,0) AS ph,coalesce(a.pt,0) AS pt,
 coalesce(a.withheld,0) AS withheld,coalesce(a.released,0) AS released,
 coalesce(a.recovery,0) AS recovery,coalesce(a.penalty,0) AS penalty,
 coalesce(a.deduction,0) AS deduction,coalesce(a.addition,0) AS addition
 FROM heads h LEFT JOIN line_totals l USING(no) LEFT JOIN adjust_totals a USING(no)
), amounts AS (
 SELECT *,base_ht+ph AS certified_ht,base_tax+pt AS tax,
 base_ht+ph+base_tax+pt AS gross_ttc,
 base_ht+ph+base_tax+pt-withheld+released-recovery-penalty-deduction+addition AS net
 FROM period
), cumul AS (
 SELECT *,sum(base_ht) OVER w AS cumulative_base,
 sum(certified_ht) OVER w AS cumulative_certified,
 sum(tax) OVER w AS cumulative_tax,sum(net) OVER w AS cumulative_net,
 sum(withheld-released) OVER w AS retention
 FROM amounts WINDOW w AS (ORDER BY no ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
), revision_totals AS (
 SELECT rev,sum(round(quantity*price,2)) AS ht,
 sum(round(round(quantity*price,2)*rate,2)) AS tax FROM items GROUP BY rev
), used AS (
 SELECT item_code,sum(quantity) AS qty FROM raw_lines GROUP BY item_code
), remaining AS (
 SELECT sum(round((i.quantity-coalesce(u.qty,0))*i.price,2)) AS ht
 FROM items i LEFT JOIN used u USING(item_code) WHERE i.rev=(SELECT max(rev) FROM revisions)
), paid AS (
 SELECT coalesce(sum((a->>'amount_ttc')::numeric),0) AS amount
 FROM jsonb_array_elements(p_inputs->'advances') a
), totals AS (
 SELECT coalesce(sum(base_ht),0) AS base_ht,coalesce(sum(certified_ht),0) AS certified_ht,
 coalesce(sum(tax),0) AS tax,coalesce(sum(net),0) AS net,
 coalesce(sum(withheld-released),0) AS retention,coalesce(sum(recovery),0) AS recovery
 FROM amounts
)
SELECT jsonb_build_object(
 'schema','diavifin.market-certificate.sql-crosscheck.v1',
 'currency',p_inputs->>'currency',
 'arithmetic_only',true,'approval_authorized',false,'production_authorized',false,
 'line_count',(SELECT count(*) FROM raw_lines),
 'matched_line_count',(SELECT count(*) FROM valued),
 'initial_contract_ht',round(initial.ht,2)::text,'initial_contract_tax',round(initial.tax,2)::text,
 'current_contract_ht',round(latest.ht,2)::text,'current_contract_tax',round(latest.tax,2)::text,
 'current_contract_ttc',round(latest.ht+latest.tax,2)::text,
 'contract_change_ht',round(latest.ht-initial.ht,2)::text,
 'remaining_quantity_estimate_ht',round(coalesce(remaining.ht,0),2)::text,
 'cumulative_base_ht',round(t.base_ht,2)::text,
 'cumulative_certified_ht',round(t.certified_ht,2)::text,
 'cumulative_tax',round(t.tax,2)::text,'cumulative_net_to_pay',round(t.net,2)::text,
 'retention_outstanding',round(t.retention,2)::text,
 'advance_outstanding',round(paid.amount-t.recovery,2)::text,
 'certificates',coalesce((SELECT jsonb_agg(jsonb_build_object(
   'certificate_no',no,'base_ht',round(base_ht,2)::text,
   'price_adjustment_ht',round(ph,2)::text,'price_adjustment_tax',round(pt,2)::text,
   'certified_ht',round(certified_ht,2)::text,'tax',round(tax,2)::text,
   'gross_ttc',round(gross_ttc,2)::text,'net_to_pay',round(net,2)::text,
   'retention_withheld',round(withheld,2)::text,'retention_released',round(released,2)::text,
   'retention_outstanding',round(retention,2)::text,'advance_recovery',round(recovery,2)::text,
   'penalties',round(penalty,2)::text,'other_deduction',round(deduction,2)::text,
   'other_addition',round(addition,2)::text,'cumulative_base_ht',round(cumulative_base,2)::text,
   'cumulative_certified_ht',round(cumulative_certified,2)::text,
   'cumulative_tax',round(cumulative_tax,2)::text,'cumulative_net_to_pay',round(cumulative_net,2)::text
  ) ORDER BY no) FROM cumul),'[]'::jsonb)
 )
FROM totals t CROSS JOIN paid CROSS JOIN remaining
CROSS JOIN revision_totals initial CROSS JOIN revision_totals latest
WHERE initial.rev=(SELECT min(rev) FROM revisions) AND latest.rev=(SELECT max(rev) FROM revisions)
$fn$;
REVOKE ALL ON FUNCTION market_rc073.amounts_crosscheck(jsonb) FROM PUBLIC;
-- Next gate: compare this result with the Python workpaper on the same
-- authorized snapshot; reject discrepancies. Equality is necessary, not
-- sufficient, for any future submission/decision service.
