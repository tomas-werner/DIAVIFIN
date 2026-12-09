"""RC22: portable personal grid layouts, validated against the standard catalogue.

No business data, row IDs, filter values, permissions or credentials in a layout.
The HTTP endpoint validates only; it does not persist preferences in the pilot.
"""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictBool, StrictInt, StrictStr, field_validator
from . import collaboration as c, grid_query as g

router = APIRouter(prefix='/api/collab', tags=['grid-preferences'])
MAX_VIEWS = 12


class StrictModel(BaseModel):
    model_config = {'extra': 'forbid', 'strict': True}


class Layout(StrictModel):
    widths: dict[StrictStr, StrictInt] = Field(max_length=100)
    pin: StrictInt = Field(ge=0, le=3)
    quality: StrictBool


class View(StrictModel):
    name: StrictStr = Field(min_length=1, max_length=60)
    columns: list[StrictStr] = Field(min_length=1, max_length=100)
    limit: Literal[15, 30, 60, 100]
    sort: StrictStr = Field(max_length=100)
    descending: StrictBool
    layout: Layout

    @field_validator('limit', mode='before')
    @classmethod
    def strict_limit(cls, value):
        if type(value) is not int:
            raise ValueError('Pagination invalide.')
        return value


class Bundle(StrictModel):
    version: Literal[1]
    form_code: StrictStr = Field(min_length=1, max_length=200)
    view: View

    @field_validator('version', mode='before')
    @classmethod
    def strict_version(cls, value):
        if type(value) is not int:
            raise ValueError('Version invalide.')
        return value


class Validation(StrictModel):
    expected_workspace_revision: StrictInt = Field(ge=0, le=2147483646)
    bundle: Bundle


def standard_form(code):
    form = next((f for f in g.catalog()['forms'] if f['code'] == code), None)
    if form is None:
        raise ValueError('Seuls les formulaires standards sont portables.')
    return form


def validate_bundle(raw):
    if isinstance(raw, dict) and type(raw.get('version')) is not int:
        raise ValueError('Version de modele invalide.')
    b = Bundle.model_validate(raw)
    v = b.view
    fields = {f['key']: f for f in standard_form(b.form_code)['fields']}
    if v.name != v.name.strip() or any(ord(x) < 32 or ord(x) == 127 for x in v.name):
        raise ValueError('Nom de vue invalide.')
    if v.name in ('__proto__', 'constructor', 'prototype'):
        raise ValueError('Nom de vue reserve.')
    if len(set(v.columns)) != len(v.columns) or not set(v.columns) <= fields.keys():
        raise ValueError('Colonnes inconnues ou dupliquees.')
    if not set(v.layout.widths) <= fields.keys() or any(not 90 <= w <= 420 for w in v.layout.widths.values()):
        raise ValueError('Largeurs invalides.')
    if v.sort and (v.sort not in fields or fields[v.sort]['type'] not in g.SUPPORTED):
        raise ValueError('Tri incompatible.')
    if not v.sort and v.descending:
        raise ValueError('Tri descendant sans colonne.')
    return b.model_dump()


@router.post('/workspaces/{wid}/grid-preferences/validate', dependencies=[Depends(c.write_guard)])
def validate(wid: str, body: Validation, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space, _ = c.indexed_read(conn, wid, user)
        if space['revision'] != body.expected_workspace_revision:
            raise HTTPException(409, 'Dossier modifie. Actualiser le registre.')
        try:
            bundle = validate_bundle(body.bundle.model_dump())
        except ValueError:
            raise HTTPException(422, 'Disposition non conforme au catalogue standard.') from None
        return {'bundle': bundle, 'workspace_revision': space['revision'], 'persisted': False}
