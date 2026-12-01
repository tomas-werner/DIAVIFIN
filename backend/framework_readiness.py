"""RC32.2F: documentary coverage, version transitions and mapping drift.
Does not implement specialised statements or infer legal applicability.
"""
from collections import Counter
from datetime import timedelta
from fastapi import HTTPException
from . import accounting_reference as ar
from . import business_cycle as b
from .accounting_frameworks import DEFAULT,compatible


def mapping_report(accounts, profile):
    """Inventory-wide review, not a certification of an individual balance."""
    maps={m['account_id']:m for m in profile['mappings']}
    inv={a['id']:a for a in accounts}
    rows=[]
    for a in accounts:
        m=maps.get(a['id'])
        if not a['active']:state='INACTIVE_MAPPED' if m else 'INACTIVE'
        elif a['issues']:state='ACCOUNT_ISSUE'
        elif not compatible(profile['standard']):state='SECTORAL_MODEL_REQUIRED'
        elif m and m['account']!=a:state='REFERENCE_CHANGED'
        elif m and m['bucket']=='EXCLUDED':state='EXCLUDED_DOCUMENTED'
        elif not a['leaf']:state='GROUP_ACCOUNT'
        elif m:state='MAPPED'
        else:state='UNMAPPED_LEAF'
        rows.append({'account_id':a['id'],'code':a['code'],'name':a['name'],
                     'bucket':m['bucket'] if m else None,'control':state})
    for aid in sorted(set(maps)-set(inv)):
        old=maps[aid]['account']
        rows.append({'account_id':aid,'code':old['code'],'name':old['name'],
                     'bucket':maps[aid]['bucket'],'control':'MISSING_ACCOUNT'})
    return {'counts':dict(Counter(x['control'] for x in rows)),'rows':rows}


def report(rec,cid):
    """One report per active fiscal year; boundaries from actual version dates.
    A multi-version year is not automatically a single valid annual model.
    """
    accounts=ar.inventory(rec,cid);all_profiles=ar.profiles(rec,cid);result=[]
    for code,fy in sorted(rec.values(),key=lambda p:(str(ar.val(p[1],'start_date') or ''),p[1]['id'])):
        if code!='core.fiscal_year' or not ar.active(fy) or fy.get('company')!=cid:continue
        start,end=b.iso(ar.val(fy,'start_date')),b.iso(ar.val(fy,'end_date'))
        out={'year_id':fy['id'],'label':ar.val(fy,'label'),'start':str(start) if start else None,
             'end':str(end) if end else None,'segments':[],'mapping_counts':{},'annual_profile_id':None,'standard':None}
        result.append(out)
        if not start or not end or start>end or end.year>=9999:
            out.update(control='INVALID_YEAR',detail='Dates exercice invalides ou hors limites.');continue
        ps=[(r,m) for r,m in all_profiles if r['year']==fy['id']]
        exclusive=end+timedelta(days=1);boundaries={start,exclusive}
        for _,m in ps:
            a,z=b.iso(m['profile']['valid_from']),b.iso(m['profile']['valid_until'])
            if a and z and a<=end and z>=start:
                boundaries.update((max(start,a),min(exclusive,z+timedelta(days=1))))
        ordered=sorted(boundaries)
        for a,z in zip(ordered,ordered[1:]):
            seg={'start':a.isoformat(),'end':(z-timedelta(days=1)).isoformat()}
            try:
                chosen=ar.effective_profile(rec,cid,fy['id'],seg['start'],seg['end'])
                if chosen:
                    r,m=chosen;standard=m['profile']['standard']
                    seg.update(profile_id=r['id'],version=m['version'],standard=standard,control='COMMON_ENGINE' if compatible(standard) else 'DOCUMENTARY_ONLY')
                else:seg.update(profile_id=None,version=None,standard=DEFAULT,control='IMPLICIT_DEFAULT')
            except HTTPException as e:seg.update(profile_id=None,version=None,standard=None,control='UNCOVERED',detail=e.detail)
            if out['segments'] and all(out['segments'][-1].get(k)==seg.get(k) for k in ('profile_id','version','standard','control','detail')):
                out['segments'][-1]['end']=seg['end']
            else:out['segments'].append(seg)
        try:
            chosen=ar.effective_profile(rec,cid,fy['id'],start,end)
            if not chosen:out.update(control='IMPLICIT_DEFAULT',standard=DEFAULT,detail='Socle historique implicite ; documenter le referentiel avant cloture.')
            else:
                r,m=chosen;standard=m['profile']['standard'];status='COMMON_ENGINE' if compatible(standard) else 'DOCUMENTARY_ONLY'
                out.update(control=status,standard=standard,annual_profile_id=r['id'],profile_version=m['version'],mapping_counts=mapping_report(accounts,m['profile'])['counts'],detail='Compatibilite du socle, pas certification reglementaire.' if compatible(standard) else 'Moteur sectoriel non implemente ; traitements CGNC bloques.')
        except HTTPException as e:
            out.update(control='UNCOVERED' if any(s['control']=='UNCOVERED' for s in out['segments']) else 'MULTI_VERSION',detail=e.detail)
    return {'years':result,'note':'Couverture documentaire par exercice. Moteurs sectoriels et conformite reglementaire non certifies. Les compteurs de mapping portent sur le plan actuel, pas sur les seules lignes de balance.'}


def carryover(rec,cid,source_id,target_year):
    """Return a draft only. Keep exact unchanged mappings; never carry tax rules."""
    source=ar.record(rec,source_id,ar.BATCH,cid)
    if ar.val(source,'target_code')!=ar.TARGET:ar.fail('Profil source introuvable.',404)
    m=ar.receipt(source);profile=m['profile'];fy=ar.record(rec,target_year,'core.fiscal_year',cid)
    sy=ar.record(rec,source['year'],'core.fiscal_year',cid)
    start,end,ss,se=[b.iso(x) for x in (ar.val(fy,'start_date'),ar.val(fy,'end_date'),ar.val(sy,'start_date'),ar.val(sy,'end_date'))]
    if not all((start,end,ss,se)) or not ss<=se<start<=end:ar.fail('Choisir un exercice cible ulterieur sans chevauchement.')
    current=ar.effective_profile(rec,cid,sy['id'],ss,se)
    if not current or current[0]['id']!=source_id:ar.fail('Reprendre uniquement la version annuelle applicable de la source.',409)
    prior=ar.prior_profile(rec,cid,target_year,start)
    if not prior or prior[0]['id']!=source_id:ar.fail('Une version anterieure plus recente existe : revoir le dernier referentiel applicable.',409)
    from .annual_close import locks
    if b.truth(ar.val(fy,'closed')) or locks(rec,cid,target_year):ar.fail('Exercice cible ferme ou verrouille.',409)
    if any(r['year']==target_year for r,_ in ar.profiles(rec,cid)):ar.fail('Exercice cible deja documente : revoir sa version existante.',409)
    standard=profile['standard']
    # Reuse the existing profile validation, including PCSI date boundaries.
    draft=ar.Profile(revision=0,year_id=target_year,standard=standard,valid_from=str(start),valid_until=str(end),source_reference='A confirmer',confirm_documented=False)
    ar.period_context(rec,cid,draft)
    audit=mapping_report(ar.inventory(rec,cid),profile);states={x['account_id']:x['control'] for x in audit['rows']}
    mappings=[];excluded=[]
    for x in profile['mappings']:
        state=states.get(x['account_id'],'MISSING_ACCOUNT')
        if state in ('MAPPED','EXCLUDED_DOCUMENTED'):
            mappings.append({k:x[k] for k in ('account_id','bucket','justification')})
        else:excluded.append({'account_id':x['account_id'],'code':x['account']['code'],'control':state})
    return {'source_profile_id':source_id,'source_profile_version':m['version'],'source_profile_sha256':m['sha256'],
            'year_id':target_year,'standard':standard,'valid_from':str(start),'valid_until':str(end),
            'mappings':mappings,'excluded_mappings':excluded,'rules':[],'fiscal_rules':[],'source_reference':'',
            'confirm_documented':False,'omitted_tax_rules':len(profile['rules'])+len(profile.get('fiscal_rules',[])),
            'note':'Brouillon a recontroler ; source documentaire et confirmation nouvelles requises. Aucune regle fiscale reconduite.'}
