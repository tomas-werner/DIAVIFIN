#!/usr/bin/env python3
"""Build a private, reproducible Sage work state; never uploads or posts entries."""
import argparse, json, hashlib, re
from collections import Counter, defaultdict
from datetime import datetime, date, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid5, NAMESPACE_URL
ROOT=Path(__file__).resolve().parents[1]

def ident(*parts): return str(uuid5(NAMESPACE_URL,'diavifin:mpi:'+':'.join(map(str,parts))))
def units(s, blank=0):
    s=s.strip().replace(',','.')
    if not s:return blank
    if not re.fullmatch(r'-?\d+(?:\.\d{1,4})?',s):raise ValueError('Montant invalide')
    n=int(Decimal(s)*10000)
    if abs(n)>9007199254740991:raise ValueError('Montant hors limite JS')
    return n

def parse(path,year):
    raw=path.read_bytes(); text=raw.decode('cp850'); lines=[]; seen=set(); last={}; counts=Counter(); errors=[]; alerts=[]; totD=totC=openingD=openingC=ran=missing=balErrors=duplicates=0
    for n,line in enumerate(text.splitlines(),1):
        if not line.strip():continue
        try:
            ac,ds,j,p,lab,letter,d,c,b=[x.strip() for x in line.split('\t')]
            day=datetime.strptime(ds,'%d%m%y').date()
            if day.year!=year or not re.fullmatch(r'[1-8][0-9]{3,15}',ac) or not j or not lab:raise ValueError('Référence ou date invalide')
            dr,cr,rep=units(d),units(c),units(b,None)
            if dr<0 or cr<0 or (dr and cr):raise ValueError('Montant débit/crédit invalide')
            day=day.isoformat(); cum=last.get(ac,0)+dr-cr;last[ac]=cum
            if rep!=cum and not(rep is None and cum==0):
                balErrors+=1
                if len(alerts)<30:alerts.append([n,'Solde cumulé différent ou manquant',ac])
            key=(ac,day,j,p,lab,letter,dr,cr,rep)
            duplicates+=key in seen;seen.add(key)
            totD+=dr;totC+=cr;counts[j]+=1;missing+=not p
            if j.upper()=='RAN':ran+=1;openingD+=dr;openingC+=cr
            lines.append([*key,n])
        except Exception as e:errors.append([n,str(e)])
    if errors or not lines or totD!=totC:raise ValueError(f'{path.name}: {len(errors)} erreurs, écart global {totD-totC}')
    return dict(id=ident('import',year),company=ident('company'),year=ident('year',year),name=path.name,encoding='CP850',hash=hashlib.sha256(raw).hexdigest(),lines=lines,errors=errors,alerts=alerts,totD=totD,totC=totC,openingD=openingD,openingC=openingC,ran=ran,missing=missing,balErrors=balErrors,duplicates=duplicates,min=min(x[1] for x in lines),max=max(x[1] for x in lines),accounts=len(last),counts=dict(counts),periodError='',created='2026-11-30T00:00:00Z')

# Labels of roots are indicative only, not the actual Sage account labels.
ROOT_LABELS={'1111':'Capital social','1169':'Report à nouveau débiteur','1199':'Résultat net débiteur','1481':'Emprunts auprès des établissements de crédit','2311':'Terrains nus','3121':'Matières premières','3131':'Biens en cours','3151':'Produits finis','3411':'Avances et acomptes versés aux fournisseurs','3421':'Clients','3455':'État, TVA récupérable','3456':'État, crédit de TVA','4411':'Fournisseurs','4421':'Clients, avances et acomptes reçus','4455':'État, TVA facturée','5141':'Banques (soldes débiteurs)','5161':'Caisses','5541':'Banques (soldes créditeurs)','6121':'Achats de matières premières','6171':'Rémunérations du personnel','6311':'Intérêts des emprunts et dettes','7131':'Variation des stocks de produits en cours'}
JOURNAL_NAMES={'ACH':('Achats','purchase'),'OD':('Opérations diverses','general'),'RAN':('À-nouveaux historiques','opening'),'PAIE':('Paie','general'),'TVA':('TVA','general'),'CAISS':('Caisse','cash'),'AN':('À-nouveaux','opening'),'VT':('Ventes','sale'),'BQ':('Banque','bank'),'AC':('Achats','purchase'),'CA':('Caisse','cash')}
def build(src):
    imports=[parse(src/f'mpi {y}.txt',y) for y in range(2023,2027)]; co=ident('company');rows={};stamp='2026-11-30T00:00:00Z'
    def add(code,id,company,year,values):
        rows.setdefault(code,[]).append(dict(id=id,company=company,year=year,values=values,status='draft',version=1,created=stamp,updated=stamp))
    add('core.company',co,'','',dict(code='MPI',legal_name='MY PROMOTION IMMOBILIÈRE',country_code='MA',currency_code='MAD',accounting_standard='CGNC',main_activity='Promotion immobilière',active=True))
    for y,b in zip(range(2023,2027),imports):
        yi=ident('year',y); add('core.fiscal_year',yi,co,'',dict(label=str(y),start_date=f'{y}-01-01',end_date=f'{y}-12-31',closed=False))
        add('core.period',ident('period',y),co,yi,dict(fiscal_year_id=yi,label=str(y),period_type='year',start_date=f'{y}-01-01',end_date=f'{y}-12-31',closed=False))
        if b['max']!=f'{y}-12-31':add('core.period',ident('coverage',y),co,yi,dict(fiscal_year_id=yi,label='Arrêté Sage '+b['max'],period_type='custom',start_date=f'{y}-01-01',end_date=b['max'],closed=False))
    codes=sorted({x[0] for b in imports for x in b['lines']})
    for ac in codes:
        k=ac[0]; nature={'1':'other','2':'asset','3':'asset','4':'liability','5':'other','6':'expense','7':'income','8':'other'}[k]
        if ac.startswith('11'):nature='equity'
        if ac.startswith('14') or ac.startswith('55'):nature='liability'
        if ac.startswith('51'):nature='asset'
        hint=ROOT_LABELS.get(ac[:4]); name='Compte Sage '+ac+(' · '+hint+' (racine indicative)' if hint else ' · intitulé à confirmer')
        add('accounting.account',ident('account',ac),co,'',dict(code=ac,name=name,account_class=k,nature=nature,active=True,source_type='import'))
    for j in sorted({x[2] for b in imports for x in b['lines']}|{'VT','AC','BQ','CA','AN','OD'}):
        name,typ=JOURNAL_NAMES.get(j,(j+' · intitulé à confirmer','bank' if j.startswith(('BQ','CDM')) else 'general'))
        add('accounting.journal',ident('journal',j),co,'',dict(code=j,name=name,journal_type=typ,source_type='import'))
    # The actual extract has no official account label; no inferred tiers, tax numbers or share capital.
    return dict(version=1,rows=rows,imports=imports,customForms=[],customModules=[],customFields={},formulas=[],workflow=['draft','submitted','reviewed','approved'],audit=[],prefs={'company':co,'year':ident('year',2026)},views={})

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,default=ROOT/'private');p.add_argument('--output',type=Path,default=ROOT/'private'/'mpi_workspace.json');args=p.parse_args(); s=build(args.source);args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(s,ensure_ascii=False,separators=(',',':')),encoding='utf-8');
    for b in s['imports']:print(b['name'],len(b['lines']),b['min'],b['max'],'D/C',Decimal(b['totD'])/10000,'RAN',b['ran'],'pièces absentes',b['missing'],'soldes différents',b['balErrors'],'doublons',b['duplicates'])
    print('Comptes distincts:',len(s['rows']['accounting.account']))
