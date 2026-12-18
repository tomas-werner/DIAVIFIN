"""Authenticated pilot screen against an independent, disposable normalized store."""
from pathlib import Path
import json
import os
import secrets
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from psycopg import sql
import psycopg
from fastapi.testclient import TestClient
from tests.test_normalized_budget_lock_concurrency_v5 import (
    DB, ROOT, budget_snapshot, connect, fixture, scalar,
)


def account(name, admin=False):
    from backend import collaboration as c, mfa
    from backend.server import app
    from tests.test_records import H
    user = {'login': 'synthetic-' + name, 'password': 'Synthetic-' + secrets.token_hex(16) + '!1'}
    uid = c.create_account(user['login'], name, user['password'], admin)
    secret = secrets.token_bytes(20)
    counter = int(time.time()) // 30 - 2
    mfa.enroll(user['login'], user['password'], secret, mfa.code_at(secret, counter), now=counter * 30)
    client = TestClient(app)
    assert client.post('/api/collab/login', headers=H, json=user).status_code == 401
    user['otp'] = mfa.code_at(secret, int(time.time()) // 30)
    client.post('/api/collab/login', headers=H, json=user).raise_for_status()
    return uid, client


def dossier(actors, name, amount):
    from backend import collaboration as c
    from tests.test_records import H, row
    a = actors['admin'][1]
    result = a.post('/api/collab/admin/workspaces', headers=H, json={'label': 'Synthetic budget ' + name})
    result.raise_for_status()
    wid = result.json()['id']
    url = '/api/collab/workspaces/' + wid
    adm = '/api/collab/admin/workspaces/' + wid
    for actor in ('admin', 'reviewer', 'director', 'first', 'second', 'filtered'):
        uid = actors[actor][0]
        if actor == 'second' and name != 'second':
            continue
        if actor != 'admin':
            role = 'reviewer' if actor in ('reviewer','director') else 'viewer'
            a.put(adm + '/members', headers=H, json={'user_id': uid, 'role': role}).raise_for_status()
        path = adm + '/members/' + uid
        if actor != 'filtered':
            a.put(path + '/read-policy', headers=H, json={'mode': 'full', 'approved_only': False}).raise_for_status()
        if actor in ('admin', 'reviewer', 'director'):
            families = {'17': ['review','approve','return']}
            if actor == 'admin':
                families = {'01': ['create'], '02': ['create'], '17': ['create','submit']}
            a.put(path + '/write-policy', headers=H, json={'families': families}).raise_for_status()
    def rr(rid, values, year=''):
        return row(rid, values, 'co', year)
    state = c.empty_state()
    state['rows'] = {
        'core.company': [row('co', dict(code='LOCK', legal_name='Synthetic lock', currency_code='MAD',
                                        country_code='MA', accounting_standard='CGNC'))],
        'core.fiscal_year': [rr('fy', dict(label='2028', start_date='2028-01-01', end_date='2028-12-31'))],
        'core.period': [rr('jan', dict(fiscal_year_id='fy', period_type='month', label='Jan',
                                      start_date='2028-01-01', end_date='2028-01-31'), 'fy')],
        'core.project': [rr('project', dict(code='P', name='Project', start_date='2028-01-01',
                                           end_date='2028-12-31', status='planned'))],
        'core.cost_center': [rr('center', dict(code='CC', name='Centre', active=True))],
        'accounting.account': [rr('cost', dict(code='6111000000', name='Charges', account_class='6',
                                              nature='expense', active=True))],
        'planning.scenario': [rr('sc', dict(code='B', label='Budget', revision=1, scenario_type='base',
                                            start_date='2028-01-01', end_date='2028-01-31'), 'fy')],
        'planning.budget_line': [rr('line', dict(scenario_id='sc', period_id='jan', account_id='cost',
                                                project_id='project', cost_center_id='center', plan_type='budget',
                                                amount=amount, currency_code='MAD', fx_rate_to_base='1'), 'fy')]}
    response = a.put(url, headers=H, json={'revision': 0, 'state': state})
    assert response.status_code == 200, response.text[:200]
    rule = dict(reviewers=[actors['reviewer'][0]], approvers=[actors['director'][0]], distinct=True)
    a.put(adm + '/workflow-policy', headers=H, json=dict(expected_version=0, rules={'planning.scenario': rule},
          reason='Synthetic distinct budget approval')).raise_for_status()
    return wid


def provision(db, uid, wid, amount):
    sc, line = fixture(db, 'read-' + secrets.token_hex(5))
    db.execute("UPDATE planning.scenario SET end_date='2028-01-31' WHERE id=%s", (sc,))
    db.execute("UPDATE planning.budget_line SET validation_status='draft',amount=%s WHERE id=%s", (amount, line))
    co, org = db.execute("""SELECT c.id,c.organization_id FROM core.company c
        JOIN planning.scenario s ON s.company_id=c.id WHERE s.id=%s""", (sc,)).fetchone()
    login = 'budget_ro_' + secrets.token_hex(8)
    password = secrets.token_hex(24)
    db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS")
               .format(sql.Identifier(login), sql.Literal(password)))
    db.execute(sql.SQL('GRANT diavifin_budget_reader TO {}').format(sql.Identifier(login)))
    user = scalar(db, """INSERT INTO core.app_user(external_subject,email,display_name)
                  VALUES (%s,%s,'Synthetic actor') RETURNING id""", (uid, login + '@example.invalid'))
    db.execute("INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES (%s,%s,'auditor')", (org,user))
    db.execute("INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES (%s,%s,%s,'auditor')", (org,co,user))
    db.execute('INSERT INTO budget_read.principal VALUES (%s,%s)', (login,user))
    db.execute("INSERT INTO budget_read.workspace VALUES (%s,'co',%s)", (wid,co))
    db.execute("INSERT INTO budget_read.scenario VALUES (%s,'sc',%s,%s)", (wid,co,sc))
    db.execute("INSERT INTO budget_read.permission VALUES (%s,%s,'sc','auditor')", (user,wid))
    return dict(login=login, password=password), (co, line, user)


def browser_check(client, wid):
    import shutil
    import socket
    import threading
    import uvicorn
    from playwright.sync_api import sync_playwright
    from backend.server import app
    from backend import collaboration as c
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        base = 'http://127.0.0.1:' + str(sock.getsockname()[1])
        server = uvicorn.Server(uvicorn.Config(app, log_level='error', access_log=False))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=shutil.which('chromium'), headless=True)
                page = browser.new_page()
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.context.add_cookies([dict(name=c.COOKIE, value=client.cookies.get(c.COOKIE),
                                               url=base, httpOnly=True, sameSite='Strict')])
                page.goto(base + '/workspace/' + wid + '/budget-approval')
                page.locator('#scenario').select_option('sc', timeout=8000)
                page.locator('#load').click()
                page.locator('#readSql').click(timeout=8000)
                page.locator('#sqlLines td').first.wait_for(timeout=8000)
                visible = page.locator('#sqlLines').inner_text()
                assert '200.00' in visible and '6111000000' in visible and '321.00' not in visible
                page.locator('#scenario').select_option('')
                assert not page.locator('#sqlLines td').count() and not errors
                browser.close()
        finally:
            server.should_exit = True
            thread.join(10)
    print('PASS Chromium: authenticated PostgreSQL read in budget screen, stale display cleared')


def main(root, db, port):
    if not __debug__:
        raise RuntimeError('Assertions required')
    config = root / 'readers.json'
    os.environ.update(DIAVIFIN_BUDGET_READ_PROFILE='isolated', DIAVIFIN_REQUIRE_READ_POLICY='1',
        DIAVIFIN_REQUIRE_WRITE_POLICY='1', DIAVIFIN_REQUIRE_MFA='1', DIAVIFIN_DB_MODE='sqlite',
        DIAVIFIN_DATABASE_URL='sqlite:///' + str(root / 'pilot.sqlite3'), DIAVIFIN_CLOUD_MIRROR='0',
        DIAVIFIN_ARCHIVE_KEY_FILE=str(root / 'archive.key'), DIAVIFIN_BUDGET_READ_CONFIG=str(config))
    from backend.archive_key import init_key
    from backend.deployment import Settings
    from unittest.mock import patch
    from tests.test_records import H
    from backend.server import app
    init_key()
    for flag in ('DIAVIFIN_REQUIRE_MFA','DIAVIFIN_REQUIRE_READ_POLICY','DIAVIFIN_REQUIRE_WRITE_POLICY'):
        with patch.dict(os.environ, {flag: '0'}):
            try:
                Settings()
            except RuntimeError:
                continue
            raise AssertionError('Profile accepted a missing access guard')
    actors = {k: account(k, k == 'admin') for k in ('admin','reviewer','director','first','second','filtered')}
    admin, reader = actors['admin'][1], actors['first'][1]
    subjects = {}
    folders = {}
    with db.transaction():
        db.execute((ROOT / 'database/V51_budget_reader_isolated.sql').read_text(encoding='utf-8'))
        for name, amount in [('first','200.00'), ('second','321.00')]:
            uid = actors[name][0]
            folders[name] = wid = dossier(actors, name, amount)
            subjects[uid], ids = provision(db, uid, wid, amount)
            if name == 'first':
                co, line, user = ids
    with config.open('x') as out:
        config.chmod(0o600)
        json.dump({'port': port, 'subjects': subjects}, out)
    entry = subjects[actors['first'][0]]
    login = sql.Identifier(entry['login'])
    wid = folders['first']
    url = '/api/collab/workspaces/' + wid
    api = url + '/budget-approval/'
    def view(client, workspace=url):
        selection = dict(revision=admin.get(workspace).json()['revision'], scenario_id='sc')
        preview = client.post(workspace + '/budget-approval/preview', headers=H, json=selection)
        assert preview.status_code == 200, preview.text[:200]
        assert preview.json()['normalized_read_available'] is True
        return selection, preview.json()
    def read(who, body, status=200, workspace=url):
        response = who.post(workspace + '/budget-approval/normalized-read', headers=H, json=body)
        assert response.status_code == status, (status, response.status_code, response.text[:220])
        assert all(v not in response.text for v in entry.values())
        if status != 200:
            assert 'lines' not in response.json()
            return
        assert 'no-store' in response.headers['cache-control']
        obj = response.json()
        assert obj['read_only'] and obj['recipe_only'] and obj['source'] == 'postgresql'
        assert obj['sql_status'] == 'draft' and not obj['production_authorized']
        assert not obj['approvals_transferred'] and not obj['coverage_certified']
        return obj['lines']
    q, p = view(reader)
    body = dict(q, fingerprint=p['fingerprint'])
    baseline = admin.get(url).json()
    initial = budget_snapshot(db, co)
    assert read(reader, body) == [dict(month='2028-01', plan_type='budget', account_code='6111000000',
                                      project_code='P', cost_center_code='CC', amount='200.00')]
    read(TestClient(app), body, 401)
    read(actors['second'][1], body, 404)
    read(actors['filtered'][1], body, 403)
    read(admin, body, 403)
    read(reader, dict(body, login='arbitrary'), 422)
    read(reader, dict(body, fingerprint='0'*64), 409)
    read(reader, dict(body, revision=q['revision']-1), 409)
    assert reader.post(api+'normalized-read', json=body).status_code == 403
    other = '/api/collab/workspaces/' + folders['second']
    q2, p2 = view(reader, other)
    b2 = dict(q2, fingerprint=p2['fingerprint'])
    read(reader, b2, 403, other)
    assert read(actors['second'][1], b2, 200, other)[0]['amount'] == '321.00'
    with psycopg.connect(host='127.0.0.1', hostaddr='127.0.0.1', port=port, dbname=DB,
                         user=entry['login'], password=entry['password'], autocommit=True) as readonly:
        assert readonly.execute('SELECT workspace_id FROM budget_read.monthly').fetchall() == [(wid,)]
        assert not scalar(readonly, "SELECT has_table_privilege('budget_read.monthly','INSERT,UPDATE,DELETE')")
        for statement in ('SELECT * FROM planning.budget_line', 'SELECT * FROM budget_read.principal',
                          'UPDATE planning.budget_line SET amount=0 WHERE false'):
            try:
                readonly.execute(statement)
            except psycopg.errors.InsufficientPrivilege:
                continue
            raise AssertionError('Unexpected reader privilege')
    if '--browser' in sys.argv:
        browser_check(reader, wid)
    assert admin.get(url).json() == baseline
    assert initial == budget_snapshot(db, co)
    print('PASS MFA, two companies with identical codes, binding, isolation, no writes, stale revision and fingerprint')
    with patch.dict(os.environ, {'PGUSER': 'untrusted'}):
        read(reader, body, 503)
    config.chmod(0o400)
    read(reader, body, 503)
    config.chmod(0o600)
    original = config.read_bytes()
    swapped = {actors['first'][0]: subjects[actors['second'][0]]}
    config.write_text(json.dumps({'port': port, 'subjects': swapped}))
    read(reader, b2, 403, other)
    config.write_bytes(original)
    db.execute(sql.SQL('GRANT SELECT(amount) ON planning.budget_line TO {}').format(login))
    read(reader, body, 503)
    db.execute(sql.SQL('REVOKE SELECT(amount) ON planning.budget_line FROM {}').format(login))
    db.execute('UPDATE core.organization_member SET active=false WHERE user_id=%s', (user,))
    read(reader, body, 403)
    db.execute('UPDATE core.organization_member SET active=true WHERE user_id=%s', (user,))
    db.execute("UPDATE planning.budget_line SET amount=200.01 WHERE id=%s", (line,))
    read(reader, body, 409)
    db.execute("UPDATE planning.budget_line SET amount=200, project_id=NULL WHERE id=%s", (line,))
    read(reader, body, 409)
    db.execute("""UPDATE planning.budget_line SET project_id=(SELECT id FROM core.project
               WHERE company_id=%s AND code='P') WHERE id=%s""", (co,line))
    snapshot = budget_snapshot(db, co)
    for name, action in [('admin','submit'), ('reviewer','review'), ('director','approve')]:
        who = actors[name][1]
        q, p = view(who)
        response = who.post(api+'action', headers=H, json=dict(q, digest=p['digest'], action=action))
        assert response.status_code == 200, response.text[:200]
        read(reader, body, 409)
        q, p = view(reader)
        body = dict(q, fingerprint=p['fingerprint'])
        assert read(reader, body)[0]['amount'] == '200.00'
    assert snapshot == budget_snapshot(db, co)
    print('PASS privilege drift, revocation, cent and analytic differences, distinct pilot approvals, no SQL approval')


if __name__ == '__main__':
    # Open a fixture-only administrator connection before importing the app.
    # No inherited libpq credentials reach application requests or Chromium.
    if any(os.getenv(k) for k in ('PGHOSTADDR','PGSERVICE','PGSERVICEFILE','PGOPTIONS')):
        raise RuntimeError('No inherited libpq configuration allowed')
    with connect(autocommit=True) as database, tempfile.TemporaryDirectory() as name:
        port = int(os.environ['PGPORT'])
        for key in list(os.environ):
            if key.startswith('PG'):
                del os.environ[key]
        main(Path(name), database, port)
