"""Transactional integrity boundary for the existing pilot (RC32.1 lot 2).
Caller holds the workspace write lock and owns commit/rollback. No normalized
ledger cutover, no automatic repair, no disclosure of record data in errors.
"""
import json
from fastapi import HTTPException
from sqlalchemy import and_, func, select


def _reject():
    raise HTTPException(503, 'Registre SQL incohérent : transaction bloquée. Contrôle administrateur requis.')


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def verify_head(conn, space):
    """Check the complete current snapshot, index, latest events and checkpoint.

    Check authors across all revisions and payloads at the latest revision.
    The trusted workspace serialization lock is required.
    Return the verified row revisions; never modify or reconstruct records.
    """
    from . import collaboration as c
    wid, rev = space['id'], space['revision']
    try:
        if type(rev) is not int or rev < 0:
            _reject()
        state = json.loads(space['state'])
        expected = c.record_map(state)
        if len(expected) != sum(len(items) for items in state['rows'].values()):
            _reject()
        checkpoint = conn.execute(select(c.index_checkpoints.c.revision).where(c.index_checkpoints.c.workspace_id == wid)).scalar_one_or_none()
        if checkpoint != rev:
            _reject()
        head = conn.execute(select(c.versions.c.revision, c.versions.c.state).where(c.versions.c.workspace_id == wid).order_by(c.versions.c.revision.desc()).limit(1)).mappings().first()
        canonical_state = _canonical(state)  # validates even a byte-identical snapshot
        if not head or head['revision'] != rev or (head['state'] != space['state'] and _canonical(json.loads(head['state'])) != canonical_state):
            _reject()
        ev = c.record_events
        # History exposes older events too. Match the author at each original
        # revision, including baseline events, without loading past snapshots.
        versions = c.versions
        origin = select(versions.c.revision).where(
            versions.c.workspace_id == ev.c.workspace_id,
            versions.c.revision == ev.c.revision,
            versions.c.actor_id == ev.c.actor_id,
        ).exists()
        orphan = select(ev.c.record_id).where(
            ev.c.workspace_id == wid, ~origin
        ).limit(1)
        if conn.execute(orphan).first() is not None:
            _reject()
        latest = select(ev.c.record_id, func.max(ev.c.revision).label('latest_revision')).where(ev.c.workspace_id == wid).group_by(ev.c.record_id).subquery()
        q = select(ev.c.record_id, ev.c.revision, ev.c.form_code, ev.c.payload).join(latest, and_(ev.c.record_id == latest.c.record_id, ev.c.revision == latest.c.latest_revision)).where(ev.c.workspace_id == wid)
        events = {r['record_id']: r for r in conn.execute(q).mappings()}
        if events.keys() != expected.keys():
            _reject()
        revisions = {}
        for r in conn.execute(select(c.record_index).where(c.record_index.c.workspace_id == wid)).mappings():
            rid, rr = r['record_id'], r['revision']
            if rid not in expected or rid in revisions or type(rr) is not int or not 0 <= rr <= rev:
                _reject()
            code, row = expected[rid]
            wanted = c.record_columns(wid, code, row, rr)
            if any(r[k] != wanted[k] for k in wanted if k != 'payload'):
                _reject()
            e = events[rid]
            if e['revision'] != rr or e['form_code'] != code:
                _reject()
            # Exact equality is sufficient for the already validated payload.
            # Legacy JSON ordering/whitespace is still checked semantically.
            for payload in (r['payload'], e['payload']):
                if payload != wanted['payload'] and _canonical(json.loads(payload)) != _canonical(row):
                    _reject()
            revisions[rid] = rr
        if revisions.keys() != expected.keys():
            _reject()
        return revisions
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        _reject()


def check_revision(snapshot, events):
    """Compare the requested events to one historical version, including JSON types."""
    from . import collaboration as c
    try:
        state = json.loads(snapshot)
        records = c.record_map(state)
        if len(records) != sum(map(len, state['rows'].values())):
            raise ValueError
        for event in events:
            code, row = records[event['record_id']]
            if code != event['form_code'] or _canonical(row) != _canonical(json.loads(event['payload'])):
                raise ValueError
        return state
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise ValueError('Contenu historique incohérent.') from None


def read_revision(conn, wid, revision, events=None):
    """Caller has already locked and checked access to this workspace."""
    from . import collaboration as c
    versions = c.versions.c
    snapshot = conn.execute(select(versions.state).where(
        versions.workspace_id == wid, versions.revision == revision)).scalar_one_or_none()
    if snapshot is None:
        if events is not None:
            _reject()
        raise HTTPException(404, 'Version inconnue.')
    if events is None:
        ev = c.record_events.c
        events = conn.execute(select(ev.record_id, ev.form_code, ev.payload).where(
            ev.workspace_id == wid, ev.revision == revision)).mappings()
    try:
        return check_revision(snapshot, events)
    except ValueError:
        _reject()
