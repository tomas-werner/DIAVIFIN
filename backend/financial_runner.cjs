/* RC3: fixed server entry point. Input via stdin, no dynamic require/eval. */
'use strict';
const fs=require('node:fs');
const FI=require('../frontend/features/financial_analysis/domain/engine.js');
const RP=require('../frontend/features/reporting/domain/engine.js');
const evaluate=require('../frontend/shared/domain/formula_engine.js');
try {
 const request=JSON.parse(fs.readFileSync(0,'utf8'));
 const keys=new Set(FI.inputs.map(x=>x.key));
 const selected=request.selected.map(x=>{
  if(Object.keys(x.mapping).some(k=>!keys.has(k)))throw Error('Code de rubrique inconnu.');
  x.inputs=FI.resolveInputs(x.all,x.currency,x.mapping,{id:x.s.id,period_id:x.p.id,source_type:x.s.values.source_type});
  return x;
 });
 selected.sort((a,b)=>a.period.start_date.localeCompare(b.period.start_date));
 for(let i=0;i<selected.length;i++){
  const x=selected[i];x.previous=selected.slice(0,i).reverse().find(p=>FI.contiguous(p,x))||null;
  x.results=FI.calculate(x,x.previous);x.diagnostics=FI.diagnostics(x);
 }
 const payload=RP.build(request.config,selected,FI,evaluate,request.company,request.notes,request.title);
 const diagnostics=selected.map(x=>({snapshot_id:x.s.id,checks:x.diagnostics}));
 const counts=selected.map(x=>({snapshot_id:x.s.id,computed:Object.values(x.results).filter(q=>q.state==='ok').length,total:Object.keys(x.results).length}));
 process.stdout.write(JSON.stringify({payload,diagnostics,counts}));
} catch(e) { process.stdout.write(JSON.stringify({error:String(e.message||'Calcul invalide').slice(0,300)})); process.exitCode=2; }
