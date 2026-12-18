"""V0.4 index migration / verification; backup before migration.
Run with the same DIAVIFIN_DATABASE_URL as the local server, preferably stopped.
No destructive repair. SQLAlchemy initializes the additive tables if absent.
"""
import argparse,json
from sqlalchemy import select,func
from backend import collaboration as c


def run(apply=False):
    db=c.engine();result={'workspaces':0,'records':0,'pending':0,'migrated':0}
    with db.connect() as conn:wids=conn.execute(select(c.spaces.c.id)).scalars().all()
    for wid in wids:
        with db.begin() as conn:
            # Serialized with normal writes; this command is for a database operator.
            c.serialize_workspace(conn,wid)
            space=conn.execute(select(c.spaces).where(c.spaces.c.id==wid)).mappings().one()
            expected=c.record_map(json.loads(space['state']))
            checkpoint=conn.execute(select(c.index_checkpoints.c.revision).where(c.index_checkpoints.c.workspace_id==wid)).scalar_one_or_none()
            result['workspaces']+=1
            if checkpoint is None:
                result['pending']+=1
                if not apply:continue
                c.ensure_record_index(conn,space);result['migrated']+=1
            elif checkpoint!=space['revision']:
                raise RuntimeError(f'{wid}: révision index incohérente. Ne pas écraser, restaurer/diagnostiquer.')
            from backend.pilot_repository import verify_head, verify_history
            try:
                verify_head(conn, space)
                verify_history(conn, space)
            except Exception as exc:raise RuntimeError(f'{wid}: incohérence du registre; ne pas écraser, restaurer/diagnostiquer.') from exc
            result['records']+=len(expected)
    return result


def verify_all():
    result=run(False)
    if result['pending']:raise RuntimeError('Migration en attente pour '+str(result['pending'])+' dossier(s).')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description='DIAVIFIN V0.4 : vérifier/migrer le registre SQL du pilote')
    p.add_argument('--apply',action='store_true',help='Créer les lignes de reprise après sauvegarde de la base')
    a=p.parse_args();r=run(a.apply);print(json.dumps(r,ensure_ascii=False,indent=2))
    if r['pending']>r['migrated']:raise SystemExit(2)
