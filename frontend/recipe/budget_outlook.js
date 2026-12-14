'use strict';
const $=id=>document.getElementById(id);
const SERIES={budget_initial:'Budget initial',budget_revised:'Budget révisé',actual:'Réalisé',forecast:'Forecast'};
const PAIRS={revision:'V2 − V1',actual_initial:'Réalisé − V1',actual_revised:'Réalisé − V2',forecast_initial:'Forecast − V1',forecast_revised:'Forecast − V2',forecast_actual:'Forecast − Réalisé'};
const AXES={account:'account_code',project:'project_code',center:'cost_center_code'};
const fields={company:'company_id',initial:'scenario_id',initialCycle:'cycle',revised:'revised_scenario_id',revisedCycle:'revised_cycle',forecast:'forecast_scenario_id',forecastCycle:'forecast_cycle'};
const PAGE=100;
let report=null,offset=0,busy=false;
const el=(tag,t,cls)=>{const n=document.createElement(tag);if(t!==undefined)n.textContent=String(t);if(cls)n.className=cls;return n};
const opt=(v,t)=>{const n=el('option',t);n.value=v;return n};
const money=v=>v===null?'—':String(v).replace('.',',');
const pct=v=>v===null?'—':money(v)+' %';
const status=t=>$('message').textContent=t;
function clear(){report=null;offset=0;$('result').hidden=true;for(const id of ['observed','chart','pairs','detail'])$(id).replaceChildren();$('proof').textContent='';$('scope').textContent='';$('coverage').textContent='';$('count').textContent='';for(const id of Object.keys(AXES))$(id).replaceChildren()}
function lock(v){busy=v;for(const n of $('selection').querySelectorAll('input,button'))n.disabled=v;for(const id of ['exportXlsx','exportCsv'])$(id).disabled=v}
function selection(){
    const q={};
    for(const [id,name] of Object.entries(fields)){
        const v=$(id).value;
        if(!/^[1-9][0-9]{0,17}$/.test(v)|| (id.endsWith('Cycle')&&BigInt(v)>2147483647n))throw Error('Identifiant ou cycle invalide.');
        q[name]=v;
    }
    if(new Set([q.scenario_id,q.revised_scenario_id,q.forecast_scenario_id]).size!==3)throw Error('Sélectionner trois scénarios distincts.');
    const m=$('period').value;
    if(!/^[0-9]{4}-(0[1-9]|1[0-2])$/.test(m)||m.startsWith('0000-'))throw Error('Mois invalide.');
    q.period=m+'-01';
    // Preserve all 18 decimal digits: never convert identifiers to JS numbers.
    const body='{'+Object.entries(fields).map(([,k])=>JSON.stringify(k)+':'+q[k]).join(',')+
       ',"period":'+JSON.stringify(q.period)+',"plan_type":"budget"}';
    return {q,body};
}
function table(id,headers,rows){
    const t=el('table'),head=el('thead'),h=el('tr'),body=el('tbody');
    for(const label of headers){const cell=el('th',label);cell.scope='col';h.append(cell)}
    head.append(h);t.append(head,body);
    for(const cells of rows){const r=el('tr');for(const v of cells)r.append(el('td',v??'—'));body.append(r)}
    $(id).replaceChildren(t);
}
function axisLabel(v){return v===null?'Non affecté':v}
function fillAxes(){
    for(const [id,key] of Object.entries(AXES)){
        const values=[...new Set(report.rows.map(r=>r[key]))].sort((a,b)=>a===b?0:a===null?-1:b===null?1:a.localeCompare(b));
        $(id).replaceChildren(opt('all','Tous'),...values.map(v=>opt(JSON.stringify(v),axisLabel(v))));
    }
    $('coverageFilter').value='all';$('pair').replaceChildren(...Object.entries(PAIRS).map(([k,v])=>opt(k,v)));$('pair').value='actual_revised';
}
function renderGlobal(){
    $('scope').textContent='Mois : '+report.period.slice(0,7)+' · société '+report.company_id+
        ' · révisions '+report.source_revision+' et '+report.revision+' · '+report.grain_count+' grains';
    $('proof').textContent='Empreinte de synthèse : '+report.fingerprint+' · grand livre : '+report.ledger_fingerprint;
    $('observed').replaceChildren(...Object.entries(SERIES).map(([k,label])=>{
        const d=report.observed_totals[k],box=el('div',undefined,'metric');
        box.append(el('div',label),el('strong',money(d.amount)),el('small',d.grains+' grains observés','muted'));return box;
    }));
    const common=report.common_totals;
    $('coverage').textContent=common.matched_grains+' / '+report.grain_count+' grains communs aux quatre séries.';
    $('chart').replaceChildren();
    if(common.matched_grains===0)$('chart').append(el('p','Aucun grain commun : graphique non calculable.'));
    else{
        // Floating point is used only for the visual bar length; values stay strings.
        const max=Math.max(1,...Object.keys(SERIES).map(k=>Math.abs(Number(common[k]))));
        for(const [k,label] of Object.entries(SERIES)){
            const row=el('div',undefined,'bar'),track=el('div',undefined,'track'),bar=el('span'),v=Number(common[k]),width=Math.abs(v)/max*50;
            bar.style.left=(v<0?50-width:50)+'%';bar.style.width=width+'%';track.append(bar);track.setAttribute('aria-hidden','true');
            row.append(el('span',label),track,el('output',money(common[k])));$('chart').append(row);
        }
    }
    table('pairs',['Écart','Grains comparables','Cible','Base','Écart MAD','Écart %'],Object.entries(PAIRS).map(([k,label])=>{
        const x=report.pair_totals[k];return [label,x.matched_grains,money(x.target),money(x.base),money(x.amount),pct(x.pct)];
    }));
}
function detail(){
    if(!report)return;
    const p=$('pair').value,c=$('coverageFilter').value;
    const rows=report.rows.filter(r=>{
        if(!Object.entries(AXES).every(([id,key])=>$(id).value==='all'||$(id).value===JSON.stringify(r[key])))return false;
        const common=Object.keys(SERIES).every(k=>r[k]!==null);
        return c==='all'||(c==='common'&&common)||(c==='missing'&&!common);
    });
    offset=Math.max(0,Math.min(offset,Math.max(0,Math.ceil(rows.length/PAGE)-1)));
    const start=offset*PAGE,shown=rows.slice(start,start+PAGE);
    $('count').textContent=rows.length? (start+1)+'–'+(start+shown.length)+' / '+rows.length+' grains':'0 grain';
    $('prev').disabled=offset===0;$('next').disabled=start+PAGE>=rows.length;
    table('detail',['Compte','Projet','Centre',...Object.values(SERIES),PAIRS[p]+' MAD',PAIRS[p]+' %'],
        shown.map(r=>[r.account_code,axisLabel(r.project_code),axisLabel(r.cost_center_code),...Object.keys(SERIES).map(k=>money(r[k])),
                      money(r.deltas[p].amount),pct(r.deltas[p].pct)]));
}
function show(d,q){
    if(d?.recipe_only!==true)throw Error('Réponse hors recette refusée.');
    const x=d.result;
    if(!x||x.production_authorized!==false||x.actual_completeness_confirmed!==false||x.currency!=='MAD'||x.signed_convention!=='debit_minus_credit'||
       x.company_id!==q.company_id||x.period!==q.period||JSON.stringify(x.scenario_ids)!==JSON.stringify([q.scenario_id,q.revised_scenario_id,q.forecast_scenario_id])||
       JSON.stringify(x.cycles)!==JSON.stringify([Number(q.cycle),Number(q.revised_cycle),Number(q.forecast_cycle)])||
       !Array.isArray(x.rows)||x.rows.length!==x.grain_count||!/^[0-9a-f]{64}$/.test(x.fingerprint))throw Error('Sélection ou réponse incohérente.');
    report=x;renderGlobal();fillAxes();detail();$('result').hidden=false;
}
async function load(e){
    e.preventDefault();if(busy)return;
    clear();
    try{
        const {q,body}=selection();lock(true);status('Calcul en cours…');
        const r=await fetch('summary',{method:'POST',headers:{'Content-Type':'application/json','X-DIAVIFIN-Request':'workspace'},
            body,credentials:'same-origin',cache:'no-store',redirect:'error'});
        if(!r.ok)throw Error('Consultation refusée ou indisponible ('+r.status+').');
        show(await r.json(),q);status('Synthèse chargée. Actualiser pour contrôler les données à nouveau.');
    }catch(err){clear();status(err instanceof Error?err.message:'Synthèse indisponible.')}finally{lock(false)}
}
async function exportReport(format){
    if(busy||!report)return;
    const displayed=report;
    try{
        const {body}=selection();lock(true);status('Vérification du rapport avant export…');
        const request=body.slice(0,-1)+',"file_format":'+JSON.stringify(format)+
            ',"expected_fingerprint":'+JSON.stringify(displayed.fingerprint)+'}';
        const r=await fetch('export',{method:'POST',headers:{'Content-Type':'application/json','X-DIAVIFIN-Request':'workspace'},
            body:request,credentials:'same-origin',cache:'no-store',redirect:'error'});
        if(!r.ok){
            if(r.status===409||r.status===401||r.status===403)clear();
            throw Error(r.status===409?'Rapport modifié : recalculer avant export.':r.status===422?'Export non représentable dans ce format ; essayer XLSX.':'Export refusé ou indisponible ('+r.status+').');
        }
        const media=format==='xlsx'?'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet':'application/zip';
        if(r.headers.get('Content-Type')?.split(';')[0]!==media)throw Error('Format de réponse inattendu.');
        const blob=await r.blob();
        if(report!==displayed)return;
        const url=URL.createObjectURL(blob),link=el('a');
        link.href=url;link.download='diavifin-outlook.'+(format==='xlsx'?'xlsx':'zip');
        document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
        status('Export du périmètre global préparé.');
    }catch(err){status(err instanceof Error?err.message:'Export indisponible.')}finally{lock(false)}
}
$('exportXlsx').addEventListener('click',()=>exportReport('xlsx'));
$('exportCsv').addEventListener('click',()=>exportReport('csv'));
$('selection').addEventListener('submit',load);
$('selection').addEventListener('input',()=>{if(!busy){clear();status('Sélection modifiée : recalcul nécessaire.')}});
for(const id of [...Object.keys(AXES),'coverageFilter','pair'])$(id).addEventListener('change',()=>{offset=0;detail()});
$('prev').addEventListener('click',()=>{offset--;detail()});
$('next').addEventListener('click',()=>{offset++;detail()});
window.addEventListener('pagehide',clear);
