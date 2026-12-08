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
async function loadShared(reload=false){if(sharedLoading||sharedSaving)return;if(reload&&!stCancel())return;if(reload&&((sharedDirty()||draft?.dirty)&&!confirm('Recharger la version serveur et abandonner les modifications non enregistrées ? Exportez une copie si nécessaire.')))return;sharedLoading=true;try{let r=await sharedApi();S=safeBackup(r.state);S.prefs.company=companies()[0]?.id||'';S.prefs.year=years().at(-1)?.id||'';shared=r;uxLoadProfile();sharedSaved=snapshotText();sharedError='';draft=null;sagePreview=null;bulkPreview=null;page='home';tabs=['home'];if(!reload){const params=new URLSearchParams(location.search),form=params.get('form'),year=params.get('year');if(year&&years().some(y=>y.id===year))S.prefs.year=year;if(C.forms.some(f=>f.code===form)&&formOf(form)){page='form:'+form;tabs.push(page)}}$('#overlay').classList.remove('show','studio-wide');storageOK=true;localAPI=true;render();if(reload)toast('Version serveur chargée.')}catch(e){sharedError=e.message;if(!shared){$('#main').innerHTML=`<div class="card"><h1>Dossier indisponible</h1><p class="sub">${esc(e.message)}</p><p><a href="/collaboration">Se connecter / mes dossiers</a></p></div>`}else sharedBar()}finally{sharedLoading=false}}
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
let recordRegisterOffset=0, recordRegisterRequest=0;
const GRID_NUMERIC=new Set(['amount','number','decimal','percent']);
const GRID_TEXT=new Set(['text','textarea']);
const GRID_COMPARE=new Set([...GRID_NUMERIC,'date','datetime']);
const GRID_TYPES=new Set([...GRID_COMPARE,...GRID_TEXT,'select','relation','checkbox']);
const GRID_OPS={eq:'Égal à',ne:'Différent de',contains:'Contient',gt:'Supérieur à',gte:'Supérieur ou égal',lt:'Inférieur à',lte:'Inférieur ou égal',empty:'Vide',not_empty:'Non vide'};
function gridOps(type){return GRID_COMPARE.has(type)?['eq','ne','gt','gte','lt','lte','empty','not_empty']:GRID_TEXT.has(type)?['contains','eq','ne','empty','not_empty']:GRID_TYPES.has(type)?['eq','ne','empty','not_empty']:[]}
function gridFieldOptions(code,selected=''){return '<option value="">Aucun</option>'+ (formOf(code)?.fields||[]).filter(x=>GRID_TYPES.has(x.type)).map(x=>`<option value="${attr(x.key)}" ${selected===x.key?'selected':''}>${esc(x.label)} · ${esc(x.key)}</option>`).join('')}
function gridValueLabel(row,field){let v=Object.hasOwn(row.exact_values||{},field.key)?row.exact_values[field.key]:row.record.values[field.key];if(v==null||v==='')return '—';if(typeof v==='boolean')return v?'Oui':'Non';return typeof v==='object'?JSON.stringify(v):String(v)}
function gridUpdateOperators(oldOp='',oldValue=''){
  const field=formOf($('#recordFilter').value)?.fields.find(x=>x.key===$('#recordField').value),ops=gridOps(field?.type),op=$('#recordOperator'),val=$('#recordValue');
  op.innerHTML=ops.map(k=>`<option value="${k}" ${k===oldOp?'selected':''}>${GRID_OPS[k]}</option>`).join('');op.disabled=!ops.length;
  val.value=oldValue;val.disabled=!ops.length||['empty','not_empty'].includes(op.value);
  val.placeholder=field?.type==='checkbox'?'true / false':field?.type==='date'?'AAAA-MM-JJ':field?.type==='datetime'?'ISO 8601 avec fuseau':GRID_NUMERIC.has(field?.type)?'1234,50':field?.type==='relation'?'Identifiant exact':'Valeur';
  if(val.disabled)val.value='';
}
function gridExtraRow(code,filter={}){
  return `<div class="rc22-extra-filter"><select aria-label="Colonne supplémentaire" class="gridExtraField">${gridFieldOptions(code,filter.field||'')}</select><select aria-label="Opérateur supplémentaire" class="gridExtraOperator"></select><input aria-label="Valeur supplémentaire" class="gridExtraValue" maxlength="500"><button type="button" class="small gridExtraRemove">Retirer</button></div>`;
}
function gridExtraSetup(el,code,filter,pending){
  const field=el.querySelector('.gridExtraField'),op=el.querySelector('.gridExtraOperator'),value=el.querySelector('.gridExtraValue');
  function update(oldOp='',oldValue=''){
    const type=formOf(code)?.fields.find(x=>x.key===field.value)?.type,ops=gridOps(type);
    op.innerHTML=ops.map(k=>`<option value="${k}" ${k===oldOp?'selected':''}>${GRID_OPS[k]}</option>`).join('');
    op.disabled=!ops.length;value.disabled=!ops.length||['empty','not_empty'].includes(op.value);value.value=value.disabled?'':oldValue;
  }
  update(filter.operator||'',filter.value||'');field.onchange=()=>{update();pending()};op.onchange=()=>{update(op.value,value.value);pending()};value.oninput=pending;
  el.querySelector('.gridExtraRemove').onclick=()=>{el.remove();$('#recordAddFilter').disabled=!$('#recordFilter').value||$('#recordExtraFilters').children.length>=7;pending()};
}
function gridFilterList(applied){
  return [...(applied.field?[{field:applied.field,operator:applied.operator,value:['empty','not_empty'].includes(applied.operator)?null:applied.value}]:[]),...(applied.extras||[]).filter(f=>f.field).map(f=>({field:f.field,operator:f.operator,value:['empty','not_empty'].includes(f.operator)?null:f.value}))];
}
function gridReadExtras(){return [...$('#recordExtraFilters').children].map(el=>({field:el.querySelector('.gridExtraField').value,operator:el.querySelector('.gridExtraOperator').value,value:el.querySelector('.gridExtraValue').value})).filter(f=>f.field)}
function gridViewKey(code){const base=uxProfileKey();return base?base+':grid-layouts:'+code:null}
function gridViews(code){try{const key=gridViewKey(code),a=key?JSON.parse(localStorage.getItem(key)||'[]'):[];return Array.isArray(a)?a.filter(x=>x&&typeof x.name==='string'&&x.name.length<=60&&Array.isArray(x.columns)).slice(0,12):[]}catch{return []}}
function gridSaveView(code,applied){
  const key=gridViewKey(code);if(!key){toast('Profil local indisponible.');return}
  const name=$('#recordViewName').value.trim();if(!name||name.length>60){toast('Nom de vue : 1 à 60 caractères.');return}
  const form=formOf(code);if(!form)return;const all=gridViews(code),existing=all.findIndex(x=>x.name===name);
  if(existing<0&&all.length>=12){toast('12 vues personnelles maximum par formulaire.');return}
  const view={name,columns:visibleFields(form).map(x=>x.key),limit:applied.limit,sort:applied.sort,descending:applied.descending};
  if(existing>=0){if(!confirm('Remplacer la vue personnelle locale existante ?'))return false;all[existing]=view}else all.push(view);
  try{localStorage.setItem(key,JSON.stringify(all));toast('Vue enregistrée dans ce navigateur, sans valeurs de filtres.');return true}catch{toast('Stockage local indisponible.');return false}
}
function gridLoadView(code,name){
  const v=gridViews(code).find(x=>x.name===name),f=formOf(code);if(!v||!f)return null;
  const keys=new Set(f.fields.map(x=>x.key)),columns=[...new Set(v.columns.filter(x=>keys.has(x)))];if(columns.length){S.views[code]={columns};uxSaveProfile()}
  return {limit:[15,30,60,100].includes(v.limit)?v.limit:30,sort:keys.has(v.sort)&&GRID_TYPES.has(f.fields.find(x=>x.key===v.sort)?.type)?v.sort:'',descending:!!v.descending};
}
async function sharedRecordRegister(offset=0,filter='',yearOnly=false,statusFilter='',archived=false,expectedRevision=null,criteria={}){
  const request=++recordRegisterRequest, priorDialog=$('#dialog').firstElementChild, wasOpen=$('#overlay').classList.contains('show');
  const limit=[15,30,60,100].includes(criteria.limit)?criteria.limit:30;
  const selectedYear=Object.hasOwn(criteria,'year')?criteria.year:(yearOnly?S.prefs.year:'');
  const applied={field:criteria.field||'',operator:criteria.operator||'',value:criteria.value||'',sort:criteria.sort||'',descending:!!criteria.descending,limit,year:selectedYear,extras:Array.isArray(criteria.extras)?criteria.extras.slice(0,7):[],mode:criteria.mode==='any'?'any':'all'};
  if(wasOpen&&$('#recordResults')){$('#recordResults').replaceChildren();$('#recordSummary').textContent='Chargement du registre…';$('#recordPrev').disabled=true;$('#recordNext').disabled=true;$('#recordSearch').disabled=true;if($('#recordPivot'))$('#recordPivot').disabled=true;if($('#recordSaveView'))$('#recordSaveView').disabled=true;}
  try{
    const params={offset,limit,include_deleted:archived};
    if(expectedRevision!==null)params.expected_workspace_revision=expectedRevision;
    if(filter){params.form_code=filter;params.details=true}
    if(yearOnly&&selectedYear)params.year_id=selectedYear;
    if(statusFilter)params.status=statusFilter;
    const filterList=gridFilterList(applied);if(filterList.length){params.filters=filterList;params.filter_mode=applied.mode}
    if(applied.sort){params.sort_field=applied.sort;params.descending=applied.descending}
    const d=await sharedApi('/records/query','POST',params);if(request!==recordRegisterRequest||priorDialog!==$('#dialog').firstElementChild||(wasOpen&&!$('#overlay').classList.contains('show')))return;recordRegisterOffset=offset;
    const f=filter?formOf(filter):null,fields=f?visibleFields(f).slice(0,20):[];
    const content=`<div class="notice">Enregistrements sauvegardés sur le serveur, en lecture seule. Les brouillons non enregistrés et les fichiers d'import séparés n'y figurent pas. Les filtres portent sur les valeurs stockées, pas les libellés des relations. Les 20 premières colonnes de la vue sont affichées.</div><div class="formgrid rc22-grid-controls"><div><label for="recordFilter">Formulaire</label><select id="recordFilter"><option value="">Tous les formulaires</option>${allForms().map(f=>`<option value="${esc(f.code)}" ${filter===f.code?'selected':''}>${esc(f.label)}</option>`).join('')}</select></div><div><label for="recordStatus">Statut</label><select id="recordStatus"><option value="">Tous</option>${S.workflow.map(x=>`<option value="${esc(x)}" ${statusFilter===x?'selected':''}>${esc(x)}</option>`).join('')}</select></div><div><label for="recordField">Colonne à filtrer</label><select id="recordField">${gridFieldOptions(filter,applied.field)}</select></div><div><label for="recordOperator">Comparaison</label><select id="recordOperator"></select></div><div><label for="recordValue">Valeur du filtre</label><input id="recordValue" maxlength="500"></div><div><label for="recordSort">Trier par</label><select id="recordSort">${gridFieldOptions(filter,applied.sort)}</select><label class="checkline"><input id="recordDescending" type="checkbox" ${applied.descending?'checked':''}> Décroissant</label></div><div><label for="recordLimit">Lignes par page</label><select id="recordLimit">${[15,30,60,100].map(n=>`<option value="${n}" ${n===limit?'selected':''}>${n}</option>`).join('')}</select></div><div><label class="checkline"><input id="recordYear" type="checkbox" ${yearOnly?'checked':''} ${S.prefs.year?'':'disabled'}> Exercice sélectionné</label><label class="checkline"><input id="recordArchived" type="checkbox" ${archived?'checked':''}> Inclure corbeille</label></div><div><button id="recordSearch" class="primary small">Filtrer</button></div></div><div class="rc22-extra-panel"><div class="toolbar"><button id="recordAddFilter" class="small" ${filter?'':'disabled'}>＋ Filtre supplémentaire</button><label for="recordFilterMode">Combinaison</label><select id="recordFilterMode"><option value="all" ${applied.mode==='all'?'selected':''}>ET (tous)</option><option value="any" ${applied.mode==='any'?'selected':''}>OU (au moins un)</option></select><button id="recordPivot" class="small" ${filter&&!archived?'':'disabled'}>Tableau croisé</button></div><div id="recordExtraFilters"></div>${filter?`<div class="toolbar"><label for="recordViewName">Vue personnelle locale</label><input id="recordViewName" maxlength="60" placeholder="Nom de la vue"><button id="recordSaveView" class="small">Enregistrer</button><select id="recordSavedView" aria-label="Vues enregistrées"><option value="">Choisir une vue</option>${gridViews(filter).map(v=>`<option value="${attr(v.name)}">${esc(v.name)}</option>`).join('')}</select><button id="recordLoadView" class="small">Appliquer</button><button id="recordDeleteView" class="small">Retirer</button></div>`:''}</div><div id="recordResults" class="tablewrap"><table><thead><tr><th>Formulaire</th><th>Enregistrement</th>${fields.map(x=>`<th title="${attr(x.key)}">${esc(x.label)}</th>`).join('')}<th>Statut</th><th>Révision</th><th>Relations</th><th>Historique</th></tr></thead><tbody>${d.records.map(x=>`<tr><td>${esc(formOf(x.form_code)?.label||x.form_code)}</td><td>${esc(rowLabel(x.record))}</td>${fields.map(field=>`<td>${esc(gridValueLabel(x,field))}</td>`).join('')}<td>${esc(x.record.deleted?'Archivé':x.record.status)}</td><td>${esc(x.revision)}</td><td><button class="small record-related" data-rid="${attr(x.record.id)}" ${x.record.deleted?'disabled':''}>Liens</button></td><td><button class="small record-history" data-rid="${esc(x.record.id)}">Voir</button></td></tr>`).join('')}</tbody></table></div><p id="recordSummary" class="sub" role="status">${d.total} enregistrement(s) · dossier version ${d.workspace_revision} · ${d.total&&d.records.length?offset+1:0}–${offset+d.records.length}</p>`;
    showDialog('Registre SQL','Index transactionnel · pagination serveur · filtres typés',content,`<button id="recordPrev" ${offset<=0?'disabled':''}>Précédent</button><button id="recordNext" ${offset+limit>=d.total?'disabled':''}>Suivant</button>${btn('close','','Fermer')}`);
    $('#overlay').classList.add('studio-wide');
    gridUpdateOperators(applied.operator,applied.value);
    const pending=()=>{recordRegisterRequest++;if(!$('#recordSummary'))return;$('#recordSearch').disabled=false;$('#recordResults').replaceChildren();$('#recordSummary').textContent='Critères modifiés : cliquez sur Filtrer.';$('#recordPrev').disabled=true;$('#recordNext').disabled=true;$('#recordPivot').disabled=true;if($('#recordSaveView'))$('#recordSaveView').disabled=true;};
    $('#recordFilter').onchange=()=>{$('#recordField').innerHTML=gridFieldOptions($('#recordFilter').value);$('#recordSort').innerHTML=gridFieldOptions($('#recordFilter').value);$('#recordDescending').checked=false;$('#recordExtraFilters').replaceChildren();$('#recordAddFilter').disabled=!$('#recordFilter').value;gridUpdateOperators();pending()};
    $('#recordField').onchange=()=>{gridUpdateOperators();pending()};
    $('#recordOperator').onchange=()=>{gridUpdateOperators($('#recordOperator').value,$('#recordValue').value);pending()};
    for(const id of ['recordStatus','recordYear','recordArchived','recordSort','recordDescending','recordLimit','recordFilterMode'])$('#'+id).onchange=pending;
    $('#recordValue').oninput=pending;
    const addExtra=(item={})=>{const root=$('#recordExtraFilters');if(root.children.length>=7)return;root.insertAdjacentHTML('beforeend',gridExtraRow($('#recordFilter').value,item));gridExtraSetup(root.lastElementChild,$('#recordFilter').value,item,pending);$('#recordAddFilter').disabled=root.children.length>=7||!$('#recordFilter').value};
    for(const item of applied.extras)addExtra(item);
    $('#recordAddFilter').onclick=()=>{addExtra();pending()};
    const refresh=(o,revision)=>sharedRecordRegister(o,filter,yearOnly,statusFilter,archived,revision,applied);
    $('#recordSearch').onclick=()=>sharedRecordRegister(0,$('#recordFilter').value,$('#recordYear').checked,$('#recordStatus').value,$('#recordArchived').checked,null,{field:$('#recordField').value,operator:$('#recordOperator').value,value:$('#recordValue').value,sort:$('#recordSort').value,descending:$('#recordDescending').checked,limit:Number($('#recordLimit').value),extras:gridReadExtras(),mode:$('#recordFilterMode').value});
    $('#recordPrev').onclick=()=>refresh(Math.max(0,offset-limit),d.workspace_revision);$('#recordNext').onclick=()=>refresh(offset+limit,d.workspace_revision);
    $('#recordPivot').onclick=()=>sharedGridPivot(filter,yearOnly?selectedYear:'',statusFilter,applied,d.workspace_revision,()=>refresh(0,null));
    if($('#recordSaveView')){
      $('#recordSaveView').onclick=()=>{if(gridSaveView(filter,applied))refresh(0,null)};
      $('#recordLoadView').onclick=()=>{const v=gridLoadView(filter,$('#recordSavedView').value);if(v)sharedRecordRegister(0,filter,yearOnly,statusFilter,archived,null,{...v,descending:v.sort? v.descending:false,year:selectedYear});else toast('Choisir une vue.')};
      $('#recordDeleteView').onclick=()=>{const name=$('#recordSavedView').value,key=gridViewKey(filter);if(!name||!key)return;try{localStorage.setItem(key,JSON.stringify(gridViews(filter).filter(x=>x.name!==name)));refresh(0,null)}catch{toast('Stockage local indisponible.')}};
    }
    document.querySelectorAll('.record-related').forEach(b=>b.onclick=()=>sharedGridRelated(b.dataset.rid,d.workspace_revision,()=>refresh(0,null)));
    document.querySelectorAll('.record-history').forEach(b=>b.onclick=()=>sharedRowHistory(b.dataset.rid,()=>refresh(0,null)));
  }catch(e){if(request!==recordRegisterRequest||priorDialog!==$('#dialog').firstElementChild||(wasOpen&&!$('#overlay').classList.contains('show')))return;const message=e.status===409?'Registre modifié : utilisez Filtrer pour revenir à la première page.':e.message;if($('#recordResults')){$('#recordResults').replaceChildren();$('#recordSummary').textContent=message;$('#recordSearch').disabled=false;}toast(message)}
}
function gridAxisLabel(a){return a[0]==='missing'?'(Vide)':a[0]==='invalid'?'(Invalide)':a[0]==='total'?'Résultat':typeof a[1]==='boolean'?(a[1]?'Oui':'Non'):String(a[1])}
function sharedGridPivot(code,yearId,status,applied,revision,back){
  const f=formOf(code),dims=f.fields.filter(x=>['text','textarea','select','relation','date','datetime','checkbox'].includes(x.type)),nums=f.fields.filter(x=>['number','decimal','amount'].includes(x.type));
  const options=xs=>xs.map(x=>`<option value="${attr(x.key)}">${esc(x.label)}</option>`).join('');
  showDialog('Tableau croisé documentaire',f.label,`<div class="notice">Agrégations sur toutes les lignes sauvegardées correspondant aux filtres appliqués, hors corbeille. Ne remplace pas les états financiers. Les mesures monétaires et quantités doivent être comparables. Aucun total automatique de ratios. ${yearId?'Exercice sélectionné.':'Aucun exercice filtré : choisir un exercice au registre pour les formulaires périodiques.'}</div><div class="formgrid"><div><label for="gridPivotRow">Lignes</label><select id="gridPivotRow">${options(dims)}</select></div><div><label for="gridPivotCol">Colonnes (facultatif)</label><select id="gridPivotCol"><option value="">Aucune</option>${options(dims)}</select></div><div><label for="gridPivotMetric">Calcul</label><select id="gridPivotMetric"><option value="count">Nombre de lignes</option><option value="sum">Somme exacte</option><option value="min">Minimum</option><option value="max">Maximum</option></select></div><div><label for="gridPivotMeasure">Mesure</label><select id="gridPivotMeasure" disabled><option value="">Choisir</option>${options(nums)}</select></div><div><label class="checkline"><input id="gridPivotConfirm" type="checkbox" disabled> Grain et unités comparables, vérifiés par moi</label></div></div><button id="gridPivotRun" class="primary">Calculer</button><p id="gridPivotStatus" class="sub" role="status"></p><div id="gridPivotResult" class="tablewrap"></div>`,`<button id="gridPivotBack">Retour au registre</button>${btn('close','','Fermer')}`);
  $('#overlay').classList.add('studio-wide');$('#gridPivotBack').onclick=back;
  let seq=0;const clear=()=>{seq++;$('#gridPivotRun').disabled=false;$('#gridPivotResult').replaceChildren();$('#gridPivotStatus').textContent='Critères modifiés : recalculer.'};
  $('#gridPivotMetric').onchange=()=>{const count=$('#gridPivotMetric').value==='count';$('#gridPivotMeasure').disabled=count;$('#gridPivotConfirm').disabled=count;$('#gridPivotConfirm').checked=false;clear()};
  for(const id of ['gridPivotRow','gridPivotCol','gridPivotMeasure','gridPivotConfirm'])$('#'+id).onchange=clear;
  $('#gridPivotRun').onclick=async()=>{
    const container=$('#gridPivotResult'),run=++seq;container.replaceChildren();$('#gridPivotRun').disabled=true;$('#gridPivotStatus').textContent='Calcul en cours…';
    const metric=$('#gridPivotMetric').value,body={form_code:code,expected_workspace_revision:revision,row_field:$('#gridPivotRow').value,column_field:$('#gridPivotCol').value||null,metric,measure:metric==='count'?null:$('#gridPivotMeasure').value||null,confirm_comparable:$('#gridPivotConfirm').checked,filters:gridFilterList(applied),filter_mode:applied.mode};if(yearId)body.year_id=yearId;if(status)body.status=status;
    try{const d=await sharedApi('/records/pivot','POST',body);if(run!==seq||$('#gridPivotResult')!==container)return;
      const rowMap=new Map(),colMap=new Map(),cells=new Map();for(const c of d.cells){const r=JSON.stringify(c.row),k=JSON.stringify(c.column);rowMap.set(r,c.row);colMap.set(k,c.column);cells.set(JSON.stringify([r,k]),c)}
      container.innerHTML=tableHTML([f.fields.find(x=>x.key===body.row_field)?.label||body.row_field,...[...colMap.values()].map(gridAxisLabel)],[...rowMap].map(([r,label])=>[gridAxisLabel(label),...[...colMap.keys()].map(k=>{const c=cells.get(JSON.stringify([r,k]));return !c||c.value===null?'—':c.value})]));
      $('#gridPivotStatus').textContent=`${d.matched} ligne(s) · ${d.missing} mesure(s) vide(s) · ${d.invalid} invalide(s) · version ${d.workspace_revision}${d.currency_values.length?' · '+d.currency_values.join(' / '):''}. ${d.note}`;
    }catch(e){if(run===seq&&$('#gridPivotResult')===container)$('#gridPivotStatus').textContent=e.message}finally{if(run===seq&&$('#gridPivotResult')===container)$('#gridPivotRun').disabled=false}
  };
}
async function sharedGridRelated(rid,revision,back){
  const token=++recordRegisterRequest,dialog=$('#dialog').firstElementChild;
  try{const d=await sharedApi('/records/related','POST',{record_id:rid,expected_workspace_revision:revision});if(token!==recordRegisterRequest||$('#dialog').firstElementChild!==dialog||!$('#overlay').classList.contains('show'))return;
    const label=x=>formOf(x.form_code)?.label||x.form_code;
    const button=x=>`<button class="small grid-related-open" data-rid="${attr(x.record.id)}">${esc(rowLabel(x.record))} · ${esc(x.record.id)}</button>`;
    const entry=x=>`<div class="toolbar">${button(x)}<span class="muted">${esc(label(x))} · ${esc(x.record.year||'Permanent')} · ${esc(x.record.status)}</span></div>`;
    const parents=d.parents.map(p=>`<div class="card"><strong>${esc(p.field)} → ${esc(formOf(p.form_code)?.label||p.form_code)}</strong>${p.target?entry(p.target):`<p class="sub">Référence non résolue / archivée : ${esc(p.reference||'—')}</p>`}</div>`).join('');
    const children=d.children.filter(x=>x.total).map(x=>`<div class="card"><strong>${esc(formOf(x.form_code)?.label||x.form_code)} · ${esc(x.field)} · ${x.total}</strong>${x.records.map(entry).join('')}${x.total>x.records.length?'<p class="sub">25 premières lignes uniquement.</p>':''}</div>`).join('');
    showDialog('Relations du registre',label(d.source)+' · '+rowLabel(d.source.record),`<div class="notice">${esc(d.note)} La liste ne représente pas toutes les clés étrangères SQL.</div><h3>Parents</h3>${parents||'<p>Aucun parent déclaré résolu ou référencé.</p>'}<h3>Détails liés</h3>${children||'<p>Aucune ligne enfant active dans les liens pris en charge.</p>'}`,`<button id="gridRelatedBack">Retour au registre</button>${btn('close','','Fermer')}`);
    $('#overlay').classList.add('studio-wide');$('#gridRelatedBack').onclick=back;document.querySelectorAll('.grid-related-open').forEach(b=>b.onclick=()=>sharedGridRelated(b.dataset.rid,revision,back));
  }catch(e){if(token===recordRegisterRequest&&$('#dialog').firstElementChild===dialog)toast(e.message)}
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
