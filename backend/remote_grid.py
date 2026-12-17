"""RC22: independent paginated entry screen, constrained draft reference edits.

No new persistence, no direct SQL business writes. Every mutation uses the
existing serialized workspace transaction and its original validators.
"""
import json
from sqlalchemy import func, select
from datetime import datetime, timezone
from decimal import Decimal
import re
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, StrictInt, StrictStr
from . import collaboration as c
from . import grid_query as g
from . import account_code_policy as codes_policy
from .write_access import get_policy

router = APIRouter(prefix='/api/collab', tags=['remote-grid'])
# Explicit field contracts; no inferred write permissions from SQL metadata.
REFERENCE_FIELDS = {
    'core.establishment': ('name', 'address', 'city'),
    'core.cost_center': ('name', 'parent_id'),
    'core.project': ('name', 'start_date', 'end_date', 'budget', 'establishment_id', 'cost_center_id'),
    'operations.warehouse': ('name', 'location', 'establishment_id'),
    'operations.party': ('legal_name', 'city', 'category', 'contact_reference'),
    'operations.item': ('name', 'category'),
}
CREATE_ONLY = {
    'operations.party': ('is_customer', 'is_supplier'),
    'operations.item': ('item_type', 'unit'),
}
TYPED_FIELDS = {'account_id': 'relation', 'parent_id': 'relation', 'establishment_id': 'relation', 'cost_center_id': 'relation',
                'start_date': 'date', 'end_date': 'date', 'budget': 'amount', 'item_type': 'select',
                'is_customer': 'checkbox', 'is_supplier': 'checkbox'}
RELATION_TARGETS = {
    'operations.party': {'account_id': 'accounting.account'},
    'core.cost_center': {'parent_id': 'core.cost_center'},
    'core.project': {'establishment_id': 'core.establishment', 'cost_center_id': 'core.cost_center'},
    'operations.warehouse': {'establishment_id': 'core.establishment'},
}
STRUCTURAL_FIELDS = {'parent_id', 'establishment_id', 'cost_center_id', 'start_date', 'end_date', 'budget'}
ITEM_TYPES = ('goods', 'service', 'property', 'material', 'other')
# Match the conservative precision bound already used by pilot financial controls.
MAX_BUDGET = Decimal('900719925474.0991')
ALLOWED_ROW_KEYS = {'id', 'values', 'company', 'year', 'status', 'version', 'created', 'updated', 'deleted'}


def permissions(policy, role, form):
    family = form['family']
    acts = policy['families'].get(family, []) if policy is not None else ('create', 'edit')
    enabled = role in ('editor', 'reviewer') and form['code'] in REFERENCE_FIELDS
    return {'can_create': enabled and 'create' in acts, 'can_edit': enabled and 'edit' in acts}


def editable_row(row, company):
    v = row['values']
    # Treat legacy metadata/receipts as protected rather than interpreting it.
    return (row.get('company') == company and bool(company) and row['status'] == 'draft'
            and not row.get('deleted') and not row.get('year')
            and set(row) <= ALLOWED_ROW_KEYS and v.get('source_type') in (None, '', 'manual')
            and not v.get('source_document_id'))


def primary_account_required(state, company):
    if not state.get('rows', {}).get(codes_policy.FORM):
        return False
    policy = codes_policy.current(c.record_map(state), company)
    return policy['values']['general_length'] == policy['values']['party_length'] == 10


def field_contract(state, form, company=None):
    fields = g.form_fields(state, form['code'])
    code = form['code']
    def available(k):
        return k in fields and fields[k]['type'] == TYPED_FIELDS.get(k, 'text') and not fields[k].get('readonly')
    edit = [k for k in REFERENCE_FIELDS.get(code, ()) if available(k)]
    create = ['code', *edit, *(k for k in CREATE_ONLY.get(code, ()) if available(k))] if edit and available('code') else []
    required = {'code', 'legal_name' if code == 'operations.party' else 'name'} | set(CREATE_ONLY.get(code, ()))
    if code == codes_policy.PARTY and primary_account_required(state, company):
        required.add('account_id')
        if available('account_id'):
            create.append('account_id')
    if not required <= set(create) or any(f.get('required') and k not in create for k, f in fields.items()):
        create = []
    return fields, edit, create


def reference_eligible(row, company):
    return (bool(company) and row.get('company') == company and not row.get('year')
            and not row.get('deleted') and row.get('status') in ('draft', 'approved')
            and row['values'].get('active', True) is True
            and all(isinstance(row['values'].get(k), str) and row['values'][k].strip() for k in ('code', 'name')))


def target_record(records, rid, target, company):
    pair = records.get(rid) if isinstance(rid, str) else None
    if not pair or pair[0] != target or not reference_eligible(pair[1], company):
        raise HTTPException(422, 'Reference absente, inactive, archivee, hors societe ou non admissible.')
    return pair[1]


def validate_center_chain(records, start, company, forbidden=None):
    seen = {forbidden} if forbidden else set()
    while start not in (None, ''):
        row = target_record(records, start, 'core.cost_center', company)
        if start in seen:
            raise HTTPException(422, 'Cycle dans la hierarchie des centres de couts.')
        seen.add(start)
        start = row['values'].get('parent_id')


def validate_structure(code, row, records):
    v = row['values']; company = row['company']
    for key, target in RELATION_TARGETS.get(code, {}).items():
        rid = v.get(key)
        if rid not in (None, ''):
            target_record(records, rid, target, company)
            if target == 'core.cost_center':
                validate_center_chain(records, rid, company, row['id'] if code == target else None)
    if code == codes_policy.PARTY and v.get('account_id'):
        account = records[v['account_id']][1]
        role = codes_policy.collective_role(account, company)
        if not role or v.get('is_' + role) is not True:
            raise HTTPException(422, 'Choisir un compte collectif compatible avec le rôle du tiers.')
    if code == 'core.project':
        dates = [v.get('start_date'), v.get('end_date')]
        for d in dates:
            if d not in (None, '') and g.typed('date', d) is None:
                raise HTTPException(422, 'Date de projet invalide.')
        if all(dates) and dates[0] > dates[1]:
            raise HTTPException(422, 'Les dates du projet sont inversees.')


def referenced_rows(records, ids):
    # Conservative: include archived records and nested/custom values. A text
    # value equal to an ID may also block; never infer or rewrite a link.
    found = set()
    if not ids:
        return found
    for rid, (_, row) in records.items():
        stack = [row['values']]
        while stack:
            v = stack.pop()
            if isinstance(v, str) and v != rid and v in ids:
                found.add(v)
            elif isinstance(v, dict):
                stack.extend(v.values())
            elif isinstance(v, list):
                stack.extend(v)
        if found == ids:
            break
    return found


@router.get('/workspaces/{wid}/remote-grid/schema')
def schema(wid: str, user=Depends(c.require_user)):
    return workspace_schema(wid, user)


def _activity(conn, wid):
    # Only for the full-access form centre. No values, account names or row IDs.
    col = c.record_index.c
    group = (col.form_code, col.fiscal_year_id, col.deleted, col.status)
    query = select(*group, func.count(), func.max(col.revision)).where(
        col.workspace_id == wid).group_by(*group)
    counts = {}
    for code, year, deleted, status, count, revision in conn.execute(query):
        if code in c.PERMANENT_FORMS:
            year = None
        entry = counts.setdefault(code, {}).setdefault(year, {
            'year': year, 'active': 0, 'archived': 0, 'last_revision': 0,
            'draft': 0, 'submitted': 0, 'reviewed': 0, 'approved': 0})
        if deleted:
            entry['archived'] += count
        else:
            entry['active'] += count
            entry[status] += count
        entry['last_revision'] = max(entry['last_revision'], revision)
    return counts


def workspace_schema(wid, user, *, include_activity=False):
    with c.engine().begin() as conn:
        space, role = c.indexed_read(conn, wid, user)
        state = json.loads(space['state'])
        policy = get_policy(conn, wid, user['id'])
        activity = _activity(conn, wid) if include_activity else {}
        forms = []
        for form in [*g.catalog()['forms'], *state['customForms']]:
            fields, edit, create = field_contract(state, form, space['company_id'])
            rights = permissions(policy, role, form)
            forms.append({'code': form['code'], 'label': form['label'], 'family': form['family'],
                'company': bool(form.get('company')), 'permanent': form['code'] in c.PERMANENT_FORMS,
                'fields': [{'key': k, 'label': f['label'], 'type': f['type'], 'required': bool(f.get('required')),
                            'editable': k in edit, 'creatable': k in create,
                            'create_required': bool(f.get('required')) or (form['code'] == codes_policy.PARTY
                                and (k in CREATE_ONLY[codes_policy.PARTY] or k == 'account_id' and k in create)),
                            'operators': sorted(g.operations(f['type'])),
                            'reference_target': RELATION_TARGETS.get(form['code'], {}).get(k) if k in create or k in edit else None,
                            'structural': k in STRUCTURAL_FIELDS,
                            'options': list(ITEM_TYPES) if form['code'] == 'operations.item' and k == 'item_type' else None} for k, f in fields.items()],
                'can_create': bool(space['company_id']) and rights['can_create'] and bool(create),
                'can_edit': bool(space['company_id']) and rights['can_edit'] and bool(edit)})
            if include_activity:
                forms[-1]['activity'] = sorted(activity.get(form['code'], {}).values(),
                                                key=lambda x: x['year'] or '')
        years = [{'id': r['id'], 'label': str(r['values'].get('label') or r['id'])} for r in state['rows'].get('core.fiscal_year', [])
                 if not r.get('deleted') and r.get('company') == space['company_id']]
        return {'workspace_revision': space['revision'], 'label': space['label'], 'role': role,
                'company_id': space['company_id'], 'forms': forms, 'years': years}


class Change(BaseModel):
    model_config = {'extra': 'forbid'}
    record_id: StrictStr | None = Field(default=None, min_length=1, max_length=128)
    expected_revision: StrictInt | None = Field(default=None, ge=0, le=2147483646)
    values: dict[str, StrictStr | None] = Field(min_length=1, max_length=8)


class Batch(BaseModel):
    model_config = {'extra': 'forbid'}
    form_code: StrictStr = Field(min_length=1, max_length=200)
    expected_workspace_revision: StrictInt = Field(ge=0, le=2147483646)
    changes: list[Change] = Field(min_length=1, max_length=100)


def typed_values(fields, supplied, allowed):
    if not set(supplied) <= set(allowed):
        raise HTTPException(422, 'Champ protégé ou hors contrat de saisie distante.')
    out = {}
    for key, value in supplied.items():
        typ = fields[key]['type']
        if value is not None and (len(value) > (80 if key == 'code' else 500) or any(ord(x) < 32 or ord(x) == 127 for x in value)):
            raise HTTPException(422, 'Texte invalide ou trop long.')
        if fields[key].get('required') and (value is None or not value.strip()):
            raise HTTPException(422, 'Champ obligatoire manquant : '+key)
        if key == 'code' and (not value or value != value.strip()):
            raise HTTPException(422, 'Le code ne peut pas commencer ou finir par un espace.')
        if typ == 'text':
            if key in ('name', 'legal_name') and value is not None and (len(value) > 200 or value != value.strip()):
                raise HTTPException(422, 'Libelle: 200 caracteres maximum, sans espaces externes.')
            if key == 'city' and value is not None and len(value) > 200:
                raise HTTPException(422, 'Ville: 200 caracteres maximum.')
            if key == 'unit' and value is not None and (not value.strip() or value != value.strip() or len(value) > 80):
                raise HTTPException(422, 'Unite invalide.')
        elif typ == 'checkbox':
            if value not in ('true', 'false'):
                raise HTTPException(422, 'Choisir explicitement Oui ou Non.')
            value = value == 'true'
        elif value not in (None, ''):
            if typ == 'amount':
                if not re.fullmatch(r'[0-9]{1,12}(?:[.,][0-9]{1,4})?', value):
                    raise HTTPException(422, 'Budget positif: quatre decimales maximum, sans exposant.')
                value = value.replace(',', '.')
                if Decimal(value) > MAX_BUDGET:
                    raise HTTPException(422, 'Budget hors limite de precision du pilote.')
            elif typ == 'date' and g.typed('date', value) is None:
                raise HTTPException(422, 'Date ISO invalide (AAAA-MM-JJ).')
            elif typ == 'select' and value not in ITEM_TYPES:
                raise HTTPException(422, 'Type article non reconnu.')
            elif typ == 'relation' and (len(value) > 128 or value != value.strip()):
                raise HTTPException(422, 'Identifiant de reference invalide.')
        elif typ in ('amount', 'date', 'relation', 'select'):
            value = None
        out[key] = value
    return out


class ReferenceQuery(BaseModel):
    model_config = {'extra': 'forbid'}
    form_code: StrictStr = Field(min_length=1, max_length=200)
    field: StrictStr = Field(min_length=1, max_length=80)
    expected_workspace_revision: StrictInt = Field(ge=0, le=2147483646)
    q: StrictStr = Field(default='', max_length=120)
    offset: StrictInt = Field(default=0, ge=0, le=30000)
    limit: StrictInt = Field(default=30, ge=1, le=100)


@router.post('/workspaces/{wid}/remote-grid/references')
def references(wid: str, body: ReferenceQuery, request: Request, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space, role = c.indexed_read(conn, wid, user)
        c.lock_accounts(conn, user['id'])
        c.live_session(conn, request, user)
        if space['revision'] != body.expected_workspace_revision:
            raise HTTPException(409, 'Dossier modifie : actualiser avant de choisir une reference.')
        target = RELATION_TARGETS.get(body.form_code, {}).get(body.field)
        if not target:
            raise HTTPException(422, 'Relation hors contrat.')
        state = json.loads(space['state'])
        form = next(f for f in g.catalog()['forms'] if f['code'] == body.form_code)
        _, edit, create = field_contract(state, form, space['company_id'])
        rights = permissions(get_policy(conn, wid, user['id']), role, form)
        if not ((body.field in edit and rights['can_edit']) or (body.field in create and rights['can_create'])):
            raise HTTPException(403, 'Choix de reference non autorise.')
        candidates = state['rows'].get(target, [])
        if len(candidates) > g.MAX_CANDIDATES:
            raise HTTPException(413, 'Referentiel trop volumineux pour cette recette.')
        q = g.normalize(body.q.strip())
        items = []
        for row in candidates:
            if not reference_eligible(row, space['company_id']):
                continue
            code = row['values'].get('code'); name = row['values'].get('name')
            if not isinstance(code, str) or not code.strip() or not isinstance(name, str) or not name.strip():
                continue
            if q and not any(q in g.normalize(x) for x in (code, name, row['id'])):
                continue
            item = {'id': row['id'], 'code': code, 'label': name, 'status': row['status']}
            if target == codes_policy.ACCOUNT:
                party_role = codes_policy.collective_role(row, space['company_id'])
                if not party_role:
                    continue
                item['party_role'] = party_role
            items.append(item)
        items.sort(key=lambda r: (g.normalize(r['code']), r['id']))
        return {'workspace_revision': space['revision'], 'target': target, 'total': len(items),
                'offset': body.offset, 'limit': body.limit, 'items': items[body.offset:body.offset+body.limit]}


@router.post('/workspaces/{wid}/remote-grid/batch', dependencies=[Depends(c.write_guard)])
def batch(wid: str, body: Batch, request: Request, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space, role = c.lock_workspace(conn, wid, user)
        c.lock_accounts(conn, user['id'])  # workspace, then account: same lock order as membership updates
        c.live_session(conn, request, user)
        if role not in ('editor', 'reviewer'):
            raise HTTPException(403, 'Lecture seule.')
        if space['revision'] != body.expected_workspace_revision:
            raise HTTPException(409, 'Dossier modifié : relire la page avant tout nouvel enregistrement.')
        revisions = c.ensure_record_index(conn, space)
        state = json.loads(space['state'])
        form = next((f for f in g.catalog()['forms'] if f['code'] == body.form_code), None)
        if form is None or body.form_code not in REFERENCE_FIELDS or not space['company_id']:
            raise HTTPException(422, 'Utiliser le formulaire ou service spécialisé existant.')
        fields, edit, create = field_contract(state, form, space['company_id'])
        rights = permissions(get_policy(conn, wid, user['id']), role, form)
        items = state['rows'].setdefault(body.form_code, [])
        current = c.record_map(state)
        possible_structural_edits = {x.record_id for x in body.changes if x.record_id and set(x.values) & STRUCTURAL_FIELDS}
        original_references = referenced_rows(current, possible_structural_edits)
        codes = {r['values']['code'].casefold() for r in items if not r.get('deleted') and isinstance(r['values'].get('code'), str)}
        seen = set(); changed = []; created = []; structural_edits = set(); structural_checks = set()
        stamp = datetime.now(timezone.utc).isoformat()
        for item in body.changes:
            rid = item.record_id
            if rid is None:
                if item.expected_revision is not None:
                    raise HTTPException(422, 'Une nouvelle ligne ne porte pas de révision.')
                if not rights['can_create']:
                    raise HTTPException(403, 'Création non autorisée.')
                values = typed_values(fields, item.values, create)
                if not values.get('code') or any(f.get('required') and (k not in values or values[k] in (None, '')) for k, f in fields.items()):
                    raise HTTPException(422, 'Compléter les champs obligatoires dans le formulaire spécialisé.')
                if values['code'].casefold() in codes:
                    raise HTTPException(422, 'Code actif déjà utilisé dans ce référentiel.')
                codes.add(values['code'].casefold())
                if body.form_code == 'operations.party' and (not all(k in values for k in CREATE_ONLY[body.form_code]) or not (values['is_customer'] or values['is_supplier'])):
                    raise HTTPException(422, 'Choisir explicitement les roles et au moins un role pour le tiers.')
                if body.form_code == codes_policy.PARTY and 'account_id' in create:
                    if not codes_policy.exact(values['code'], 10):
                        raise HTTPException(422, 'Le code tiers doit contenir exactement dix chiffres en texte.')
                    if not values.get('account_id'):
                        raise HTTPException(422, 'Choisir le compte collectif principal du tiers.')
                if body.form_code == 'operations.item' and not values.get('unit'):
                    values['unit'] = 'unit'
                rid = str(uuid4())
                values['source_type'] = 'manual'
                if 'active' in fields: values['active'] = True
                items.append(dict(id=rid, values=values, company=space['company_id'], year='', status='draft',
                                  version=1, created=stamp, updated=stamp))
                created.append(rid)
                structural_checks.add(rid)
            else:
                if not rights['can_edit']:
                    raise HTTPException(403, 'Modification non autorisée.')
                if rid in seen:
                    raise HTTPException(422, 'Ligne répétée dans le lot.')
                seen.add(rid)
                pair = current.get(rid)
                if not pair or pair[0] != body.form_code:
                    raise HTTPException(404, 'Ligne inconnue dans ce formulaire.')
                row = pair[1]
                if not editable_row(row, space['company_id']):
                    raise HTTPException(422, 'Ligne archivée, importée, contrôlée ou hors périmètre.')
                if item.expected_revision is None or item.expected_revision != revisions.get(rid):
                    raise HTTPException(409, 'Révision de ligne périmée : lot annulé.')
                delta = typed_values(fields, item.values, edit)
                # No-op does not create an audit event; untouched keys retain exact stored values.
                if all(k in row['values'] and row['values'][k] == v for k, v in delta.items()):
                    continue
                if type(row.get('version')) is not int or not 1 <= row['version'] < 2147483646:
                    raise HTTPException(422, 'Version historique invalide : utiliser le contrôle spécialisé.')
                if any(k in STRUCTURAL_FIELDS and row['values'].get(k) != v for k, v in delta.items()):
                    if row['values'].get('source_type') != 'manual' or not reference_eligible(row, space['company_id']):
                        raise HTTPException(422, 'Champs structurels reserves aux brouillons actifs de provenance manuelle explicite.')
                    structural_edits.add(rid)
                    structural_checks.add(rid)
                row['values'].update(delta)
                row['version'] += 1
                row['updated'] = stamp
            changed.append(rid)
            state['audit'].insert(0, dict(time=stamp, action='saisie distante', target=body.form_code, id=rid,
                                        detail='Lot de brouillons', company=space['company_id'], year=''))
        if not changed:
            return {'revision': space['revision'], 'changed': [], 'created': [], 'unchanged': True}
        final_records = c.record_map(state)
        if original_references & structural_edits or referenced_rows(final_records, structural_edits):
            raise HTTPException(422, 'Axe deja reference : modifier sa structure via le service specialise.')
        for rid in structural_checks:
            code, row = final_records[rid]
            validate_structure(code, row, final_records)
        result = c.commit_workspace(conn, space, role, user, state)
        # Never return the entire dossier to the remote screen.
        return {'revision': result['revision'], 'changed': changed, 'created': created,
                'row_revisions': {rid: result['row_revisions'][rid] for rid in changed}}
