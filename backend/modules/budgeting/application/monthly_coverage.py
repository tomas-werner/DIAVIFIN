"""Matrix for the validated monthly budget snapshot. Never infer a missing amount."""
from decimal import Decimal


def build(months, lines, references):
    """Use record IDs for grouping, even if reference codes have identical labels."""
    positions = {key: pos for pos, (key, _) in enumerate(months)}
    groups = {}
    zeros = 0
    for row in lines:
        v = row['values']
        key = (v['plan_type'], v['account_id'], v.get('project_id') or None,
               v.get('cost_center_id') or None)
        pos = positions[v['period_id']]
        if key not in groups:
            groups[key] = [None] * len(months)
        amounts = groups[key]
        if amounts[pos] is not None:
            raise ValueError('Duplicate budget cell')
        amount = Decimal(str(v['amount']))
        amounts[pos] = amount
        zeros += int(amount == 0)

    def signed(amount):
        # The pilot permits four decimal places. Preserve every digit.
        return format(amount, '.2f') if amount == amount.quantize(Decimal('.01')) else format(amount, 'f')

    def ref(rid):
        return references[rid]['code'] if rid else None

    rows = []
    for (plan, account, project, center), amounts in groups.items():
        rows.append(dict(plan_type=plan, account_id=account, account_code=ref(account),
                         account_name=references[account].get('name'),
                         project_id=project, project_code=ref(project),
                         cost_center_id=center, cost_center_code=ref(center),
                         amounts=[None if a is None else signed(a) for a in amounts],
                         missing=amounts.count(None),
                         entered_total=signed(sum(a for a in amounts if a is not None))))
    rows.sort(key=lambda r: tuple(r[k] or '' for k in (
        'plan_type', 'account_code', 'project_code', 'cost_center_code',
        'account_id', 'project_id', 'cost_center_id')))
    return dict(months=[month for _, month in months], rows=rows,
                missing_cells=sum(r['missing'] for r in rows),
                incomplete_rows=sum(bool(r['missing']) for r in rows),
                explicit_zeros=zeros, coverage_certified=False)
