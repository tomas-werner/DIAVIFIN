"""Synthetic backup/restore: no overwrite, consistent registry, revoked sessions."""
import os,sys,tempfile,sqlite3
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend import collaboration as c
from backend.server import app
from backend.backup import backup
from backend.restore_copy import restore_copy
from fastapi.testclient import TestClient
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'}
with tempfile.TemporaryDirectory() as td:
    d=Path(td);src=d/'original.sqlite3';bak=d/'backup.sqlite3';dest=d/'candidate.sqlite3';os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(src)
    c.create_account('restore-admin','Test','Restore-synthetic-1!',True);t=TestClient(app);t.post('/api/collab/login',headers=H,json={'login':'restore-admin','password':'Restore-synthetic-1!'}).raise_for_status();wid=t.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic'}).json()['id'];s=c.empty_state();s['rows']={'core.company':[row('co',{'code':'S','legal_name':'Fictif','currency_code':'MAD'})]};t.put('/api/collab/workspaces/'+wid,headers=H,json={'revision':0,'state':s}).raise_for_status()
    backup(src,bak);report=restore_copy(bak,dest);assert report['records']==1 and report['workspaces']==1 and report['revoked_sessions']==1
    with sqlite3.connect(dest) as conn:assert conn.execute('SELECT count(*) FROM pilot_sessions').fetchone()[0]==0 and conn.execute('SELECT count(*) FROM pilot_record_events').fetchone()[0]>=1
    with sqlite3.connect(bak) as conn:assert conn.execute('SELECT count(*) FROM pilot_sessions').fetchone()[0]==1
    try:restore_copy(bak,dest);raise AssertionError('Overwrite accepted')
    except FileExistsError:pass
    # Structurally valid SQLite but logically inconsistent register must be rejected.
    bad=d/'bad.sqlite3';backup(bak,bad)
    with sqlite3.connect(bad) as conn:conn.execute("UPDATE pilot_records SET payload='{}'");conn.commit()
    try:restore_copy(bad,d/'bad_candidate.sqlite3');raise AssertionError('Inconsistent candidate accepted')
    except ValueError:pass
    assert not (d/'bad_candidate.sqlite3').exists();assert dest.exists()
    print('PASS restore: verified backup/candidate, original untouched, sessions revoked, no overwrite, logical mismatch rejected.')

    # Author checks must include superseded events and the originating workspace.
    other=c.create_account('restore-other','Other','Restore-synthetic-2!')
    s['rows']['core.company'][0]['values']['legal_name']='Fictif révisé'
    t.put('/api/collab/workspaces/'+wid,headers=H,json={'revision':1,'state':s}).raise_for_status()
    current=d/'current.sqlite3'
    backup(src,current)
    for i, (sql, params) in enumerate([
        ('UPDATE pilot_record_events SET actor_id=? WHERE revision=1',(other,)),
        ('UPDATE pilot_record_events SET actor_id=? WHERE revision=2',(other,)),
        ('UPDATE pilot_versions SET actor_id=? WHERE revision=1',(other,)),
        ('DELETE FROM pilot_versions WHERE revision=1',()),
        ("UPDATE pilot_record_events SET payload='{}' WHERE revision=1",()),
        ("UPDATE pilot_record_events SET form_code='other' WHERE revision=1",()),
    ]):
        candidate=d/f'rejected-{i}.sqlite3'
        altered=d/f'altered-{i}.sqlite3'
        backup(current,altered)
        with sqlite3.connect(altered) as conn:
            assert conn.execute(sql,params).rowcount==1
        original=altered.read_bytes()
        try:
            restore_copy(altered,candidate)
        except ValueError as exc:
            assert ('auteur' if i < 4 else 'Contenu historique') in str(exc) and other not in str(exc)
        else:
            raise AssertionError('Inconsistent event authorship accepted')
        assert not candidate.exists() and altered.read_bytes()==original
    assert restore_copy(current,d/'valid.sqlite3')['revoked_sessions']==1
    print('PASS restore: prior and current event attribution, version author, missing revision, older payload and form, source preserved')

    # The latest record remains correct even if a superseded change disappears.
    s['rows']['core.company'][0]['values']['legal_name']='Troisième état'
    t.put('/api/collab/workspaces/'+wid,headers=H,json={'revision':2,'state':s}).raise_for_status()
    for rev in (2,1):
        gap=d/f'gap-{rev}.sqlite3'
        backup(src,gap)
        with sqlite3.connect(gap) as conn:
            assert conn.execute('DELETE FROM pilot_record_events WHERE revision=?',(rev,)).rowcount==1
        before=gap.read_bytes()
        candidate=d/f'gap-copy-{rev}.sqlite3'
        try:
            restore_copy(gap,candidate)
        except ValueError as exc:
            assert 'Historique incomplet' in str(exc)
        else:
            raise AssertionError('Missing historical event accepted')
        assert not candidate.exists() and gap.read_bytes()==before

    # Revision zero normally has no row events and must still exist.
    missing_origin = d/'no-origin.sqlite3'
    backup(src, missing_origin)
    with sqlite3.connect(missing_origin) as conn:
        assert conn.execute('DELETE FROM pilot_versions WHERE revision=0').rowcount == 1
    try:
        restore_copy(missing_origin, d/'invalid-origin.sqlite3')
    except ValueError as exc:
        assert 'Historique incomplet' in str(exc)
    else:
        raise AssertionError('Missing initial version accepted')
    assert not (d/'invalid-origin.sqlite3').exists()

    # Pre-migration versions can legitimately predate the first indexed batch.
    migrated=d/'migration.sqlite3'
    backup(src,migrated)
    with sqlite3.connect(migrated) as conn:
        conn.execute('DELETE FROM pilot_record_events WHERE revision=1')
        conn.execute("UPDATE pilot_record_events SET action='baseline' WHERE revision=2")
    assert restore_copy(migrated,d/'migration-copy.sqlite3')['records']==1
    print('PASS restore: missing first and intermediate changes rejected, migration baseline accepted')

    # Unrecognised SQL behaviour must never run when restored sessions are revoked.
    for i, ddl in enumerate((
        "CREATE TRIGGER unexpected AFTER DELETE ON pilot_sessions "
        "BEGIN UPDATE pilot_users SET admin=1 WHERE admin=0; END",
        "CREATE VIEW unexpected AS SELECT id FROM pilot_users",
    )):
        altered=d/f'object-{i}.sqlite3';candidate=d/f'object-copy-{i}.sqlite3'
        backup(current,altered)
        with sqlite3.connect(altered) as conn:
            conn.execute(ddl)
            assert conn.execute('SELECT count(*) FROM pilot_users WHERE admin=0').fetchone()[0]==1
        original=altered.read_bytes()
        try:
            restore_copy(altered,candidate)
        except ValueError:
            pass
        else:
            raise AssertionError('Unexpected SQLite behaviour accepted')
        assert not candidate.exists() and altered.read_bytes()==original
    print('PASS restore: unexpected triggers and views refused before session revocation')

