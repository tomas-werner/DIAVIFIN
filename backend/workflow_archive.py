"""One private work-log and review-history batch in disposable PostgreSQL.

Only existing active company members may be referenced. A historical transition
is documentary evidence. Never replay it against the current business record.
"""
from functools import partial

from sqlalchemy import text

from . import archive_projection, combined_transaction_rehearsal as combined
from . import identity_migration as logs, review_migration as reviews, unified_read
from .normalized_bridge import state_digest


COMPONENTS = {'work_log': logs, 'review_history': reviews}
REGISTRY = 'pilot_bridge.workflow_identity'
GUARD = 'pilot_bridge.reject_workflow_identity_mutation'


def _plans(snap, workspace, bindings):
    if not isinstance(bindings, dict) or set(bindings) != set(COMPONENTS):
        raise ValueError('Both explicit identity bindings are required')
    plans = {key: module.prepare(snap, workspace, bindings[key])
             for key, module in COMPONENTS.items()}
    combined.check_identity_pairs(plans)
    for plan in plans.values():
        counts = plan['report']['counts']
        if len(plan['rows']) + counts.get('archived_preserve', 0) != counts.get('source_rows', 0):
            raise ValueError('Unresolved active work log or unsupported review event')
    if not any(p['rows'] for p in plans.values()):
        raise ValueError('No eligible workflow history')
    return plans


def _resolve(conn, plans):
    resolved = {key: module.target_values(conn, plans[key]) for key, module in COMPONENTS.items()}
    if len({company for company, _ in resolved.values()}) != 1:
        raise ValueError('Workflow company mismatch')
    return resolved


def _origin(key, plan, row, company):
    workspace = plan['workspace_id']
    if key == 'work_log':
        link = plan['links'][row['directory_id']]
        actor, subject = link['pilot_user_id'], link['external_subject']
        digest, native = row['sha256'], None
    else:
        actor = row['pilot_user_id']
        subject = plan['links'][actor]
        digest, native = row['source_sha256'], row['native_revision']
    return dict(workspace_id=workspace, company_id=company, kind=key,
                source_token=state_digest([workspace, key, row['source_id']]),
                binding_token=state_digest([workspace, actor, subject]),
                source_revision=plan['revision'], state_sha256=plan['source_state_sha256'],
                source_sha256=digest, event_revision=native)


def _write(conn, plans, resolved):
    mappings = []
    for key, module in COMPONENTS.items():
        company, values = resolved[key]
        inserted = module._insert_synthetic(conn, company, values)
        # Each insert returns its own id and original bound object. Identical
        # entries on the same day must retain separate source identities.
        for row, value, (target, bound) in zip(plans[key]['rows'], values, inserted.items(), strict=True):
            if bound is not value:
                raise ValueError('Workflow insertion identity mismatch')
            mappings.append(dict(**_origin(key, plans[key], row, company),
                                 log_id=target if key == 'work_log' else None,
                                 review_id=target if key == 'review_history' else None))
    conn.execute(text(f"""CREATE TABLE {REGISTRY} (
        workspace_id text NOT NULL, company_id bigint NOT NULL, kind text NOT NULL,
        source_token text NOT NULL CHECK(length(source_token)=64),
        binding_token text NOT NULL CHECK(length(binding_token)=64),
        source_revision bigint NOT NULL CHECK(source_revision>=0),
        state_sha256 text NOT NULL CHECK(length(state_sha256)=64),
        source_sha256 text NOT NULL CHECK(length(source_sha256)=64),
        event_revision bigint, log_id bigint, review_id bigint,
        PRIMARY KEY(workspace_id,kind,source_token),
        UNIQUE(company_id,log_id), UNIQUE(company_id,review_id),
        CHECK ((kind='work_log' AND log_id IS NOT NULL AND review_id IS NULL AND event_revision IS NULL)
            OR (kind='review_history' AND log_id IS NULL AND review_id IS NOT NULL
                AND event_revision IS NOT NULL AND event_revision BETWEEN 1 AND source_revision)),
        FOREIGN KEY(workspace_id,company_id) REFERENCES pilot_bridge.projection_manifest(workspace_id,company_id),
        FOREIGN KEY(company_id,log_id) REFERENCES workflow.work_log(company_id,id),
        FOREIGN KEY(company_id,review_id) REFERENCES workflow.review_event(company_id,id))"""))
    conn.execute(text('REVOKE ALL ON ' + REGISTRY + ' FROM PUBLIC'))
    columns = tuple(mappings[0])
    conn.execute(text('INSERT INTO ' + REGISTRY + ' (' + ','.join(columns) + ') VALUES ('
                      + ','.join(':'+k for k in columns) + ')'), mappings)
    conn.execute(text('CREATE FUNCTION ' + GUARD + '() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS '
                      "'BEGIN RAISE EXCEPTION ''Workflow identity sealed'' USING ERRCODE=''55000''; END;'"))
    conn.execute(text('REVOKE ALL ON FUNCTION ' + GUARD + '() FROM PUBLIC'))
    conn.execute(text('CREATE TRIGGER workflow_identity_immutable BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE '
                      'ON ' + REGISTRY + ' FOR EACH STATEMENT EXECUTE FUNCTION ' + GUARD + '()'))
    conn.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))


def _verify(conn, plans, resolved):
    archive_projection.require_private_table(conn, REGISTRY)
    sealed = conn.execute(text(
        "SELECT count(*) FROM pg_catalog.pg_trigger WHERE tgrelid=to_regclass(:t) "
        "AND tgname='workflow_identity_immutable' AND tgfoid=to_regprocedure(:f) "
        "AND tgenabled='O' AND tgtype=62 AND NOT tgisinternal"),
        {'t': REGISTRY, 'f': GUARD+'()'}).scalar_one()
    if sealed != 1:
        raise ValueError('Missing workflow identity protection')
    stored = [dict(row) for row in conn.execute(text('SELECT * FROM ' + REGISTRY +
              ' ORDER BY kind,source_token COLLATE "C"')).mappings()]
    remaining = {(row['kind'], row['source_token']): row for row in stored}
    if len(remaining) != len(stored):
        raise ValueError('Duplicate workflow identity')
    proof = {}
    for key, module in COMPONENTS.items():
        company, values = resolved[key]
        expected = {}
        for row, value in zip(plans[key]['rows'], values, strict=True):
            origin = _origin(key, plans[key], row, company)
            link = remaining.pop((key, origin['source_token']), None)
            if link is None or any(link[k] != v for k, v in origin.items()):
                raise ValueError('Workflow provenance mismatch')
            rid = link['log_id' if key == 'work_log' else 'review_id']
            if rid is None or rid in expected:
                raise ValueError('Invalid workflow target')
            expected[rid] = value
        proof[key] = module.verify(conn, company, expected)
    if remaining:
        raise ValueError('Unexpected workflow identity')
    return dict(components=proof, mapping_sha256=state_digest(stored),
                credentials_exported=False, permissions_transferred=False,
                historical_authorization_verified=False, approval_replayed=False,
                production_authorized=False)


def _project(conn, snap, workspace, write, *, bindings):
    item = snap['workspaces'][workspace]
    plans = _plans(snap, workspace, bindings)
    unified_read.read_verified(conn, item['state'], workspace, item['revision'])
    resolved = _resolve(conn, plans)
    if write:
        before = combined._acl(conn)
        _write(conn, plans, resolved)
        if combined._acl(conn) != before:
            raise ValueError('Unexpected identity or permission change')
        # Re-read the underlying business records, including their original
        # statuses, before commit. No approval or other side effect may leak.
        resolved = _resolve(conn, plans)
    return _verify(conn, plans, resolved)


def verify_from_archive(engine, archive, scratch, source, workspace, expected_revision, bindings):
    return archive_projection.verify(engine, 'workflow', partial(_project, bindings=bindings),
                                     archive, scratch, source, workspace, expected_revision)


def publish_from_archive(engine, archive, scratch, source, workspace, expected_revision, bindings, *,
                         confirm_disposable=False):
    return archive_projection.publish(engine, 'workflow', partial(_project, bindings=bindings),
                                      archive, scratch, source, workspace, expected_revision,
                                      confirm_disposable=confirm_disposable)
