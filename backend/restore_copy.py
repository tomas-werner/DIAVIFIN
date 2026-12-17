"""Restore a SQLite backup to a NEW candidate file; never replace production.
Check the database, workspace snapshots, register and historical audit events.
Revoke restored sessions in the candidate to require a fresh login.
"""
import argparse, json, sqlite3
from contextlib import closing
from pathlib import Path
from .backup import backup

REQUIRED={'pilot_users','pilot_sessions','pilot_workspaces','pilot_memberships','pilot_versions','pilot_admin_events','pilot_login_limits','pilot_records','pilot_record_events','pilot_record_checkpoints'}

def verify_record_history(conn, wid):
    """Match each snapshot delta to the journal from the migration boundary."""
    from .collaboration import record_map
    from .pilot_repository import check_revision

    first, baseline = conn.execute("""
        SELECT min(revision), min(CASE WHEN action='baseline' THEN revision END)
        FROM pilot_record_events WHERE workspace_id=?
    """, (wid,)).fetchone()
    if baseline is not None and first != baseline:
        raise ValueError('Historique incomplet : reprise incohérente.')

    previous = {}
    last = None
    versions = conn.execute("""
        SELECT revision, state FROM pilot_versions
        WHERE workspace_id=? AND revision>=? ORDER BY revision
    """, (wid, baseline if baseline is not None else 0))
    events = conn.execute("""
        SELECT revision, record_id, form_code, payload, action FROM pilot_record_events
        WHERE workspace_id=? ORDER BY revision, record_id
    """, (wid,))
    event = next(events, None)
    for revision, snapshot in versions:
        if last is not None and revision != last + 1:
            raise ValueError('Historique incomplet : révision manquante.')
        batch = []
        while event is not None and event['revision'] == revision:
            if (event['action'] == 'baseline') != (revision == baseline):
                raise ValueError('Historique incomplet : reprise incohérente.')
            batch.append(event)
            event = next(events, None)
        seen = {item['record_id'] for item in batch}
        current = record_map(check_revision(snapshot, batch))
        # Match index_changes semantics. Archiving retains the row in the state.
        changes = {rid for rid, item in current.items() if previous.get(rid) != item}
        if changes != seen or not previous.keys() <= current.keys():
            raise ValueError('Historique incomplet ou excédentaire des lignes.')
        previous, last = current, revision
    if event is not None:
        raise ValueError("Historique incomplet : événement sans version.")


def verify(conn):
    conn.row_factory=sqlite3.Row
    if [r[0] for r in conn.execute('PRAGMA integrity_check')]!=['ok']:raise ValueError('Contrôle d’intégrité SQLite échoué')
    if conn.execute('PRAGMA foreign_key_check').fetchone():raise ValueError('Clés étrangères incohérentes')
    tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not REQUIRED<=tables:raise ValueError('Schéma pilote absent ou migration préalable nécessaire')
    # Foreign keys on actor and workspace alone cannot establish who wrote a
    # specific revision. Check every event, including superseded and baseline rows.
    orphan=conn.execute('''
        SELECT 1 FROM pilot_record_events e
        WHERE NOT EXISTS (
            SELECT 1 FROM pilot_versions v
            WHERE v.workspace_id=e.workspace_id AND v.revision=e.revision
              AND v.actor_id=e.actor_id
        ) LIMIT 1
    ''').fetchone()
    if orphan:
        raise ValueError('Historique incohérent : révision absente ou auteur différent.')
    # Check versions even when an entire batch of events is missing.
    for (wid,) in conn.execute('SELECT id FROM pilot_workspaces'):
        verify_record_history(conn, wid)
    count=0;spaces=0;marked=set()
    for w in conn.execute('SELECT id,revision,state FROM pilot_workspaces'):
        spaces+=1;wid,revision,state=w['id'],w['revision'],json.loads(w['state'])
        latest=conn.execute('SELECT revision,state FROM pilot_versions WHERE workspace_id=? ORDER BY revision DESC LIMIT 1',(wid,)).fetchone()
        if not latest or latest['revision']!=revision or json.loads(latest['state'])!=state:raise ValueError('Historique et dossier divergent')
        cp=conn.execute('SELECT revision FROM pilot_record_checkpoints WHERE workspace_id=?',(wid,)).fetchone()
        if not cp or cp[0]!=revision:raise ValueError('Point de migration absent ou incohérent')
        expected={r['id']:(code,r) for code,rs in state['rows'].items() for r in rs}
        if len(expected)!=sum(map(len,state['rows'].values())):raise ValueError('Identifiants de ligne dupliqués')
        actual={r['record_id']:r for r in conn.execute('SELECT * FROM pilot_records WHERE workspace_id=?',(wid,))}
        if set(expected)!=set(actual):raise ValueError('Registre incomplet ou excédentaire')
        events={r['record_id']:r for r in conn.execute('SELECT e.record_id,e.revision,e.payload,e.form_code FROM pilot_record_events e JOIN (SELECT record_id,max(revision) AS last_revision FROM pilot_record_events WHERE workspace_id=? GROUP BY record_id) m ON e.record_id=m.record_id AND e.revision=m.last_revision WHERE e.workspace_id=?',(wid,wid))}
        if set(events)!=set(expected):raise ValueError('Historique de ligne incomplet ou excédentaire')
        for rid,(code,row) in expected.items():
            a=actual[rid]
            if json.loads(a['payload'])!=row or a['form_code']!=code or not 0<=a['revision']<=revision or a['company_id']!=(row.get('company') or None) or a['fiscal_year_id']!=(row.get('year') or None) or a['status']!=row['status'] or bool(a['deleted'])!=bool(row.get('deleted')):raise ValueError('Valeur ou contexte du registre incohérent')
            event=events[rid]
            if event['revision']!=a['revision'] or json.loads(event['payload'])!=row or event['form_code']!=code:raise ValueError('Historique de ligne incohérent')
            if code=='reporting.report_snapshot':
                raw=row['values'].get('frozen_payload')
                try:p=json.loads(raw) if isinstance(raw,str) else raw
                except (ValueError,TypeError):p=None
                m=p.get('server_calculation') if isinstance(p,dict) else None
                if isinstance(m,dict) and m.get('schema')=='diavifin.server-calculation.v1':marked.add((wid,rid))
        from .accounting_ledger import validate_guard
        validate_guard(expected,expected)
        from .sage_intake import verify_journal_receipts
        verify_journal_receipts(expected)
        from .statement_builder import verify_receipts, receipt as statement_receipt
        verify_receipts(expected)
        from .accounting_reference import verify_profiles, marker as reference_marker, receipt as reference_receipt
        verify_profiles(expected)
        from .closing_review import verify_receipts as verify_closing, receipt as closing_receipt
        verify_closing(expected)
        from .sage_exchange import verify_receipts as verify_exchange, items as exchange_items
        verify_exchange(expected)
        from .external_adapter import receipts as external_receipts, snapshot as external_snapshot
        from .collaboration import record_map as external_record_map
        from .sage_exchange import digest as exchange_digest
        external_events,external_decisions,*_=external_receipts(expected)
        for rid,m in external_events.items():
            # Replay the exact local field comparison against the historical source.
            before,after=(conn.execute('SELECT state FROM pilot_versions WHERE workspace_id=? AND revision=?',(wid,i)).fetchone() for i in (m['source_revision'],m['source_revision']+1))
            if not before or not after:raise ValueError('Revision source ou resultat externe absent')
            source=external_record_map(json.loads(before[0]));result=external_record_map(json.loads(after[0]))
            if external_snapshot(source,m['company_id'],m['event'])!=m['local'] or result.get(rid)!=expected[rid] or rid in source:raise ValueError('Preuve de reception externe incoherente')
        for rid,m in external_decisions.items():
            before,after=(conn.execute('SELECT state FROM pilot_versions WHERE workspace_id=? AND revision=?',(wid,i)).fetchone() for i in (m['source_revision'],m['source_revision']+1))
            if not before or not after:raise ValueError('Revision du controle externe absente')
            source=external_record_map(json.loads(before[0]));e=external_events[rid]['event'];r=source.get(e['local_id'])
            current=exchange_digest(r[1]) if r and not r[1].get('deleted') else None
            result=external_record_map(json.loads(after[0]));decision_ids=[i for i,(code,r) in expected.items() if code=='imports.batch' and r['values'].get('target_code')=='integration.external_review.rc283' and json.loads(r['values']['mapping'])==m]
            if current!=m['reviewed_record_sha256'] or source.get(rid)!=expected[rid] or len(decision_ids)!=1 or decision_ids[0] in source or result.get(decision_ids[0])!=expected[decision_ids[0]]:raise ValueError('Preuve du controle externe incoherente')
        for row,m in exchange_items(expected):
            if not conn.execute("SELECT 1 FROM pilot_versions WHERE workspace_id=? AND revision=?",(wid,m["source_revision"])).fetchone():raise ValueError("Revision source RC28.1 absente")
        for code,row in expected.values():
            m=closing_receipt(row) if code=='imports.batch' else None
            if m and not conn.execute('SELECT 1 FROM pilot_versions WHERE workspace_id=? AND revision=?',(wid,m['proof']['source_revision'])).fetchone():raise ValueError('Revision source RC27.4 absente')
        for code,row in expected.values():
            if code=='imports.batch' and reference_marker(row) and not conn.execute('SELECT 1 FROM pilot_versions WHERE workspace_id=? AND revision=?',(wid,reference_receipt(row)['source_revision'])).fetchone():raise ValueError('Revision source RC27.2 absente')
        for code,row in expected.values():
            m=statement_receipt(row) if code=='imports.batch' else None
            if m and not conn.execute('SELECT 1 FROM pilot_versions WHERE workspace_id=? AND revision=?',(wid,m['proof']['source_revision'])).fetchone():raise ValueError('Révision source RC15 absente')
        from .annual_close import verify_receipts as verify_annual, receipt as annual_receipt, TARGET as annual_target, plan as annual_plan, Preview as AnnualPreview
        verify_annual(expected)
        for code,row in expected.values():
            if code=='imports.batch' and row['values'].get('target_code')==annual_target:
                m=annual_receipt(row)
                source=conn.execute('SELECT state FROM pilot_versions WHERE workspace_id=? AND revision=?',(wid,m['source_revision'])).fetchone()
                if not source:raise ValueError('Revision source RC31.3 absente')
                check=annual_plan(json.loads(source[0]),row['company'],AnnualPreview(revision=m['source_revision'],**m['request']))
                if not check['eligible'] or check['preview_sha256']!=m['preview_sha256'] or check['source_sha256']!=m['source_sha256']:raise ValueError('Preuve annuelle RC31.3 incoherente')
        from .chart_import import verify_receipts as verify_chart, receipt as chart_receipt, marker as chart_marker, plan as chart_plan, Preview as ChartPreview
        verify_chart(expected)
        for code,row in expected.values():
            if code=='imports.batch' and chart_marker(row):
                m=chart_receipt(row);before,after=(conn.execute('SELECT state FROM pilot_versions WHERE workspace_id=? AND revision=?',(wid,i)).fetchone() for i in (m['source_revision'],m['source_revision']+1))
                if not before or not after:raise ValueError('Revision source ou resultat import plan absent')
                check=chart_plan(json.loads(before[0]),row['company'],ChartPreview(**m['request']))
                after_map={r['id']:(code,r) for code,rs in json.loads(after[0])['rows'].items() for r in rs}
                from .statement_builder import digest
                if not check['eligible'] or check['preview_sha256']!=m['preview_sha256'] or after_map.get(row['id'])!=(code,row) or len(m['created_hashes'])!=check['counts']['create'] or any(i not in after_map or after_map[i][0]!='accounting.account' or digest(after_map[i][1])!=h for i,h in m['created_hashes'].items()):raise ValueError('Preuve import plan incoherente')
        from .import_center import verify_receipts as verify_import_center
        from .statement_builder import digest as import_digest
        for rid,m in verify_import_center(expected).items():
            before,after=(conn.execute('SELECT state FROM pilot_versions WHERE workspace_id=? AND revision=?',(wid,i)).fetchone() for i in (m['source_revision'],m['source_revision']+1))
            if not before or not after:raise ValueError('Revision historique import RC2 absente')
            source=external_record_map(json.loads(before[0]));result=external_record_map(json.loads(after[0]))
            if rid in source or result.get(rid)!=expected[rid] or any(i in source or i not in result or result[i][0]!=item['form'] or import_digest(result[i][1])!=item['sha256'] for i,item in m['created'].items()):raise ValueError('Manifest historique import RC2 incoherent')
            src=m.get('source_file')
            if src and src.get('archive'):
                if 'pilot_vault_documents' not in tables:raise ValueError('Original import archive absent')
                doc=conn.execute('SELECT * FROM pilot_vault_documents WHERE workspace_id=? AND id=?',(wid,src['vault_document_id'])).fetchone()
                if not doc or doc['record_id']!=rid or doc['year_id']!=m['year_id'] or doc['sha256']!=src['raw_sha256'] or doc['name']!=src['filename']:raise ValueError('Lien document import incoherent')
                from .document_vault import decrypt
                from .archive_key import load_key
                from .source_formats import SourceFile,prepare
                import base64,hashlib
                if src.get('mode')=='reviewed_scan_transcription':
                    from .scan_transcription import restore_proof
                    restore_proof(src,decrypt(doc,load_key()),m,source)
                    continue
                spec={k:src[k] for k in ('filename','sheet','page','table','header_row','last_row','mapping','archive')}
                if 'last_page' in src:
                    spec['last_page']=src['last_page']
                spec['content_b64']=base64.b64encode(decrypt(doc,load_key())).decode('ascii')
                converted,_=prepare(SourceFile(**spec),m['kind'],True)
                if hashlib.sha256(converted['csv_text'].encode('utf-8')).hexdigest()!=m['source_sha256']:raise ValueError('Source archive et conversion historique divergentes')
                if 'last_page' in src and converted['source']!={k:v for k,v in src.items() if k!='vault_document_id'}:raise ValueError('Preuve multipage divergente')
        count+=len(expected)
    financial_proofs=0;verified=set()
    if 'pilot_financial_proofs' in tables:
        import hashlib
        for pr in conn.execute('SELECT * FROM pilot_financial_proofs'):
            record=conn.execute('SELECT payload,form_code FROM pilot_records WHERE workspace_id=? AND record_id=?',(pr['workspace_id'],pr['report_id'])).fetchone()
            if not record or record['form_code']!='reporting.report_snapshot':raise ValueError('Preuve financière sans rapport')
            raw=json.loads(record['payload'])['values']['frozen_payload'];m=json.loads(raw).get('server_calculation',{})
            if hashlib.sha256(raw.encode('utf-8')).hexdigest()!=pr['payload_sha256'] or m.get('schema')!='diavifin.server-calculation.v1' or m.get('source_digest')!=pr['source_digest'] or m.get('source_revision')!=pr['source_revision']:raise ValueError('Preuve financière incohérente')
            source=conn.execute('SELECT 1 FROM pilot_versions WHERE workspace_id=? AND revision=?',(pr['workspace_id'],pr['source_revision'])).fetchone()
            if not source:raise ValueError('Révision financière source absente')
            created=conn.execute('''SELECT 1 FROM pilot_versions
                WHERE workspace_id=? AND revision=? AND actor_id=?''',
                (pr['workspace_id'],pr['source_revision']+1,pr['actor_id'])).fetchone()
            if not created:raise ValueError('Preuve financière sans révision de création ou auteur incohérent.')
            verified.add((pr['workspace_id'],pr['report_id']));financial_proofs+=1
    if marked!=verified:raise ValueError('Registre des preuves financières incomplet ou excédentaire')
    documents=0
    if 'pilot_vault_documents' in tables or 'pilot_vault_events' in tables:
        if not {'pilot_vault_documents','pilot_vault_events'}<=tables:raise ValueError('Schema coffre incomplet')
        from .document_vault import decrypt
        from .archive_key import load_key
        for r in conn.execute('SELECT * FROM pilot_vault_documents'):
            decrypt(r,load_key());documents+=1
            ev=conn.execute('SELECT action FROM pilot_vault_events WHERE workspace_id=? AND document_id=?',(r['workspace_id'],r['id'])).fetchall()
            if sum(x[0]=='deposit' for x in ev)!=1 or sum(x[0]=='withdraw' for x in ev)!=int(r['withdrawn']):raise ValueError('Historique documentaire incoherent')
    rc5_tables={'pilot_mfa_credentials','pilot_write_policies'}
    if rc5_tables & tables and not rc5_tables<=tables:raise ValueError('Schema des habilitations RC5 incomplet')
    mfa_count=0
    if 'pilot_mfa_credentials' in tables:
        from .mfa import decrypt_secret
        for row in conn.execute('SELECT * FROM pilot_mfa_credentials'):
            if row['last_counter']<0:raise ValueError('Compteur MFA invalide')
            decrypt_secret(row);mfa_count+=1
    policies=0
    if 'pilot_write_policies' in tables:
        from .write_access import canonical
        for row in conn.execute('SELECT policy FROM pilot_write_policies'):
            p=json.loads(row['policy']);canonical(p['families'],p['special']);policies+=1
    read_count=0
    if 'pilot_read_policies' in tables:
        from .read_access import canonical
        for row in conn.execute('SELECT policy FROM pilot_read_policies'):
            p=json.loads(row['policy']);canonical(p['mode'],p['forms'],p['approved_only'],p.get('edit_snapshot'),p.get('years'));read_count+=1
    team_count=0
    team_tables={'pilot_team_tasks','pilot_team_events'}
    if team_tables & tables and not team_tables<=tables:raise ValueError('Schema travail collaboratif incomplet')
    if team_tables<=tables:
        from .team_work import STATES
        for task in conn.execute('SELECT * FROM pilot_team_tasks'):
            history=conn.execute('SELECT * FROM pilot_team_events WHERE workspace_id=? AND task_id=? ORDER BY revision',(task['workspace_id'],task['id'])).fetchall()
            if not history or len(history)!=task['revision'] or any(e['revision']!=i+1 for i,e in enumerate(history)) or history[0]['action']!='create' or task['status'] not in STATES:raise ValueError('Historique des tâches incomplet')
            if json.loads(history[-1]['snapshot'])!=dict(task) or sum(e['minutes'] for e in history)!=task['minutes']:raise ValueError('Historique des tâches incoherent')
            team_count+=1
    workflow_count=0
    markers=[dict(x) for x in conn.execute("SELECT target,actor_id FROM pilot_admin_events WHERE action='workflow_policy_set'")]
    if 'pilot_workflow_policies' not in tables:
        if markers:raise ValueError('Historique workflow absent')
    else:
        from .workflow_builder import verify_history
        seen=set()
        for w in conn.execute('SELECT id,revision FROM pilot_workspaces'):
            wid=w['id'];rows=[dict(x) for x in conn.execute('SELECT * FROM pilot_workflow_policies WHERE workspace_id=? ORDER BY version',(wid,))]
            events=[x for x in markers if x['target'].startswith(wid+':')]
            verify_history(wid,rows,events,w['revision']);workflow_count+=len(rows);seen.update(x['target'] for x in events)
        if seen!={x['target'] for x in markers}:raise ValueError('Journal workflow orphelin')
    from . import group_budget_history as gh
    group_markers=conn.execute('SELECT target,actor_id FROM pilot_admin_events WHERE action=?',(gh.AUDIT_ACTION,)).fetchall()
    group_count=0
    if gh.TABLE not in tables:
        if group_markers:raise ValueError('Historique intragroupe absent')
    else:
        group_count=gh.verify_inventory(conn.execute('SELECT * FROM pilot_group_budget_snapshots ORDER BY scope_key,version_no'),group_markers)
    return {'group_budget_versions_verified':group_count,'workflow_versions_verified':workflow_count,'team_tasks_verified':team_count,'read_policies_verified':read_count,'mfa_credentials_verified':mfa_count,'write_policies_verified':policies,'financial_proofs_verified':financial_proofs,'documents_verified':documents,'workspaces':spaces,'records':count,'users':conn.execute('SELECT count(*) FROM pilot_users').fetchone()[0]}

def restore_copy(source:Path,destination:Path):
    backup(source,destination) # exclusive destination; never overwrites
    try:
        with closing(sqlite3.connect(destination)) as conn:
            report=verify(conn)
            report['revoked_sessions']=conn.execute('DELETE FROM pilot_sessions').rowcount
            conn.commit()
            verify(conn)
        report['candidate']=str(destination)
        report['status']='verified_isolated_candidate'
        return report
    except Exception:
        destination.unlink(missing_ok=True)
        raise

if __name__=='__main__':
    p=argparse.ArgumentParser(description='Restaurer une sauvegarde SQLite dans une NOUVELLE base de recette')
    p.add_argument('--source',required=True,type=Path);p.add_argument('--destination',required=True,type=Path)
    a=p.parse_args();print(json.dumps(restore_copy(a.source,a.destination),ensure_ascii=False,indent=2))
