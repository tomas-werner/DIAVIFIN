/* Shared workspace bridge. The existing standalone local prototype is preserved. */
const sharedPath=location.pathname.match(/^\/workspace\/([a-f0-9-]{36})\/?$/i);
let shared=null, sharedSaved='', sharedSaving=false, sharedError='', sharedLoading=false;
const isShared=()=>!!sharedPath;
const snapshot=()=>{const s=structuredClone(S);s.prefs={};s.views={};return s};
function snapshotText(){return JSON.stringify(snapshot())}
function sharedDirty(){return !!shared&&snapshotText()!==sharedSaved}
async function sharedApi(suffix='',method='GET',body){let r=await fetch('/api/collab/workspaces/'+encodeURIComponent(sharedPath[1])+suffix,{method,cache:'no-store',headers:{'Content-Type':'application/json','X-DIAVIFIN-Request':'workspace'},...(body?{body:JSON.stringify(body)}:{})});let d=await r.json();if(!r.ok){let e=new Error(typeof d.detail==='string'?d.detail:d.detail?.message||'Requête invalide.');e.status=r.status;e.detail=d.detail;throw e}return d}
function sharedBar(){if(!isShared()){let top=$('#top');if(location.protocol==='http:'&&['localhost','127.0.0.1'].includes(location.hostname)&&!top.querySelector('#portalLink')){let a=document.createElement('a');a.id='portalLink';a.href='/collaboration';a.textContent='Collaboration';a.className='collab-link';top.append(a)}return}if(!shared)return;let bar=$('#sharedbar');if(!bar){bar=document.createElement('div');bar.id='sharedbar';bar.className='sharedbar';$('#top').before(bar)}const dirty=sharedDirty();bar.innerHTML=`<div class="sharedmeta"><strong>${esc(shared.label)}</strong><span>Version ${shared.revision} · ${esc(({viewer:'Lecture seule',editor:'Saisie',reviewer:'Contrôle'})[shared.role])}</span><span class="${sharedError?'shared-error':dirty?'shared-pending':'shared-ok'}" role="status">${esc(sharedError||(sharedSaving?'Enregistrement en cours…':dirty?'Modifications non enregistrées':'Synchronisé'))}</span></div><div class="sharedactions"><button id="sharedSave" class="primary small" ${shared.role==='viewer'||!dirty||sharedSaving?'disabled':''}>Enregistrer au serveur</button><button id="sharedReload" class="small" ${sharedSaving?'disabled':''}>Recharger</button><button id="sharedHistory" class="small">Versions</button><button id="sharedRecords" class="small">Registre SQL</button><button id="sharedRights" class="small">Mes droits</button><button id="sharedExport" class="small">Copie JSON</button><a class="collab-link" href="/workspace/${encodeURIComponent(sharedPath[1])}/import-center">Centre des imports</a><a class="collab-link" href="/workspace/${encodeURIComponent(sharedPath[1])}/vault">Coffre documentaire</a><a class="collab-link" href="/collaboration">Mes dossiers</a></div>`;$('#sharedSave').onclick=saveShared;$('#sharedReload').onclick=()=>loadShared(true);$('#sharedHistory').onclick=sharedHistory;$('#sharedRecords').onclick=()=>sharedRecordRegister();$('#sharedRights').onclick=showWriteRights;$('#sharedExport').onclick=()=>download('DIAVIFIN_dossier_'+sharedPath[1]+'.json',JSON.stringify(snapshot(),null,2),'application/json');let local=$('#top .pill.neutral');if(local)local.textContent='PARTAGÉ';let footer=$('.sidefoot');if(footer)footer.innerHTML='DIAVIFIN · V4.0 RC2<br>Pilote partagé · hors production';let note=$('#main .footer-note');if(note)note.textContent='Dossier partagé : enregistrez explicitement au serveur. Les calculs restent indicatifs. Sauvegarde par ligne quand possible ; contexte et imports par instantané. Les tables financières spécialisées restent à connecter.';
// Keep one company per dossier and prevent unsafe local workflow customization/reset.
for(const b of document.querySelectorAll('[data-action="reset"],[data-action="restoreBackup"],[data-action="saveWorkflow"],[data-action="workflow"]'))b.disabled=true;
if(companies().length)for(const b of document.querySelectorAll('[data-action="new"][data-id="core.company"],[data-action="duplicate"][data-id^="core.company|"]'))b.disabled=true;
if(shared.role==='viewer')for(const b of document.querySelectorAll('[data-action]'))if(sharedMutations.has(b.dataset.action))b.disabled=true;
if(shared.role!=='reviewer')for(const b of document.querySelectorAll('[data-action]'))if(['newModule','saveModule','newCustomForm','saveCustomForm','newField','saveField','formulaSave'].includes(b.dataset.action))b.disabled=true;
}
const sharedMutations=new Set(['new','duplicate','delete','restore','save','advance','reject','revise','bulk','bulkApply','sageApply','deleteImport','restoreImport','reset','restoreBackup','newModule','saveModule','newCustomForm','saveCustomForm','newField','saveField','workflow','saveWorkflow','formulaSave','logTask']);
// Capture before the legacy event handlers. Server authorization remains authoritative.
document.addEventListener('click',e=>{if(!isShared()||!shared)return;let b=e.target.closest('[data-action]');if(!b)return;let a=b.dataset.action,id=b.dataset.id||'';let denied=(shared.role==='viewer'&&sharedMutations.has(a))||['reset','restoreBackup','workflow','saveWorkflow'].includes(a)||((a==='new'||a==='duplicate')&&id.split('|')[0]==='core.company'&&companies().length)||(shared.role!=='reviewer'&&['advance','reject'].includes(a)&&draft?.status!=='draft')||(shared.role!=='reviewer'&&['newModule','saveModule','newCustomForm','saveCustomForm','newField','saveField','formulaSave'].includes(a));if(denied){e.preventDefault();e.stopImmediatePropagation();toast('Action non autorisée dans ce dossier partagé.')}},true);
document.addEventListener('dblclick',e=>{if(isShared()&&shared?.role==='viewer'&&e.target.closest('[data-edit-cell]'))e.stopImmediatePropagation()},true);
document.addEventListener('keydown',e=>{if(isShared()&&shared?.role==='viewer'&&((e.ctrlKey||e.metaKey)&&e.key==='s'||e.key==='Enter'&&e.target.matches('[data-edit-cell]'))){e.preventDefault();e.stopImmediatePropagation()}},true);
document.addEventListener('submit',e=>{if(isShared()&&shared?.role==='viewer'&&e.target.id==='entryForm'){e.preventDefault();e.stopImmediatePropagation()}},true);
async function loadShared(reload=false){if(sharedLoading||sharedSaving)return;if(reload&&!stCancel())return;if(reload&&((sharedDirty()||draft?.dirty)&&!confirm('Recharger la version serveur et abandonner les modifications non enregistrées ? Exportez une copie si nécessaire.')))return;sharedLoading=true;try{let r=await sharedApi();S=safeBackup(r.state);S.prefs.company=companies()[0]?.id||'';S.prefs.year=years().at(-1)?.id||'';shared=r;uxLoadProfile();sharedSaved=snapshotText();sharedError='';draft=null;sagePreview=null;bulkPreview=null;page='home';tabs=['home'];if(!reload){const params=new URLSearchParams(location.search),form=params.get('form'),year=params.get('year');if(year&&years().some(y=>y.id===year))S.prefs.year=year;if(['operations.party','treasury.bank_statement','treasury.bank_transaction','operations.invoice','operations.invoice_line','operations.invoice_due','treasury.payment','operations.payment_allocation','treasury.reconciliation','operations.fixed_asset','operations.asset_movement'].includes(form)&&formOf(form)){page='form:'+form;tabs.push(page)}}$('#overlay').classList.remove('show','studio-wide');storageOK=true;localAPI=true;render();if(reload)toast('Version serveur chargée.')}catch(e){sharedError=e.message;if(!shared){$('#main').innerHTML=`<div class="card"><h1>Dossier indisponible</h1><p class="sub">${esc(e.message)}</p><p><a href="/collaboration">Se connecter / mes dossiers</a></p></div>`}else sharedBar()}finally{sharedLoading=false}}
// Diff against the last server snapshot. Imports/configuration/context changes
// use the original full-save CAS path. Other row changes use transactional PATCH.
function buildSharedBatch(data){
  if(!shared?.row_revisions)return null;
  const before=JSON.parse(sharedSaved);
  const eq=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  if(Object.keys(data).some(k=>!['rows','audit'].includes(k)&&!eq(data[k],before[k])))return null;
  const old=new Map(),changes=[];
  for(const [code,rs] of Object.entries(before.rows))for(const r of rs)old.set(r.id,{code,r});
  for(const [code,rs] of Object.entries(data.rows))for(const r of rs){
    const prev=old.get(r.id);old.delete(r.id);
    if(prev&&prev.code===code&&eq(prev.r,r))continue;
    if(['core.company','core.fiscal_year'].includes(code)||prev&&prev.code!==code)return null;
    changes.push({form_code:code,expected_revision:Object.hasOwn(shared.row_revisions,r.id)?shared.row_revisions[r.id]:null,record:r});
  }
  if(old.size||!changes.length||changes.length>500)return null;
  return {base_revision:shared.revision,changes};
}
async function saveShared(){
  if(!shared||sharedSaving||shared.role==='viewer'||!sharedDirty())return;
  if(draft?.dirty){toast('Enregistrez ou fermez d’abord le formulaire ouvert.');return}
  sharedSaving=true;sharedError='';const data=snapshot(),sent=JSON.stringify(data),batch=buildSharedBatch(data);
  sharedBar();$('#shell').inert=true;$('#overlay').inert=true;
  try{
    const r=batch?await sharedApi('/records','PATCH',batch):await sharedApi('','PUT',{revision:shared.revision,state:data});
    shared.revision=r.revision;shared.row_revisions=r.row_revisions;
    if(batch){
      const prefs=S.prefs,views=S.views;
      S=safeBackup(r.state);S.prefs=prefs;S.views=views;
      sharedSaved=snapshotText();
      toast('Transaction par ligne enregistrée · version '+r.revision+'.');
      render();
    }else{sharedSaved=sent;toast('Version serveur '+r.revision+' enregistrée.');}
  }catch(e){
    const ids=e.detail?.record_ids;
    sharedError=e.status===409?'Conflit : '+(ids?.length?ids.length+' ligne(s) modifiée(s) par un autre utilisateur. ':'')+'Votre copie est conservée. Exportez-la avant rechargement.':e.message;
    toast(sharedError);
  }finally{sharedSaving=false;$('#shell').inert=false;$('#overlay').inert=false;sharedBar()}
}
let recordRegisterOffset=0;
async function sharedRecordRegister(offset=0,filter='',yearOnly=false,statusFilter='',archived=false,expectedRevision=null){
  try{
    const params=new URLSearchParams({offset:String(offset),limit:'30',include_deleted:String(archived)});
    if(expectedRevision!==null)params.set('expected_workspace_revision',String(expectedRevision));
    if(filter)params.set('form_code',filter);
    if(yearOnly&&S.prefs.year)params.set('year_id',S.prefs.year);
    if(statusFilter)params.set('status',statusFilter);
    const d=await sharedApi('/records?'+params.toString());recordRegisterOffset=offset;
    const content=`<div class="notice">Registre des enregistrements sauvegardés sur le serveur. Les brouillons non enregistrés n'y figurent pas. Les imports Sage restent stockés séparément dans l'instantané.</div><div class="formgrid"><div><label>Formulaire</label><select id="recordFilter"><option value="">Tous les formulaires</option>${allForms().map(f=>`<option value="${esc(f.code)}" ${filter===f.code?'selected':''}>${esc(f.label)}</option>`).join('')}</select></div><div><label>Statut</label><select id="recordStatus"><option value="">Tous</option>${S.workflow.map(x=>`<option value="${esc(x)}" ${statusFilter===x?'selected':''}>${esc(x)}</option>`).join('')}</select></div><div><label><input id="recordYear" type="checkbox" ${yearOnly?'checked':''} ${S.prefs.year?'':'disabled'}> Exercice sélectionné</label><label><input id="recordArchived" type="checkbox" ${archived?'checked':''}> Inclure corbeille</label></div><div><button id="recordSearch" class="primary small">Filtrer</button></div></div><div class="tablewrap"><table><thead><tr><th>Formulaire</th><th>Enregistrement</th><th>Statut</th><th>Révision</th><th>Historique</th></tr></thead><tbody>${d.records.map(x=>`<tr><td>${esc(formOf(x.form_code)?.label||x.form_code)}</td><td>${esc(rowLabel(x.record))}</td><td>${esc(x.record.deleted?'Archivé':x.record.status)}</td><td>${esc(x.revision)}</td><td><button class="small record-history" data-rid="${esc(x.record.id)}">Voir</button></td></tr>`).join('')}</tbody></table></div><p class="sub">${d.total} enregistrement(s) · dossier version ${d.workspace_revision} · ${d.total?offset+1:0}–${offset+d.records.length}</p>`;
    showDialog('Registre SQL','Index transactionnel et historique individuel',content,`<button id="recordPrev" ${offset<=0?'disabled':''}>Précédent</button><button id="recordNext" ${offset+30>=d.total?'disabled':''}>Suivant</button>${btn('close','','Fermer')}`);
    const refresh=(o,revision)=>sharedRecordRegister(o,filter,yearOnly,statusFilter,archived,revision);
    $('#recordSearch').onclick=()=>sharedRecordRegister(0,$('#recordFilter').value,$('#recordYear').checked,$('#recordStatus').value,$('#recordArchived').checked);$('#recordPrev').onclick=()=>refresh(Math.max(0,offset-30),d.workspace_revision);$('#recordNext').onclick=()=>refresh(offset+30,d.workspace_revision);
    document.querySelectorAll('.record-history').forEach(b=>b.onclick=()=>sharedRowHistory(b.dataset.rid,()=>sharedRecordRegister(offset,filter,yearOnly,statusFilter,archived)));
  }catch(e){toast(e.status===409?'Registre modifié : utilisez Filtrer pour revenir à la première page.':e.message)}
}
async function sharedRowHistory(rid,back){
  try{
    const history=await sharedApi('/records/'+encodeURIComponent(rid)+'/history');
    showDialog('Historique de la ligne','Auteur authentifié · 50 dernières révisions',tableHTML(['Révision','Date','Auteur','Action'],history.map(x=>[x.revision,new Date(x.created*1000).toLocaleString('fr-FR'),x.actor,x.action]))+`<p class="sub">Baseline = état de reprise V0.3b, pas auteur initial de la ligne.</p><label>Version à examiner</label><select id="rowVersion">${history.map((x,i)=>`<option value="${i}">Version ${esc(x.revision)}</option>`).join('')}</select><pre id="rowVersionData" style="white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px;max-height:380px;overflow:auto"></pre>`,`<button id="rowBack">Retour au registre</button>${btn('close','','Fermer')}`);
    const view=()=>{$('#rowVersionData').textContent=JSON.stringify(history[Number($('#rowVersion').value)]?.record?.values||{},null,2)};$('#rowVersion').onchange=view;$('#rowBack').onclick=back;view();
  }catch(e){toast(e.message)}
}
async function sharedHistory(){try{let list=await sharedApi('/history');showDialog('Historique serveur','Versions conservées et auteur authentifié',tableHTML(['Version','Date','Auteur','Résumé'],list.map(r=>[r.revision,new Date(r.created*1000).toLocaleString('fr-FR'),r.actor,r.summary]))+`<p class="sub" style="margin-top:12px">Télécharger un instantané historique : choisir un numéro de version.</p><select id="historyRevision">${list.map(r=>`<option value="${r.revision}">${r.revision}</option>`).join('')}</select>`,`<button id="downloadHistorical">Exporter la version</button>${btn('close','','Fermer')}`);$('#downloadHistorical').onclick=async()=>{try{let v=$('#historyRevision').value;let r=await sharedApi('/history/'+encodeURIComponent(v));download('DIAVIFIN_version_'+v+'.json',JSON.stringify(r.state,null,2),'application/json')}catch(e){toast(e.message)}}}catch(e){toast(e.message)}}
window.addEventListener('beforeunload',e=>{if(isShared()&&(sharedDirty()||draft?.dirty||sharedSaving)){e.preventDefault();e.returnValue=''}});

async function showWriteRights(){try{const d=await sharedApi('/write-policy'),p=d.policy,L={create:'Créer',edit:'Modifier',submit:'Soumettre',review:'Contrôler',approve:'Approuver',return:'Retourner',delete:'Retirer',restore:'Restaurer',imports:'Imports Sage',configuration:'Configuration',vault_deposit:'Dépôt documentaire',vault_withdraw:'Retrait documentaire'};const rows=d.families.map(f=>[f.label,p?(p.families[f.code]||[]).map(x=>L[x]||x).join(' · ')||'Aucune écriture':'Droits du rôle']);const desc=d.role==='viewer'?'Lecture seule : aucune écriture, quelles que soient les cases.':p?'Politique d’écriture en vigueur. Les droits du rôle et les contrôles métier restent applicables.':'Droits historiques du rôle (politique explicite absente).';showDialog('Mes habilitations',desc,'<p class="sub">Le dossier reste lisible selon le rôle. Les restrictions sont vérifiées par le serveur lors de la sauvegarde.</p>'+tableHTML(['Famille','Actions supplémentaires permises'],rows)+'<p class="sub">Opérations complémentaires : '+esc(p?p.special.map(x=>L[x]||x).join(' · ')||'Aucune':'Droits du rôle')+'</p>',btn('close','','Fermer'))}catch(e){toast(e.message)}}
