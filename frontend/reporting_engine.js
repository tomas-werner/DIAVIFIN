/* V0.9 reporting: explicit financial versions; never aggregate facts across periods. */
const RP=(()=>{
const VERSION='0.9.1', SCHEMA='diavifin.report.v1';
const sourceFields=['statement_type','line_code','line_label','side','unit','amount','source_document_id','source_type'];
const defaults=['SALES','NET_PUB','EQUITY','FRNG','BFR','TN','ROE','CURRENT_RATIO'];
function meta(fi){return [...fi.inputs.map(x=>({...x,unit:'amount',formula:'Rubrique source '+x.code})),...fi.defs]}
function validateConfig(c,fi){
 if(!c||!Array.isArray(c.metrics)||!Array.isArray(c.custom)||c.metrics.length<1||c.metrics.length>12||c.custom.length>8||new Set(c.metrics).size!==c.metrics.length)throw Error('Sélectionner de 1 à 12 KPI distincts (8 personnalisés maximum).');
 const base=new Map(meta(fi).map(m=>[m.key,m]));const custom=new Set();
 for(const k of c.custom){if(!k||typeof k.key!=='string'||!/^USR_[A-Z0-9_]{1,32}$/.test(k.key)||custom.has(k.key)||base.has(k.key)||typeof k.label!=='string'||!k.label.trim()||k.label.length>100||!['amount','%','x','jours','number'].includes(k.unit)||typeof k.expr!=='string'||k.expr.length>250||!k.expr.trim()||!/^[-+*/().^\d\sA-Za-z_]+$/.test(k.expr))throw Error('Définition KPI personnalisée invalide.');
 const deps=[...new Set(k.expr.match(/[A-Za-z_][A-Za-z0-9_]*/g)||[])];if(!deps.length||deps.some(d=>!base.has(d)))throw Error('La formule doit utiliser uniquement des codes de la bibliothèque financière.');
 custom.add(k.key);
 }
 if(c.metrics.some(k=>!base.has(k)&&!custom.has(k)))throw Error('Code KPI inconnu.');return c;
}
function customResult(k,x,fi,evaluate){const base=new Map(meta(fi).map(m=>[m.key,m])),deps=[...new Set(k.expr.match(/[A-Za-z_][A-Za-z0-9_]*/g)||[])],vars={},sources=new Map();let missing=[];
 for(const d of deps){const q=x.results[d];for(const s of q?.sources||[])sources.set(s.id,s);if(q?.state!=='ok'){missing.push(d);continue}vars[d]=base.get(d).unit==='amount'?q.value/10000:q.value;}
 const trace=[...sources.values()];if(missing.length)return {state:'missing',value:null,reason:'Dépendances indisponibles : '+missing.join(', '),sources:trace};
 try{let v=evaluate(k.expr,vars);if(!Number.isFinite(v)||Math.abs(v)>Number.MAX_SAFE_INTEGER/10000)throw Error('Résultat hors précision du pilote.');return {state:'ok',value:v,reason:'',sources:trace}}catch(e){return {state:'invalid',value:null,reason:e.message,sources:trace}}}
function build(c,selected,fi,evaluate,company,notes='',title='Rapport financier'){
 validateConfig(c,fi);if(!selected.length||selected.length>8)throw Error('Sélectionner au moins une version financière (8 maximum).');if(!company?.id)throw Error('Société requise.');
 const metaMap=new Map(meta(fi).map(m=>[m.key,m]));const customMap=new Map(c.custom.map(k=>[k.key,k]));
 const periods=selected.map(x=>({year_id:x.y.id,year_label:x.y.values.label,period_id:x.p.id,start:x.period.start_date,end:x.period.end_date,snapshot_id:x.s.id,snapshot_label:x.s.values.label,snapshot_revision:String(x.s.values.revision),snapshot_version:x.s.version??null,snapshot_status:x.s.status,currency:x.currency,full:x.full,comparable_to_previous:x.previous?fi.comparable(x.previous,x):false}));
 const facts=[],lineage=[];for(const x of selected)for(const key of c.metrics){const custom=customMap.get(key),m=custom||metaMap.get(key),q=custom?customResult(m,x,fi,evaluate):x.results[key]||{state:'missing',value:null,reason:'Indisponible',sources:[]};const id=x.s.id+'::'+key;let value=q.state==='ok'?(custom?q.value:m.unit==='amount'?q.value/10000:q.value):null;if(value!==null&&!Number.isFinite(value))throw Error('Résultat non fini.');facts.push({id,snapshot_id:x.s.id,key,label:m.label,unit:m.unit==='amount'?x.currency:m.unit,value,state:q.state,reason:q.reason||'',formula:custom?m.expr:m.formula,kind:custom?'custom':'standard'});for(const s of q.sources||[])lineage.push({fact_id:id,...s});}
 const manifest={schema:SCHEMA,engine:fi.VERSION,report_engine:VERSION,periods:periods.map(x=>({snapshot_id:x.snapshot_id,snapshot_version:x.snapshot_version,period_id:x.period_id})),sources:selected.map(x=>({snapshot_id:x.s.id,mapping:x.mapping||{},rows:x.all.map(r=>({id:r.id,version:r.version??null,status:r.status,values:Object.fromEntries(sourceFields.map(k=>[k,r.values[k]??null]))}))}))};
 return {manifest,schema:SCHEMA,engine:fi.VERSION,report_engine:VERSION,company_id:company.id,company_label:company.values.legal_name,title:String(title).slice(0,150),notes:String(notes).slice(0,2000),created_at:new Date().toISOString(),config:JSON.parse(JSON.stringify(c)),periods,facts,lineage};
}
function flat(p){const periods=new Map(p.periods.map(x=>[x.snapshot_id,x]));return p.facts.map(f=>{const x=periods.get(f.snapshot_id);return [p.company_id,p.company_label,x.year_id,x.year_label,x.period_id,x.start,x.end,x.snapshot_id,x.snapshot_revision,x.snapshot_status,x.currency,x.full?'entier':'intermédiaire',f.id,f.key,f.label,f.unit,f.value,f.state,f.reason,f.formula,f.kind,p.engine,p.report_engine]})}
const headers=['Societe_ID','Societe','Exercice_ID','Exercice','Periode_ID','Debut','Fin','Version_ID','Revision','Statut_version','Devise','Couverture','Fait_ID','KPI_Code','KPI','Unite','Valeur','Etat','Motif','Formule','Type','Moteur_financier','Moteur_reporting'];
function matrix(p){return [['Indicateur / unité',...p.periods.map(x=>x.year_label+' · '+x.start+' / '+x.end+' · r'+x.snapshot_revision)],...p.config.metrics.map(k=>{const fs=p.periods.map(x=>p.facts.find(f=>f.snapshot_id===x.snapshot_id&&f.key===k));return [fs[0].label+' ('+fs[0].unit+')',...fs.map(f=>f.state==='ok'?f.value:null)]})]}
return {VERSION,SCHEMA,defaults,meta,validateConfig,build,flat,headers,matrix,customResult};})();
if(typeof module!=='undefined'&&module.exports)module.exports=RP;
