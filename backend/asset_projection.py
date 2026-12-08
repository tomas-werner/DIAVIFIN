"""RC11: fixed assets and documentary movements into the isolated recipe only.
Preserve source identity and status in the map; reset target validation to draft.
No depreciation or disposal journal entry is created by the projection.
"""
from collections import Counter
from sqlalchemy import text
from . import asset_register as assets
from . import normalized_bridge as b, legacy_normalization as legacy, analytic_projection as analytic

ASSET, MOVEMENT = assets.ASSET, assets.MOVEMENT
TABLES = (ASSET, MOVEMENT)
FIELDS = {
    ASSET: set('asset_code name category acquisition_date commissioning_date acquisition_cost residual_value useful_life_months depreciation_method opening_accumulated_depreciation opening_impairment'.split()),
    MOVEMENT: set('movement_date movement_type amount sale_proceeds reason'.split()),
}
REFERENCES = {
    ASSET: {'account_id': 'accounting.account', 'supplier_id': 'operations.party', 'project_id': 'core.project', 'cost_center_id': 'core.cost_center'},
    MOVEMENT: {'asset_id': ASSET, 'period_id': 'core.period'},
}
OPTIONAL = {ASSET: {'supplier_id', 'project_id', 'cost_center_id'}, MOVEMENT: set()}
META = {'source_type', 'validation_status', 'row_version', 'created_at', 'updated_at'}


def prepare(state, base, dimensions, cid):
    records = {r['id']: (f, r) for f, rows in state['rows'].items() for r in rows}
    known = {r['source_id']: r['table'] for r in base['rows'] + dimensions}
    out = []
    metadata = Counter()
    codes = set()
    movement_ids = set()
    reviewed = {r['id']: r for r in assets.movement_review(records, cid)}
    grouped = assets.movements(records, cid)

    def append(form, row, values, refs):
        if row['id'] in known:
            raise ValueError('RC11 identifiant immobilisation duplique.')
        out.append(dict(table=form, source_id=row['id'], source_status=row['status'],
                        sha256=legacy.sha(row), values=values, references=refs))
        known[row['id']] = form

    for form in TABLES:
        for row in state['rows'].get(form, []):
            if row.get('deleted'):
                continue
            v = row['values']
            if row.get('company') != cid:
                raise ValueError('RC11 immobilisation hors societe.')
            if any(k not in FIELDS[form] | set(REFERENCES[form]) | META and not legacy.blank(x) for k, x in v.items()):
                raise ValueError('RC11 champ immobilisation non mappe non vide : ' + form)
            for k in META:
                if not legacy.blank(v.get(k)):
                    metadata[form + '.' + k] += 1
            refs = {}
            for k, target in REFERENCES[form].items():
                rid = v.get(k)
                if legacy.blank(rid) and k in OPTIONAL[form]:
                    continue
                if not isinstance(rid, str) or known.get(rid) != target:
                    raise ValueError('RC11 reference immobilisation invalide : ' + k)
                refs[k] = rid
            if form == ASSET:
                if row.get('year') not in ('', None):
                    raise ValueError('RC11 immobilisation permanente requise.')
                if 'supplier_id' in refs:
                    supplier = records[refs['supplier_id']][1]
                    if supplier.get('year') not in ('', None) or supplier['values'].get('is_supplier') is not True:
                        raise ValueError('RC11 fournisseur explicite requis.')
                info, _ = assets.inspect_asset(records, cid, row, grouped[row['id']], with_schedule=False)
                code = legacy.exact(v, 'asset_code', 80)
                if info['issues'] or code.casefold() in codes:
                    raise ValueError('RC11 immobilisation invalide ou dupliquee.')
                codes.add(code.casefold())
                values = {k: legacy.exact(v, k, 160) for k in ('name', 'category')}
                values.update(asset_code=code, acquisition_date=b.dt(v, 'acquisition_date'),
                              commissioning_date=b.dt(v, 'commissioning_date'),
                              useful_life_months=info['months'], depreciation_method=legacy.exact(v, 'depreciation_method', 80))
                for k in ('acquisition_cost', 'residual_value', 'opening_accumulated_depreciation', 'opening_impairment'):
                    values[k] = b.amt(v, k, positive=True)
                if values['opening_accumulated_depreciation'] > values['acquisition_cost'] - values['residual_value']:
                    raise ValueError('RC11 amortissements ouverture au-dela de la base.')
            else:
                if row['id'] not in reviewed or set(reviewed[row['id']]['issues']) - {'Mouvement non approuvé'}:
                    raise ValueError('RC11 mouvement immobilisation invalide.')
                period = records[refs['period_id']][1]
                if row.get('year') != period.get('year') or not row.get('year'):
                    raise ValueError('RC11 mouvement hors exercice.')
                values = dict(movement_date=b.dt(v, 'movement_date'), movement_type=v['movement_type'],
                              amount=b.amt(v, 'amount', positive=True), sale_proceeds=b.amt(v, 'sale_proceeds', optional=True, positive=True),
                              reason=legacy.exact(v, 'reason', 2000))
                identity = (refs['asset_id'], values['movement_date'], values['movement_type'], values['amount'])
                if identity in movement_ids:
                    raise ValueError('RC11 mouvement immobilisation duplique.')
                movement_ids.add(identity)
            values.update(source_type='import', validation_status='draft')
            append(form, row, values, refs)
    return {'rows': out, 'report': {'counts': dict(Counter(r['table'] for r in out)),
            'source_metadata_not_transferred': dict(metadata), 'official_posting': False,
            'carrying_value_certified': False, 'approvals_transferred': False}}


def insert(conn, plan, ids, company, wid, revision):
    for r in plan['rows']:
        table = r['table']
        if table not in TABLES:
            raise ValueError('RC11 table immobilisation invalide.')
        v = {**r['values'], 'company_id': company, **{k: ids[sid] for k, sid in r['references'].items()}}
        target = conn.execute(text(f'INSERT INTO {table} ({",".join(v)}) VALUES ({",".join(":"+k for k in v)}) RETURNING id'), analytic.bound(conn, v)).scalar_one()
        ids[r['source_id']] = target
        conn.execute(text('INSERT INTO pilot_bridge.source_map VALUES (:w,:r,:s,:t,:i,:status,:sha)'),
                     dict(w=wid,r=revision,s=r['source_id'],t=table,i=target,status=r['source_status'],sha=r['sha256']))
