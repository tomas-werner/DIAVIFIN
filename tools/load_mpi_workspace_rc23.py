#!/usr/bin/env python3
"""Import the private RC23 work state in a NEW empty authenticated workspace.
Runs over loopback only. No official posting, no remote hosting, no overwrite.
"""
import argparse, getpass, json, sys
from pathlib import Path
from urllib.request import build_opener, HTTPCookieProcessor, Request
from urllib.error import HTTPError
from urllib.parse import urlparse
ROOT=Path(__file__).resolve().parents[1]

def load(call,state):
    info=call('/admin/workspaces','POST',{'label':'MY PROMOTION IMMOBILIÈRE · reprise Sage RC23'})
    wid=info['id']; url='/workspaces/'+wid
    try:
        previous=call(url)
        if previous['revision']!=0 or previous['state']['rows'] or previous['state']['imports']:raise RuntimeError('Le dossier n’est pas vide.')
        data=call(url,'PUT',{'revision':0,'state':state})
    except Exception:
        print('Dossier nouvellement créé, reprise non confirmée:',wid,file=sys.stderr);raise
    return wid,data['revision']

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--url',default='http://127.0.0.1:8080');p.add_argument('--login',required=True);p.add_argument('--state',type=Path,default=ROOT/'private'/'mpi_workspace.json');args=p.parse_args()
    u=urlparse(args.url)
    if u.scheme not in ('http','https') or u.hostname not in ('127.0.0.1','localhost','::1') or u.path not in ('','/') or u.query or u.fragment or u.username:raise SystemExit('URL locale loopback uniquement.')
    opener=build_opener(HTTPCookieProcessor());base=args.url.rstrip('/')+'/api/collab'; headers={'X-DIAVIFIN-Request':'workspace','Content-Type':'application/json'}
    def call(path,method='GET',body=None):
        req=Request(base+path,data=None if body is None else json.dumps(body,ensure_ascii=False).encode(),headers=headers,method=method)
        try:
            with opener.open(req,timeout=90) as r:return json.load(r)
        except HTTPError as e:raise RuntimeError(f'API {e.code}: '+e.read().decode(errors='replace')[:400]) from None
    state=json.loads(args.state.read_text(encoding='utf-8'));print('Ce script crée un nouveau dossier privé, réservé initialement à l’administrateur. Aucun mouvement Sage ne sera comptabilisé dans le registre contrôlé.')
    if input('Confirmer la création du dossier MPI (OUI) : ')!='OUI':raise SystemExit('Annulé.')
    call('/login','POST',{'login':args.login,'password':getpass.getpass('Mot de passe : '),'otp':getpass.getpass('Code MFA (vide si non configuré) : ')})
    wid,rev=load(call,state);print('Dossier créé, révision',rev);print(args.url.rstrip('/')+'/workspace/'+wid)
if __name__=='__main__':main()
