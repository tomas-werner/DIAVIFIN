/* Shared workspace bridge. The existing standalone local prototype is preserved. */
const sharedPath=location.pathname.match(/^\/workspace\/([a-f0-9-]{36})\/?$/i);
let shared=null, sharedSaved='', sharedSaving=false, sharedError='', sharedLoading=false;
const isShared=()=>!!sharedPath;
const snapshot=()=>{const s=structuredClone(S);s.prefs={};s.views={};return s};
function snapshotText(){return JSON.stringify(snapshot())}
function sharedDirty(){return !!shared&&snapshotText()!==sharedSaved}
async function sharedApi(suffix='',method='GET',body){let r=await fetch('/api/collab/workspaces/'+encodeURIComponent(sharedPath[1])+suffix,{method,cache:'no-store',headers:{'Content-Type':'application/json','X-DIAVIFIN-Request':'workspace'},...(body?{body:JSON.stringify(body)}:{})});let d=await r.json();if(!r.ok){let e=new Error(typeof d.detail==='string'?d.detail:d.detail?.message||'Requête invalide.');e.status=r.status;e.detail=d.detail;throw e}return d}
function sharedBar(){if(!isShared()){let top=$('#top');if(location.protocol==='http:'&&['localhost','127.0.0.1'].includes(location.hostname)&&!top.querySelector('#portalLink')){let a=document.createElement('a');a.id='portalLink';a.href='/collaboration';a.textContent='Collaboration';a.className='collab-link';top.append(a)}return}if(!shared)return;let bar=$('#sharedbar');if(!bar){bar=document.createElement('div');bar.id='sharedbar';bar.className='sharedbar';$('#top').before(bar)}const dirty=sharedDirty();bar.innerHTML=`<div class="sharedmeta"><strong>${esc(shared.label)}</strong><span>Version ${shared.revision} · ${esc(({viewer:'Lecture seule',editor:'Saisie',reviewer:'Contrôle'})[shared.role])}</span><span class="${sharedError?'shared-error':dirty?'shared-pending':'shared-ok'}" role="status">${esc(sharedError||(sharedSaving?'Enregistrement en cours…':dirty?'Modifications non enregistrées':'Synchronisé'))}</span></div><div class="sharedactions"><button id="sharedSave" class="primary small" ${shared.role==='viewer'||!dirty||sharedSaving?'disabled':''}>Enregistrer au serveur</button><button id="sharedReload" class="small" ${sharedSaving?'disabled':''}>Recharger</button><button id="sharedHistory" class="small">Versions</button><button id="sharedRecords" class="small">Registre SQL</button><a class="collab-link" target="_blank" rel="noopener" href="/workspace/${encodeURIComponent(sharedPath[1])}/remote-grid">Saisie distante</a><button id="sharedRights" class="small">Mes droits</button><button id="sharedExport" class="small">Copie JSON</button><a class="collab-link" href="/workspace/${encodeURIComponent(sharedPath[1])}/import-center">Centre des imports</a><a class="collab-link" href="/workspace/${encodeURIComponent(sharedPath[1])}/vault">Coffre documentaire</a><a class="collab-link" href="/collaboration">Mes dossiers</a></div>`;$('#sharedSave').onclick=saveShared;$('#sharedReload').onclick=()=>loadShared(true);$('#sharedHistory').onclick=sharedHistory;$('#sharedRecords').onclick=()=>sharedRecordRegister();$('#sharedRights').onclick=showWriteRights;$('#sharedExport').onclick=()=>download('DIAVIFIN_dossier_'+sharedPath[1]+'.json',JSON.stringify(snapshot(),null,2),'application/json');let local=$('#top .pill.neutral');if(local)local.textContent='PARTAGÉ';let footer=$('.sidefoot');if(footer)footer.innerHTML='DIAVIFIN · V4.0 RC2<br>Pilote partagé · hors production';let note=$('#main .footer-note');if(note)note.textContent='Dossier partagé : enregistrez explicitement au serveur. Les calculs restent indicatifs. Sauvegarde par ligne quand possible ; contexte et imports par instantané. Les tables financières spécialisées restent à connecter.';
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
// Pure presentation metadata, never used for authorization or data selection.
function gridLayout(code,raw){
  const keys=new Set((formOf(code)?.fields||[]).map(x=>x.key)),widths=Object.create(null);
  const obj=raw&&typeof raw==='object'?raw:{};
  for(const [key,value] of Object.entries(obj.widths||{}))if(keys.has(key)&&Number.isInteger(value)&&value>=90&&value<=420)widths[key]=value;
  return {widths,pin:Number.isInteger(obj.pin)&&obj.pin>=0&&obj.pin<=3?obj.pin:0,quality:obj.quality===true};
}
function gridLayoutKey(code){const key=gridViewKey(code);return key?key+':active-layout':null}
function gridReadLayout(code){try{const key=gridLayoutKey(code);return gridLayout(code,key?JSON.parse(localStorage.getItem(key)||'{}'):{})}catch{return gridLayout(code,{})}}
function gridStoreLayout(code,layout){try{const key=gridLayoutKey(code);if(key)localStorage.setItem(key,JSON.stringify(gridLayout(code,layout)))}catch{/* session still works */}}
function gridApplyLayout(root,fields,layout){
  const table=root.querySelector('table');if(!table)return;
  const widths=[140,180,...fields.map(x=>layout.widths[x.key]||160),110,85,100,110];
  table.style.tableLayout='fixed';table.style.width=widths.reduce((a,b)=>a+b,0)+'px';table.style.minWidth=table.style.width;
  const cols=document.createElement('colgroup');for(const w of widths){const col=document.createElement('col');col.style.width=w+'px';cols.append(col)}table.querySelector('colgroup')?.remove();table.prepend(cols);
  root.classList.toggle('grid-quality-on',layout.quality);
  for(const tr of table.rows){let left=0;for(const [i,cell] of [...tr.cells].entries()){
    cell.classList.toggle('grid-pinned',i<Math.min(layout.pin,2+fields.length));
    cell.style.left=cell.classList.contains('grid-pinned')?left+'px':'';left+=widths[i];
  }}
}
function gridLayoutControls(code,fields,layout){
  return `<div class="toolbar grid-layout-tools"><label for="gridWidthField">Colonne</label><select id="gridWidthField">${fields.map(x=>`<option value="${attr(x.key)}">${esc(x.label)}</option>`).join('')}</select><label for="gridWidthPx">Largeur (px)</label><input id="gridWidthPx" type="number" min="90" max="420" step="1" value="160"><label for="gridPinCount">Figer depuis la gauche</label><select id="gridPinCount">${[0,1,2,3].map(n=>`<option value="${n}" ${n===layout.pin?'selected':''}>${n}</option>`).join('')}</select><label class="checkline"><input id="gridQuality" type="checkbox" ${layout.quality?'checked':''}> Signaler les champs vides et invalides</label><button id="gridLayoutReset" class="small">Disposition standard</button></div><p class="sub">Disposition locale. Sur petit écran, les colonnes ne sont pas figées. Les alertes indiquent la présence et le type, pas une validation métier.</p>`;
}
function gridBindLayout(code,fields,layout){
  const root=$('#recordResults'),field=$('#gridWidthField'),width=$('#gridWidthPx'),pin=$('#gridPinCount'),quality=$('#gridQuality');
  if(!field)return;
  const apply=()=>{gridApplyLayout(root,fields,layout);gridStoreLayout(code,layout)};
  const sync=()=>{width.value=layout.widths[field.value]||160;width.disabled=!field.value};
  field.onchange=sync;width.onchange=()=>{const n=Number(width.value);if(field.value&&Number.isInteger(n)&&n>=90&&n<=420){layout.widths[field.value]=n;apply()}sync()};
  pin.onchange=()=>{layout.pin=Number(pin.value);apply()};quality.onchange=()=>{layout.quality=quality.checked;apply()};
  $('#gridLayoutReset').onclick=()=>{Object.assign(layout,gridLayout(code,{}));pin.value='0';quality.checked=false;sync();apply()};sync();apply();
}
function gridQualityCell(row,field){
  const flag=row.field_quality?.[field.key],labels={required_missing:'Obligatoire absent',missing:'Vide',invalid:'Type invalide'};
  return `<td${Object.hasOwn(labels,flag)?` data-grid-quality="${flag}"`:''}>${esc(gridValueLabel(row,field))}${Object.hasOwn(labels,flag)?`<span class="grid-quality-tag">${labels[flag]}</span>`:''}</td>`;
}
function gridSaveView(code,applied){
  const key=gridViewKey(code);if(!key){toast('Profil local indisponible.');return}
  const name=$('#recordViewName').value.trim();if(!name||name.length>60){toast('Nom de vue : 1 à 60 caractères.');return}
  const form=formOf(code);if(!form)return;const all=gridViews(code),existing=all.findIndex(x=>x.name===name);
  if(existing<0&&all.length>=12){toast('12 vues personnelles maximum par formulaire.');return}
  const view={name,columns:visibleFields(form).map(x=>x.key),limit:applied.limit,sort:applied.sort,descending:applied.descending,layout:gridLayout(code,applied.layout)};
  if(existing>=0){if(!confirm('Remplacer la vue personnelle locale existante ?'))return false;all[existing]=view}else all.push(view);
  try{localStorage.setItem(key,JSON.stringify(all));toast('Vue enregistrée dans ce navigateur, sans valeurs de filtres.');return true}catch{toast('Stockage local indisponible.');return false}
}
function gridLoadView(code,name){
  const v=gridViews(code).find(x=>x.name===name),f=formOf(code);if(!v||!f)return null;
  const keys=new Set(f.fields.map(x=>x.key)),columns=[...new Set(v.columns.filter(x=>keys.has(x)))];if(columns.length){S.views[code]={columns};uxSaveProfile()}
  return {limit:[15,30,60,100].includes(v.limit)?v.limit:30,sort:keys.has(v.sort)&&GRID_TYPES.has(f.fields.find(x=>x.key===v.sort)?.type)?v.sort:'',descending:!!v.descending,layout:gridLayout(code,v.layout)};
}
async function sharedRecordRegister(offset=0,filter='',yearOnly=false,statusFilter='',archived=false,expectedRevision=null,criteria={}){
  const request=++recordRegisterRequest, priorDialog=$('#dialog').firstElementChild, wasOpen=$('#overlay').classList.contains('show');
  const limit=[15,30,60,100].includes(criteria.limit)?criteria.limit:30;
  const selectedYear=Object.hasOwn(criteria,'year')?criteria.year:(yearOnly?S.prefs.year:'');
  const applied={field:criteria.field||'',operator:criteria.operator||'',value:criteria.value||'',sort:criteria.sort||'',descending:!!criteria.descending,limit,year:selectedYear,extras:Array.isArray(criteria.extras)?criteria.extras.slice(0,7):[],mode:criteria.mode==='any'?'any':'all',layout:filter?(criteria.layout?gridLayout(filter,criteria.layout):gridReadLayout(filter)):gridLayout('',{})};
  if(wasOpen&&$('#recordResults')){$('#recordResults').replaceChildren();$('#recordSummary').textContent='Chargement du registre…';$('#recordPrev').disabled=true;$('#recordNext').disabled=true;$('#recordSearch').disabled=true;if($('#recordPivot'))$('#recordPivot').disabled=true;if($('#recordCompare'))$('#recordCompare').disabled=true;if($('#recordSaveView'))$('#recordSaveView').disabled=true;}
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
    const content=`<div class="notice">Enregistrements sauvegardés sur le serveur, en lecture seule. Les brouillons non enregistrés et les fichiers d'import séparés n'y figurent pas. Les filtres portent sur les valeurs stockées, pas les libellés des relations. Les 20 premières colonnes de la vue sont affichées.</div><div class="formgrid rc22-grid-controls"><div><label for="recordFilter">Formulaire</label><select id="recordFilter"><option value="">Tous les formulaires</option>${allForms().map(f=>`<option value="${esc(f.code)}" ${filter===f.code?'selected':''}>${esc(f.label)}</option>`).join('')}</select></div><div><label for="recordStatus">Statut</label><select id="recordStatus"><option value="">Tous</option>${S.workflow.map(x=>`<option value="${esc(x)}" ${statusFilter===x?'selected':''}>${esc(x)}</option>`).join('')}</select></div><div><label for="recordField">Colonne à filtrer</label><select id="recordField">${gridFieldOptions(filter,applied.field)}</select></div><div><label for="recordOperator">Comparaison</label><select id="recordOperator"></select></div><div><label for="recordValue">Valeur du filtre</label><input id="recordValue" maxlength="500"></div><div><label for="recordSort">Trier par</label><select id="recordSort">${gridFieldOptions(filter,applied.sort)}</select><label class="checkline"><input id="recordDescending" type="checkbox" ${applied.descending?'checked':''}> Décroissant</label></div><div><label for="recordLimit">Lignes par page</label><select id="recordLimit">${[15,30,60,100].map(n=>`<option value="${n}" ${n===limit?'selected':''}>${n}</option>`).join('')}</select></div><div><label class="checkline"><input id="recordYear" type="checkbox" ${yearOnly?'checked':''} ${S.prefs.year?'':'disabled'}> Exercice sélectionné</label><label class="checkline"><input id="recordArchived" type="checkbox" ${archived?'checked':''}> Inclure corbeille</label></div><div><button id="recordSearch" class="primary small">Filtrer</button></div></div><div class="rc22-extra-panel"><div class="toolbar"><button id="recordAddFilter" class="small" ${filter?'':'disabled'}>＋ Filtre supplémentaire</button><label for="recordFilterMode">Combinaison</label><select id="recordFilterMode"><option value="all" ${applied.mode==='all'?'selected':''}>ET (tous)</option><option value="any" ${applied.mode==='any'?'selected':''}>OU (au moins un)</option></select><button id="recordPivot" class="small" ${filter&&!archived?'':'disabled'}>Tableau croisé</button><button id="recordCompare" class="small" ${f?.company&&!archived?'':'disabled'}>Rapprochement</button></div><div id="recordExtraFilters"></div>${filter?`<div class="toolbar"><label for="recordViewName">Vue personnelle locale</label><input id="recordViewName" maxlength="60" placeholder="Nom de la vue"><button id="recordSaveView" class="small">Enregistrer</button><select id="recordSavedView" aria-label="Vues enregistrées"><option value="">Choisir une vue</option>${gridViews(filter).map(v=>`<option value="${attr(v.name)}">${esc(v.name)}</option>`).join('')}</select><button id="recordLoadView" class="small">Appliquer</button><button id="recordDeleteView" class="small">Retirer</button><button id="recordExportView" class="small">Exporter la vue JSON</button><button id="recordImportView" class="small">Importer une vue JSON</button><input id="recordViewFile" type="file" accept=".json,application/json" hidden></div>`:''}</div>${f?gridLayoutControls(filter,fields,applied.layout):''}<div id="recordResults" class="tablewrap"><table><thead><tr><th>Formulaire</th><th>Enregistrement</th>${fields.map(x=>`<th title="${attr(x.key)}">${esc(x.label)}</th>`).join('')}<th>Statut</th><th>Révision</th><th>Relations</th><th>Historique</th></tr></thead><tbody>${d.records.map(x=>`<tr><td>${esc(formOf(x.form_code)?.label||x.form_code)}</td><td>${esc(rowLabel(x.record))}</td>${fields.map(field=>gridQualityCell(x,field)).join('')}<td>${esc(x.record.deleted?'Archivé':x.record.status)}</td><td>${esc(x.revision)}</td><td><button class="small record-related" data-rid="${attr(x.record.id)}" ${x.record.deleted?'disabled':''}>Liens</button></td><td><button class="small record-history" data-rid="${esc(x.record.id)}">Voir</button></td></tr>`).join('')}</tbody></table></div><p id="recordSummary" class="sub" role="status">${d.total} enregistrement(s) · dossier version ${d.workspace_revision} · ${d.total&&d.records.length?offset+1:0}–${offset+d.records.length}</p>`;
    showDialog('Registre SQL','Index transactionnel · pagination serveur · filtres typés',content,`<button id="recordPrev" ${offset<=0?'disabled':''}>Précédent</button><button id="recordNext" ${offset+limit>=d.total?'disabled':''}>Suivant</button>${btn('close','','Fermer')}`);
    $('#overlay').classList.add('studio-wide');
    gridUpdateOperators(applied.operator,applied.value);
    if(f)gridBindLayout(filter,fields,applied.layout);
    const pending=()=>{recordRegisterRequest++;if(!$('#recordSummary'))return;$('#recordSearch').disabled=false;$('#recordResults').replaceChildren();$('#recordSummary').textContent='Critères modifiés : cliquez sur Filtrer.';$('#recordPrev').disabled=true;$('#recordNext').disabled=true;$('#recordPivot').disabled=true;$('#recordCompare').disabled=true;if($('#recordSaveView'))$('#recordSaveView').disabled=true;};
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
    $('#recordCompare').onclick=()=>sharedGridCompare(filter,statusFilter,applied,d.workspace_revision,()=>refresh(0,null));
    if($('#recordSaveView')){
      $('#recordSaveView').onclick=()=>{if(gridSaveView(filter,applied))refresh(0,null)};
      $('#recordLoadView').onclick=()=>{const v=gridLoadView(filter,$('#recordSavedView').value);if(v)sharedRecordRegister(0,filter,yearOnly,statusFilter,archived,null,{...v,descending:v.sort? v.descending:false,year:selectedYear});else toast('Choisir une vue.')};
      $('#recordDeleteView').onclick=()=>{const name=$('#recordSavedView').value,key=gridViewKey(filter);if(!name||!key)return;try{localStorage.setItem(key,JSON.stringify(gridViews(filter).filter(x=>x.name!==name)));refresh(0,null)}catch{toast('Stockage local indisponible.')}};
      // Portable layout only: validation is performed against the server catalogue.
      const originalProfile=uxProfileKey();const sameDialog=()=>request===recordRegisterRequest&&uxProfileKey()===originalProfile&&$('#recordSavedView')===viewPicker&&$('#overlay').classList.contains('show');
      const viewPicker=$('#recordSavedView'),filePicker=$('#recordViewFile');
      const validatePortable=async bundle=>{if(bundle?.form_code!==filter)throw Error('Choisir le formulaire correspondant au fichier.');return (await sharedApi('/grid-preferences/validate','POST',{bundle,expected_workspace_revision:d.workspace_revision})).bundle};
      $('#recordExportView').onclick=async()=>{try{const v=gridViews(filter).find(x=>x.name===viewPicker.value);if(!v)throw Error('Choisir une vue enregistree.');const bundle=await validatePortable({version:1,form_code:filter,view:v});if(!sameDialog())return;download('DIAVIFIN_vue_'+filter.replace(/[^a-zA-Z0-9_.-]/g,'_')+'.json',JSON.stringify(bundle,null,2),'application/json');toast('Modele exporte : disposition uniquement.')}catch(e){if(sameDialog())toast(e.message)}};
      $('#recordImportView').onclick=()=>filePicker.click();
      filePicker.onchange=async()=>{try{const file=filePicker.files[0];filePicker.value='';if(!file)return;if(file.size>32768)throw Error('Fichier de vue trop volumineux (32 Kio).');const bundle=await validatePortable(JSON.parse(await file.text()));if(!sameDialog())return;const key=gridViewKey(filter);if(!key)throw Error('Profil local indisponible.');const all=gridViews(filter),index=all.findIndex(v=>v.name===bundle.view.name);if(index>=0){if(!confirm('Remplacer cette vue personnelle locale ?'))return;all[index]=bundle.view}else{if(all.length>=12)throw Error('12 vues maximum par formulaire.');all.push(bundle.view)}localStorage.setItem(key,JSON.stringify(all));toast('Modele importe dans votre profil local.');refresh(0,null)}catch(e){if(sameDialog())toast(e.message)}};

    }
    document.querySelectorAll('.record-related').forEach(b=>b.onclick=()=>sharedGridRelated(b.dataset.rid,d.workspace_revision,()=>refresh(0,null)));
    document.querySelectorAll('.record-history').forEach(b=>b.onclick=()=>sharedRowHistory(b.dataset.rid,()=>refresh(0,null)));
  }catch(e){if(request!==recordRegisterRequest||priorDialog!==$('#dialog').firstElementChild||(wasOpen&&!$('#overlay').classList.contains('show')))return;const message=e.status===409?'Registre modifié : utilisez Filtrer pour revenir à la première page.':e.message;if($('#recordResults')){$('#recordResults').replaceChildren();$('#recordSummary').textContent=message;$('#recordSearch').disabled=false;}toast(message)}
}
function gridAxisLabel(a){return a[0]==='missing'?'(Vide)':a[0]==='invalid'?'(Invalide)':a[0]==='total'?'Résultat':typeof a[1]==='boolean'?(a[1]?'Oui':'Non'):String(a[1])}
function gridCsvCell(value,numeric=false){
  let text=value==null?'':String(value);
  if(!numeric&&/^[\s\u0000-\u001f\ufeff]*[=+@-]|^[\t\r\n]/u.test(text))text="'"+text;
  if(numeric&&text&&!/^-?\d+(?:\.\d+)?$/.test(text))throw Error('Nombre exporté non canonique.');
  return '"'+text.replace(/"/g,'""')+'"';
}
function gridPivotExport(body,d,format){
  const context={form_code:body.form_code,year_id:body.year_id||null,status:body.status||null,row_field:body.row_field,column_field:body.column_field,metric:body.metric,measure:body.measure,filter_count:body.filters.length,filter_mode:body.filter_mode};
  if(format==='json')return JSON.stringify({format:'diavifin.pivot.documentary.v1',context,result:d},null,2);
  const head=['form_code','year_id','status','revision','row_field','row_kind','row_value','column_field','column_kind','column_value','metric','measure','value_exact','count','valid','missing','invalid','currencies','filter_count','filter_mode'];
  const lines=d.cells.map(c=>[body.form_code,body.year_id,body.status,d.workspace_revision,body.row_field,c.row[0],c.row[1],body.column_field,c.column[0],c.column[1],body.metric,body.measure,c.value,c.count,c.valid,c.missing,c.invalid,d.currency_values.join('/'),body.filters.length,body.filter_mode].map((v,i)=>gridCsvCell(v,[3,12,13,14,15,16,18].includes(i))).join(';'));
  return '\ufeff'+[head.join(';'),...lines].join('\r\n')+'\r\n';
}
function sharedGridPivot(code,yearId,status,applied,revision,back){
  const f=formOf(code),dims=f.fields.filter(x=>['text','textarea','select','relation','date','datetime','checkbox'].includes(x.type)),nums=f.fields.filter(x=>['number','decimal','amount'].includes(x.type));
  const options=xs=>xs.map(x=>`<option value="${attr(x.key)}">${esc(x.label)}</option>`).join('');
  showDialog('Tableau croisé documentaire',f.label,`<div class="notice">Agrégations sur toutes les lignes sauvegardées correspondant aux filtres appliqués, hors corbeille. Ne remplace pas les états financiers. Les mesures monétaires et quantités doivent être comparables. Aucun total automatique de ratios. ${yearId?'Exercice sélectionné.':'Aucun exercice filtré : choisir un exercice au registre pour les formulaires périodiques.'}</div><div class="formgrid"><div><label for="gridPivotRow">Lignes</label><select id="gridPivotRow">${options(dims)}</select></div><div><label for="gridPivotCol">Colonnes (facultatif)</label><select id="gridPivotCol"><option value="">Aucune</option>${options(dims)}</select></div><div><label for="gridPivotMetric">Calcul</label><select id="gridPivotMetric"><option value="count">Nombre de lignes</option><option value="sum">Somme exacte</option><option value="min">Minimum</option><option value="max">Maximum</option></select></div><div><label for="gridPivotMeasure">Mesure</label><select id="gridPivotMeasure" disabled><option value="">Choisir</option>${options(nums)}</select></div><div><label class="checkline"><input id="gridPivotConfirm" type="checkbox" disabled> Grain et unités comparables, vérifiés par moi</label></div></div><div class="toolbar"><button id="gridPivotRun" class="primary">Calculer</button><button id="gridPivotCSV" disabled>Exporter CSV</button><button id="gridPivotJSON" disabled>Exporter JSON exact</button></div><p class="sub">CSV : importez les valeurs exactes comme texte dans Power Query. JSON : chaînes décimales exactes. Export documentaire, sans valeurs de filtres.</p><p id="gridPivotStatus" class="sub" role="status"></p><div id="gridPivotResult" class="tablewrap"></div>`,`<button id="gridPivotBack">Retour au registre</button>${btn('close','','Fermer')}`);
  $('#overlay').classList.add('studio-wide');$('#gridPivotBack').onclick=back;
  let seq=0,result=null;const setExport=enabled=>{for(const id of ['gridPivotCSV','gridPivotJSON'])$('#'+id).disabled=!enabled};const clear=()=>{seq++;result=null;setExport(false);$('#gridPivotRun').disabled=false;$('#gridPivotResult').replaceChildren();$('#gridPivotStatus').textContent='Critères modifiés : recalculer.'};
  $('#gridPivotMetric').onchange=()=>{const count=$('#gridPivotMetric').value==='count';$('#gridPivotMeasure').disabled=count;$('#gridPivotConfirm').disabled=count;$('#gridPivotConfirm').checked=false;clear()};
  for(const id of ['gridPivotRow','gridPivotCol','gridPivotMeasure','gridPivotConfirm'])$('#'+id).onchange=clear;
  $('#gridPivotRun').onclick=async()=>{
    const container=$('#gridPivotResult'),run=++seq;result=null;setExport(false);container.replaceChildren();$('#gridPivotRun').disabled=true;$('#gridPivotStatus').textContent='Calcul en cours…';
    const metric=$('#gridPivotMetric').value,body={form_code:code,expected_workspace_revision:revision,row_field:$('#gridPivotRow').value,column_field:$('#gridPivotCol').value||null,metric,measure:metric==='count'?null:$('#gridPivotMeasure').value||null,confirm_comparable:$('#gridPivotConfirm').checked,filters:gridFilterList(applied),filter_mode:applied.mode};if(yearId)body.year_id=yearId;if(status)body.status=status;
    try{const d=await sharedApi('/records/pivot','POST',body);if(run!==seq||$('#gridPivotResult')!==container)return;
      const rowMap=new Map(),colMap=new Map(),cells=new Map();for(const c of d.cells){const r=JSON.stringify(c.row),k=JSON.stringify(c.column);rowMap.set(r,c.row);colMap.set(k,c.column);cells.set(JSON.stringify([r,k]),c)}
      container.innerHTML=tableHTML([f.fields.find(x=>x.key===body.row_field)?.label||body.row_field,...[...colMap.values()].map(gridAxisLabel)],[...rowMap].map(([r,label])=>[gridAxisLabel(label),...[...colMap.keys()].map(k=>{const c=cells.get(JSON.stringify([r,k]));return !c||c.value===null?'—':c.value})]));
      result={body,d};setExport(true);
      $('#gridPivotStatus').textContent=`${d.matched} ligne(s) · ${d.missing} mesure(s) vide(s) · ${d.invalid} invalide(s) · version ${d.workspace_revision}${d.currency_values.length?' · '+d.currency_values.join(' / '):''}. ${d.note}`;
    }catch(e){if(run===seq&&$('#gridPivotResult')===container)$('#gridPivotStatus').textContent=e.message}finally{if(run===seq&&$('#gridPivotResult')===container)$('#gridPivotRun').disabled=false}
  };
  async function exportChecked(format){
    if(!result)return;const captured=result,run=seq,container=$('#gridPivotResult');setExport(false);
    try{
      // A fresh authorization and revision check before generating an export.
      const verified=await sharedApi('/records/pivot','POST',captured.body);
      if(run!==seq||$('#gridPivotResult')!==container||result!==captured)return;
      if(JSON.stringify(verified)!==JSON.stringify(captured.d))throw Error('Résultat modifié : recalculer le tableau.');
      download('DIAVIFIN_pivot_revision_'+verified.workspace_revision+'.'+format,gridPivotExport(captured.body,verified,format),format==='json'?'application/json':'text/csv;charset=utf-8');setExport(true);
    }catch(e){if(run===seq&&$('#gridPivotResult')===container){result=null;container.replaceChildren();$('#gridPivotStatus').textContent=e.message;setExport(false)}}
  }
  $('#gridPivotCSV').onclick=()=>exportChecked('csv');$('#gridPivotJSON').onclick=()=>exportChecked('json');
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

// RC22: compare the saved registry, without writing or assigning matches.
const GRID_COMPARE_LABELS={matched:'Concordant',difference:'Écart',only_left:'Absent de B',only_right:'Absent de A',duplicate:'Doublon / ambigu',missing_key:'Clé absente',invalid_key:'Clé invalide',missing_value:'Valeur absente',invalid_value:'Valeur invalide',currency_unverified:'Devise non vérifiée',currency_mismatch:'Devises différentes'};
function sharedGridCompare(code,status,applied,revision,back){
  const left=formOf(code);if(!left?.company)return;
  const rightForms=allForms().filter(f=>f.company&&f.code!==code);
  const options=(xs)=>'<option value="">Choisir</option>'+xs.map(x=>`<option value="${attr(x.key)}">${esc(x.label)} (${esc(x.key)})</option>`).join('');
  const keyFields=f=>(f?.fields||[]).filter(x=>['text','select','relation','textarea','date'].includes(x.type));
  const measures=f=>(f?.fields||[]).filter(x=>['amount','number','decimal'].includes(x.type));
  const currencies=f=>(f?.fields||[]).filter(x=>['currency_code','currency','foreign_currency_code'].includes(x.key)&&['text','select','relation','textarea'].includes(x.type));
  const leftFilters=gridFilterList(applied),yearId=applied.year||S.prefs.year||null;
  const fields=(side,i)=>`<select aria-label="Clé ${side} ${i+1}" id="compare${side}${i}"></select>`;
  showDialog('Rapprochement documentaire',left.label,`<div class="notice">Deux formulaires sauvegardés de la même société. Clés exactes (espaces, casse et zéros initiaux conservés), sans rapprochement automatique. A reprend ${leftFilters.length} filtre(s) appliqué(s) et le statut du registre. B utilise son propre statut, sans filtre par colonne. Les formulaires périodiques utilisent l'exercice choisi; les référentiels permanents couvrent toute la société. Les montants ne sont comparés que si les colonnes de devise correspondant aux mesures sont choisies et les codes identiques dans les deux lignes. Export JSON : page courante uniquement, sans valeurs de filtres.</div><div class="formgrid"><div><label>Tableau A</label><p>${esc(left.label)} (${esc(code)})</p></div><div><label for="compareRight">Tableau B</label><select id="compareRight"><option value="">Choisir</option>${rightForms.map(f=>`<option value="${attr(f.code)}">${esc(f.label)} (${esc(f.code)})</option>`).join('')}</select></div><div><label for="compareYear">Exercice commun (si périodique)</label><select id="compareYear"><option value="">Aucun</option>${years().map(y=>`<option value="${attr(y.id)}" ${y.id===yearId?'selected':''}>${esc(rowLabel(y))}</option>`).join('')}</select></div><div><label for="compareRightStatus">Statut B</label><select id="compareRightStatus"><option value="">Tous</option>${S.workflow.map(x=>`<option value="${attr(x)}">${esc(x)}</option>`).join('')}</select></div></div><h3>Clés communes (1 à 3)</h3><div class="formgrid">${[0,1,2].map(i=>`<div><label for="compareA${i}">Clé A ${i+1}</label>${fields('A',i)}</div><div><label for="compareB${i}">Clé B ${i+1}</label>${fields('B',i)}</div>`).join('')}</div><h3>Comparaison de valeurs (facultative)</h3><div class="formgrid"><div><label for="compareMeasureA">Mesure A</label><select id="compareMeasureA">${options(measures(left))}</select></div><div><label for="compareMeasureB">Mesure B</label><select id="compareMeasureB"></select></div><div><label for="compareCurrencyA">Devise de la mesure A</label><select id="compareCurrencyA">${options(currencies(left))}</select></div><div><label for="compareCurrencyB">Devise de la mesure B</label><select id="compareCurrencyB"></select></div><div><label for="compareTolerance">Tolérance absolue (A - B)</label><input id="compareTolerance" value="0" inputmode="decimal" maxlength="61"></div></div><label class="checkline"><input type="checkbox" id="compareConfirm"> Je confirme les clés, le grain, l'unité et le périmètre comparables.</label><div class="toolbar"><button class="primary" id="compareRun">Comparer</button><label for="compareStatus">Résultats</label><select id="compareStatus"><option value="">Tous</option>${Object.entries(GRID_COMPARE_LABELS).map(([v,t])=>`<option value="${v}">${esc(t)}</option>`).join('')}</select></div><p id="compareSummary" role="status" class="sub">Choisir les correspondances.</p><div id="compareResult"></div><div class="toolbar"><button id="comparePrev" disabled>Précédent</button><button id="compareNext" disabled>Suivant</button><button id="compareExport" disabled>Exporter la page JSON</button></div>`, '<button id="compareBack">Retour au registre</button>');
  $('#overlay').classList.add('studio-wide');$('#compareBack').onclick=back;
  const root=$('#compareResult'),dialog=$('#dialog').firstElementChild;let seq=0,active=null;
  const live=()=>$('#compareResult')===root&&$('#dialog').firstElementChild===dialog&&$('#overlay').classList.contains('show');
  const clear=()=>{seq++;active=null;root.replaceChildren();$('#compareSummary').textContent='Critères modifiés : relancer le rapprochement.';$('#comparePrev').disabled=true;$('#compareNext').disabled=true;$('#compareRun').disabled=false;$('#compareExport').disabled=true};
  const leftOpts=options(keyFields(left));for(let i=0;i<3;i++)$('#compareA'+i).innerHTML=leftOpts;
  const setRight=()=>{const f=formOf($('#compareRight').value),opt=options(keyFields(f));for(let i=0;i<3;i++)$('#compareB'+i).innerHTML=opt;$('#compareMeasureB').innerHTML=options(measures(f));$('#compareCurrencyB').innerHTML=options(currencies(f));clear()};
  setRight();$('#compareRight').onchange=setRight;
  for(const id of ['compareYear','compareRightStatus','compareA0','compareA1','compareA2','compareB0','compareB1','compareB2','compareMeasureA','compareMeasureB','compareCurrencyA','compareCurrencyB','compareConfirm','compareStatus'])$('#'+id).onchange=clear;
  $('#compareTolerance').oninput=clear;
  async function fetchPage(body){
    const run=++seq;active=null;root.replaceChildren();$('#compareRun').disabled=true;$('#comparePrev').disabled=true;$('#compareNext').disabled=true;$('#compareExport').disabled=true;$('#compareSummary').textContent='Comparaison en cours...';
    try{
      const d=await sharedApi('/records/compare','POST',body);if(!live()||run!==seq)return;
      const labels=Object.entries(d.counts).filter(([,n])=>n).map(([k,n])=>`${GRID_COMPARE_LABELS[k]} : ${n}`);
      $('#compareSummary').textContent=`A : ${d.left_rows} ligne(s) / B : ${d.right_rows} ligne(s) / ${d.group_count} groupe(s) / révision ${d.workspace_revision}. ${labels.join(' | ')}. Page : ${d.offset+1<=d.total?d.offset+1:0}-${d.offset+d.groups.length} / ${d.total}.`;
      root.innerHTML=tableHTML(['Clé(s)','Controle','Nb A','Nb B','IDs A (5 max)','IDs B (5 max)','Valeur A','Valeur B','Écart A-B'],d.groups.map(x=>[x.key.map(k=>k===null?'(absente/invalide)':k).join(' | '),GRID_COMPARE_LABELS[x.status],x.left_count,x.right_count,x.left_ids.join(', '),x.right_ids.join(', '),x.left_value??'\u2014',x.right_value??'\u2014',x.difference??'\u2014']));
      for(const [i,tr] of [...root.querySelectorAll('tbody tr')].entries()){tr.dataset.compareStatus=d.groups[i].status;}
      active={body,d};$('#compareExport').disabled=false;$('#comparePrev').disabled=d.offset===0;$('#compareNext').disabled=d.offset+d.limit>=d.total;
    }catch(e){if(live()&&run===seq)$('#compareSummary').textContent=e.message}finally{if(live()&&run===seq)$('#compareRun').disabled=false}
  }
  $('#compareRun').onclick=()=>{const pairs=[0,1,2].map(i=>({left:$('#compareA'+i).value,right:$('#compareB'+i).value})).filter(p=>p.left||p.right);if(!$('#compareRight').value||!pairs.length||pairs.some(p=>!p.left||!p.right)||!$('#compareConfirm').checked){$('#compareSummary').textContent='Choisir B, les paires complètes et confirmer la comparabilité.';return}const body={left:{form_code:code,status:status||null,filters:leftFilters,filter_mode:applied.mode},right:{form_code:$('#compareRight').value,status:$('#compareRightStatus').value||null},year_id:$('#compareYear').value||null,keys:pairs,left_measure:$('#compareMeasureA').value||null,right_measure:$('#compareMeasureB').value||null,left_currency:$('#compareCurrencyA').value||null,right_currency:$('#compareCurrencyB').value||null,tolerance:$('#compareTolerance').value,confirm_comparable:$('#compareConfirm').checked,expected_workspace_revision:revision,status:$('#compareStatus').value||null,offset:0,limit:50};fetchPage(body)};
  $('#compareExport').onclick=async()=>{if(!active)return;const captured=active,run=seq;$('#compareExport').disabled=true;try{const d=await sharedApi('/records/compare','POST',captured.body);if(!live()||run!==seq||active!==captured)return;if(JSON.stringify(d)!==JSON.stringify(captured.d))throw Error('Résultat modifié : recalculer.');const {left,right,...context}=captured.body;context.left={form_code:left.form_code,status:left.status,filter_count:left.filters?.length||0,filter_mode:left.filter_mode};context.right={form_code:right.form_code,status:right.status,filter_count:right.filters?.length||0};download('DIAVIFIN_rapprochement_revision_'+d.workspace_revision+'_page_'+d.offset+'.json',JSON.stringify({format:'diavifin.comparison.page.v1',context,result:d},null,2),'application/json');$('#compareExport').disabled=false}catch(e){if(live()&&run===seq){clear();$('#compareSummary').textContent=e.message}}};
  $('#comparePrev').onclick=()=>{if(active)fetchPage({...active.body,offset:Math.max(0,active.d.offset-active.d.limit)})};$('#compareNext').onclick=()=>{if(active)fetchPage({...active.body,offset:active.d.offset+active.d.limit})};
}
