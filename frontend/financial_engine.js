/* DIAVIFIN financial analysis engine V0.6.1. Deterministic, read-only, no external dependencies.
   Monetary values use integer units of 1/10,000 of the explicitly selected currency. */
const FI = (()=>{
const VERSION='0.6.1';
const inputs = [
 ['FIXED','Bilan','balance_sheet','asset','Actif immobilisé net','nonnegative'],
 ['STOCK','Bilan','balance_sheet','asset','Stocks nets','nonnegative'],
 ['CLIENT','Bilan','balance_sheet','asset','Créances clients nettes TTC','nonnegative'],
 ['OCA','Bilan','balance_sheet','asset','Autres actifs circulants d’exploitation','nonnegative'],
 ['NOCA','Bilan','balance_sheet','asset','Actifs circulants hors exploitation','nonnegative'],
 ['CASH_A','Bilan','balance_sheet','asset','Trésorerie-actif','nonnegative'],
 ['ASSETS','Bilan','balance_sheet','asset','Total actif net publié','nonnegative'],
 ['EQUITY','Bilan','balance_sheet','equity','Capitaux propres (résultat inclus)','signed'],
 ['DEBT','Bilan','balance_sheet','liability','Dettes de financement','nonnegative'],
 ['STABLE_OTHER','Bilan','balance_sheet','liability','Autres financements permanents','nonnegative'],
 ['SUPPLIER','Bilan','balance_sheet','liability','Dettes fournisseurs TTC','nonnegative'],
 ['OCL','Bilan','balance_sheet','liability','Autres passifs circulants d’exploitation','nonnegative'],
 ['NOCL','Bilan','balance_sheet','liability','Passifs circulants hors exploitation','nonnegative'],
 ['CASH_L','Bilan','balance_sheet','liability','Trésorerie-passif','nonnegative'],
 ['LIABS','Bilan','balance_sheet','liability','Total passif publié (capitaux propres inclus)','nonnegative'],
 ['SALES','CPC / ESG','income_statement','income','Chiffre d’affaires HT','signed'],
 ['TRADE_MARGIN','CPC / ESG','esg','other','Marge brute sur ventes en l’état','signed'],
 ['PRODUCTION','CPC / ESG','esg','other','Production de l’exercice (variation incluse)','signed'],
 ['CONSUMPTION','CPC / ESG','esg','other','Consommation de l’exercice (hors marchandises revendues)','signed'],
 ['OP_SUBSIDIES','CPC / ESG','income_statement','income','Subventions d’exploitation','nonnegative'],
 ['OP_TAX','CPC / ESG','income_statement','expense','Impôts et taxes d’exploitation','nonnegative'],
 ['PERSONNEL','CPC / ESG','income_statement','expense','Charges de personnel','nonnegative'],
 ['OP_OTHER_IN','CPC / ESG','income_statement','income','Autres produits d’exploitation (hors EBE et reprises/transferts)','nonnegative'],
 ['OP_OTHER_OUT','CPC / ESG','income_statement','expense','Autres charges d’exploitation (hors EBE et dotations)','nonnegative'],
 ['OP_REVERSALS','CPC / ESG','income_statement','income','Reprises et transferts de charges d’exploitation','nonnegative'],
 ['OP_DEPR','CPC / ESG','income_statement','expense','Dotations d’exploitation','nonnegative'],
 ['FIN_IN','CPC / ESG','income_statement','income','Produits financiers','nonnegative'],
 ['FIN_OUT','CPC / ESG','income_statement','expense','Charges financières','nonnegative'],
 ['NC_IN','CPC / ESG','income_statement','income','Produits non courants','nonnegative'],
 ['NC_OUT','CPC / ESG','income_statement','expense','Charges non courantes','nonnegative'],
 ['TAX','CPC / ESG','income_statement','expense','Impôts sur les résultats','signed'],
 ['NET_PUB','CPC / ESG','income_statement','other','Résultat net publié','signed'],
 ['OP_PUB','CPC / ESG','income_statement','other','Résultat d’exploitation publié','signed'],
 ['INTEREST','Ratios / CAF','income_statement','expense','Charges d’intérêts (hors autres charges financières)','nonnegative'],
 ['CREDIT_SALES','Ratios / CAF','income_statement','income','Ventes à crédit TTC de la période','nonnegative'],
 ['CREDIT_PURCHASES','Ratios / CAF','income_statement','expense','Achats à crédit TTC de la période','nonnegative'],
 ['COST_SOLD','Ratios / CAF','income_statement','expense','Coût des biens vendus de la période','nonnegative'],
 ['NC_CHARGES','Ratios / CAF','esg','other','Charges calculées non décaissables hors cessions','nonnegative'],
 ['NC_REVERSALS','Ratios / CAF','esg','other','Produits calculés non encaissables hors cessions et quote-part subventions','nonnegative'],
 ['DISPOSAL_NBV','Ratios / CAF','esg','other','Valeur nette comptable des immobilisations cédées','nonnegative'],
 ['DISPOSAL_PROCEEDS','Ratios / CAF','esg','other','Produits de cession d’immobilisations','nonnegative'],
 ['GRANTS_RELEASE','Ratios / CAF','esg','other','Quote-part des subventions d’investissement virée au résultat','nonnegative'],
 ['DISTRIBUTIONS','Ratios / CAF','esg','other','Distributions de bénéfices de la période (convention à vérifier)','nonnegative'],
 ['CFO','Flux','cash_flow','other','Flux opérationnels nets (encaissés + / décaissés −)','signed'],
 ['CFI','Flux','cash_flow','other','Flux d’investissement nets','signed'],
 ['CFF','Flux','cash_flow','other','Flux de financement nets','signed'],
 ['FX','Flux','cash_flow','other','Effet de change et autres écarts de trésorerie','signed'],
 ['CASH_OPEN','Flux','cash_flow','other','Trésorerie nette initiale (périmètre des flux)','signed'],
 ['CASH_CLOSE','Flux','cash_flow','other','Trésorerie nette finale (périmètre des flux)','signed'],
 ['CAPEX','Flux','cash_flow','other','Décaissements d’investissements (positifs)','nonnegative']
].map(([key,group,type,side,label,sign])=>({key,group,type,side,label,sign,code:'DF_'+key}));
const defs=[]; const define=(key,group,label,unit,dep,formula,fn,essential=false)=>defs.push({key,group,label,unit,dep,formula,fn,essential});
const sum=(...a)=>{let s=0;for(const v of a){s+=v;if(!Number.isSafeInteger(s))throw Error('Somme hors précision sûre');}return s};
const ratio=(a,b,f=1)=>{if(!(b>0))throw Error('Dénominateur nul ou négatif : non applicable');let r=a/b*f;if(!Number.isFinite(r))throw Error('Ratio non fini');return r};
const amount=(k,g,l,d,f,fn,ess=false)=>define(k,g,l,'amount',d,f,fn,ess);
const pct=(k,g,l,d,f,fn,ess=false)=>define(k,g,l,'%',d,f,fn,ess);
const coef=(k,g,l,d,f,fn,ess=false)=>define(k,g,l,'x',d,f,fn,ess);
const days=(k,g,l,d,f,fn)=>define(k,g,l,'jours',d,f,fn);
amount('PERMANENT','Structure','Financement permanent',['EQUITY','DEBT','STABLE_OTHER'],'EQUITY + DEBT + STABLE_OTHER',sum);
amount('CURRENT_ASSET','Structure','Actif circulant hors trésorerie',['STOCK','CLIENT','OCA','NOCA'],'STOCK + CLIENT + OCA + NOCA',sum);
amount('CURRENT_LIAB','Structure','Passif circulant hors trésorerie',['SUPPLIER','OCL','NOCL'],'SUPPLIER + OCL + NOCL',sum);
amount('ASSET_CALC','Structure','Total actif reconstitué',['FIXED','CURRENT_ASSET','CASH_A'],'FIXED + CURRENT_ASSET + CASH_A',sum);
amount('LIAB_CALC','Structure','Total passif reconstitué',['PERMANENT','CURRENT_LIAB','CASH_L'],'PERMANENT + CURRENT_LIAB + CASH_L',sum);
amount('FRNG','Équilibre','Fonds de roulement net global',['PERMANENT','FIXED'],'PERMANENT − FIXED',(a,b)=>sum(a,-b),true);
amount('BFRE','Équilibre','BFR d’exploitation',['STOCK','CLIENT','OCA','SUPPLIER','OCL'],'STOCK + CLIENT + OCA − SUPPLIER − OCL',(a,b,c,d,e)=>sum(a,b,c,-d,-e),true);
amount('BFRHE','Équilibre','BFR hors exploitation',['NOCA','NOCL'],'NOCA − NOCL',(a,b)=>sum(a,-b));
amount('BFR','Équilibre','BFR global',['BFRE','BFRHE'],'BFRE + BFRHE',sum,true);
amount('TN','Équilibre','Trésorerie nette (directe)',['CASH_A','CASH_L'],'CASH_A − CASH_L',(a,b)=>sum(a,-b),true);
amount('TN_FR','Équilibre','Trésorerie nette (fonctionnelle)',['FRNG','BFR'],'FRNG − BFR',(a,b)=>sum(a,-b));
amount('NET_DEBT','Structure','Dette financière nette',['DEBT','CASH_L','CASH_A'],'DEBT + CASH_L − CASH_A',(a,b,c)=>sum(a,b,-c),true);
amount('CAP_EMP','Structure','Capitaux employés (convention fonctionnelle)',['FIXED','BFR'],'FIXED + BFR',sum);
amount('VA','Performance','Valeur ajoutée',['TRADE_MARGIN','PRODUCTION','CONSUMPTION'],'TRADE_MARGIN + PRODUCTION − CONSUMPTION',(a,b,c)=>sum(a,b,-c),true);
amount('EBE','Performance','Excédent brut d’exploitation',['VA','OP_SUBSIDIES','OP_TAX','PERSONNEL'],'VA + OP_SUBSIDIES − OP_TAX − PERSONNEL',(a,b,c,d)=>sum(a,b,-c,-d),true);
amount('OP_RESULT','Performance','Résultat d’exploitation reconstitué',['EBE','OP_OTHER_IN','OP_OTHER_OUT','OP_REVERSALS','OP_DEPR'],'EBE + OP_OTHER_IN − OP_OTHER_OUT + OP_REVERSALS − OP_DEPR',(a,b,c,d,e)=>sum(a,b,-c,d,-e),true);
amount('FIN_RESULT','Performance','Résultat financier',['FIN_IN','FIN_OUT'],'FIN_IN − FIN_OUT',(a,b)=>sum(a,-b));
amount('CURRENT_RESULT','Performance','Résultat courant',['OP_RESULT','FIN_RESULT'],'OP_RESULT + FIN_RESULT',sum);
amount('NC_RESULT','Performance','Résultat non courant',['NC_IN','NC_OUT'],'NC_IN − NC_OUT',(a,b)=>sum(a,-b));
amount('PRE_TAX','Performance','Résultat avant impôts',['CURRENT_RESULT','NC_RESULT'],'CURRENT_RESULT + NC_RESULT',sum);
amount('NET_RESULT','Performance','Résultat net reconstitué',['PRE_TAX','TAX'],'PRE_TAX − TAX',(a,b)=>sum(a,-b),true);
amount('CAF','Flux & CAF','CAF additive (à valider)',['NET_PUB','NC_CHARGES','NC_REVERSALS','DISPOSAL_NBV','DISPOSAL_PROCEEDS','GRANTS_RELEASE'],'NET_PUB + NC_CHARGES − NC_REVERSALS + DISPOSAL_NBV − DISPOSAL_PROCEEDS − GRANTS_RELEASE',(a,b,c,d,e,f)=>sum(a,b,-c,d,-e,-f),true);
amount('AUTOFIN','Flux & CAF','Autofinancement indicatif',['CAF','DISTRIBUTIONS'],'CAF − DISTRIBUTIONS',(a,b)=>sum(a,-b));
amount('CF_CHANGE','Flux & CAF','Variation de trésorerie selon flux',['CFO','CFI','CFF','FX'],'CFO + CFI + CFF + FX',sum,true);
amount('CF_CLOSING','Flux & CAF','Trésorerie finale reconstituée',['CASH_OPEN','CF_CHANGE'],'CASH_OPEN + CF_CHANGE',sum);
amount('FREE_CASH','Flux & CAF','Flux opérationnels après CAPEX (indicateur simple)',['CFO','CAPEX'],'CFO − CAPEX',(a,b)=>sum(a,-b));
pct('MARGIN_VA','Rentabilité','Taux de valeur ajoutée',['VA','SALES'],'VA / SALES × 100',(a,b)=>ratio(a,b,100));
pct('MARGIN_EBE','Rentabilité','Marge EBE',['EBE','SALES'],'EBE / SALES × 100',(a,b)=>ratio(a,b,100),true);
pct('MARGIN_OP','Rentabilité','Marge d’exploitation (publiée)',['OP_PUB','SALES'],'OP_PUB / SALES × 100',(a,b)=>ratio(a,b,100));
pct('MARGIN_NET','Rentabilité','Marge nette (publiée)',['NET_PUB','SALES'],'NET_PUB / SALES × 100',(a,b)=>ratio(a,b,100),true);
pct('ROE','Rentabilité','ROE sur capitaux propres moyens',['NET_PUB','EQUITY','prev:EQUITY'],'NET_PUB / moyenne(EQUITY, EQUITY précédente) × 100',(a,b,c)=>{if(b<=0||c<=0)throw Error('Capitaux propres non positifs sur au moins une clôture');return ratio(a,(b+c)/2,100)},true);
pct('ROA','Rentabilité','ROA net sur actif moyen',['NET_PUB','ASSETS','prev:ASSETS'],'NET_PUB / moyenne(ASSETS, ASSETS précédent) × 100',(a,b,c)=>ratio(a,(b+c)/2,100));
pct('ROCE','Rentabilité','ROCE avant impôt (fonctionnel)',['OP_PUB','CAP_EMP','prev:CAP_EMP'],'OP_PUB / moyenne(CAP_EMP, CAP_EMP précédent) × 100',(a,b,c)=>ratio(a,(b+c)/2,100));
coef('ASSET_TURN','Rentabilité','Rotation de l’actif moyen',['SALES','ASSETS','prev:ASSETS'],'SALES / moyenne(ASSETS, ASSETS précédent)',(a,b,c)=>ratio(a,(b+c)/2));
pct('AUTONOMY','Solvabilité','Autonomie financière',['EQUITY','ASSETS'],'EQUITY / ASSETS × 100',(a,b)=>ratio(a,b,100),true);
coef('GEARING','Solvabilité','Gearing net',['NET_DEBT','EQUITY'],'NET_DEBT / EQUITY',ratio,true);
coef('DEBT_EBE','Solvabilité','Dette financière nette / EBE de la période',['NET_DEBT','EBE'],'NET_DEBT / EBE',ratio);
coef('INTEREST_COVER','Solvabilité','Couverture des intérêts',['OP_PUB','INTEREST'],'OP_PUB / INTEREST',ratio,true);
coef('DEBT_CAF','Solvabilité','Dette financière nette / CAF de la période',['NET_DEBT','CAF'],'NET_DEBT / CAF',ratio);
coef('CURRENT_RATIO','Liquidité','Liquidité générale (trésorerie incluse)',['CURRENT_ASSET','CASH_A','CURRENT_LIAB','CASH_L'],'(CURRENT_ASSET + CASH_A) / (CURRENT_LIAB + CASH_L)',(a,b,c,d)=>ratio(sum(a,b),sum(c,d)),true);
coef('QUICK_RATIO','Liquidité','Liquidité réduite',['CURRENT_ASSET','CASH_A','STOCK','CURRENT_LIAB','CASH_L'],'(CURRENT_ASSET + CASH_A − STOCK) / (CURRENT_LIAB + CASH_L)',(a,b,c,d,e)=>ratio(sum(a,b,-c),sum(d,e)));
coef('CASH_RATIO','Liquidité','Liquidité immédiate',['CASH_A','CURRENT_LIAB','CASH_L'],'CASH_A / (CURRENT_LIAB + CASH_L)',(a,b,c)=>ratio(a,sum(b,c)));
days('DSO','BFR & délais','Délai clients (TTC, ventes à crédit)',['CLIENT','prev:CLIENT','CREDIT_SALES','period:days'],'moyenne(CLIENT, CLIENT précédent) / CREDIT_SALES × jours',(a,b,c,d)=>ratio((a+b)/2,c,d));
days('DPO','BFR & délais','Délai fournisseurs (TTC, achats à crédit)',['SUPPLIER','prev:SUPPLIER','CREDIT_PURCHASES','period:days'],'moyenne(SUPPLIER, SUPPLIER précédent) / CREDIT_PURCHASES × jours',(a,b,c,d)=>ratio((a+b)/2,c,d));
days('DIO','BFR & délais','Durée de rotation des stocks',['STOCK','prev:STOCK','COST_SOLD','period:days'],'moyenne(STOCK, STOCK précédent) / COST_SOLD × jours',(a,b,c,d)=>ratio((a+b)/2,c,d));
days('CCC','BFR & délais','Cycle de conversion de trésorerie',['DSO','DIO','DPO'],'DSO + DIO − DPO',(a,b,c)=>a+b-c);
days('BFR_DAYS','BFR & délais','BFR d’exploitation en jours de CA HT',['BFRE','SALES','period:days'],'BFRE / SALES × jours',(a,b,c)=>ratio(a,b,c));
amount('CHK_ASSETS','Contrôles','Actif publié − actif reconstitué',['ASSETS','ASSET_CALC'],'ASSETS − ASSET_CALC',(a,b)=>sum(a,-b));
amount('CHK_LIABS','Contrôles','Passif publié − passif reconstitué',['LIABS','LIAB_CALC'],'LIABS − LIAB_CALC',(a,b)=>sum(a,-b));
amount('CHK_BALANCE','Contrôles','Écart bilan publié',['ASSETS','LIABS'],'ASSETS − LIABS',(a,b)=>sum(a,-b),true);
amount('CHK_TN','Contrôles','Écart trésorerie directe / fonctionnelle',['TN','TN_FR'],'TN − TN_FR',(a,b)=>sum(a,-b),true);
amount('CHK_OP','Contrôles','Écart résultat exploitation',['OP_PUB','OP_RESULT'],'OP_PUB − OP_RESULT',(a,b)=>sum(a,-b));
amount('CHK_NET','Contrôles','Écart résultat net',['NET_PUB','NET_RESULT'],'NET_PUB − NET_RESULT',(a,b)=>sum(a,-b),true);
amount('CHK_CF','Contrôles','Écart de rapprochement flux / trésorerie',['CASH_CLOSE','CF_CLOSING'],'CASH_CLOSE − CF_CLOSING',(a,b)=>sum(a,-b));
function parseAmount(v){let s=String(v??'').trim().replace(/[ \u00a0\u202f]/g,'').replace(',','.');if(!s||!/^[-]?\d+(\.\d{1,4})?$/.test(s))throw Error('Montant absent ou invalide (4 décimales maximum)');let [a,b='']=s.replace('-','').split('.');let n=BigInt(a)*10000n+BigInt((b+'0000').slice(0,4));if(s.startsWith('-'))n=-n;if(n>BigInt(Number.MAX_SAFE_INTEGER)||n<BigInt(Number.MIN_SAFE_INTEGER))throw Error('Montant hors précision sûre');return Number(n)}
const unavailable=(state,reason,sources=[])=>({value:null,state,reason,sources});
const sourceUnique=a=>[...new Map(a.map(s=>[s.id,s])).values()];
function resolveInputs(lines,currency,mapping={},snapshot={}){
 const out={}, used=new Map();
 if(snapshot.id)lines=lines.filter(r=>r.values?.snapshot_id===snapshot.id);
 for(const m of inputs){let matches=lines.filter(r=>r.values?.statement_type===m.type&&String(r.values?.side??'')===m.side&&String(r.values?.unit??'').toUpperCase()===currency);let selected=Object.prototype.hasOwnProperty.call(mapping,m.key)?mapping[m.key]:null;let candidates=selected!==null?(selected?matches.filter(r=>r.id===selected):[]):matches.filter(r=>r.values.line_code===m.code);
 if(candidates.length!==1){out[m.key]=unavailable(candidates.length>1?'invalid':'missing',candidates.length>1?'Rubrique canonique en double':selected?'Association introuvable ou unité/sens incompatibles':'Rubrique non associée');continue}
 let r=candidates[0],v=r.values,src={id:r.id,snapshot:snapshot.id||v.snapshot_id,period:snapshot.period_id||'',type:v.statement_type,code:v.line_code,label:v.line_label,amount:String(v.amount??''),unit:v.unit,status:r.status||'inconnu',version:r.version??'',document:v.source_document_id||'',sourceType:v.source_type||snapshot.source_type||''};
 try{let n=parseAmount(v.amount);if(m.sign==='nonnegative'&&n<0)throw Error('Montant négatif : convention de signe incompatible');let q={value:n,state:'ok',reason:'',sources:[src]};out[m.key]=q;let u=used.get(r.id)||[];u.push(m.key);used.set(r.id,u)}catch(e){out[m.key]=unavailable('invalid',e.message,[src])}}
 for(const keys of used.values())if(keys.length>1)for(const k of keys)out[k]=unavailable('invalid','Même rubrique associée à plusieurs agrégats : '+keys.join(', '),out[k].sources);
 return out;
}
function dateNum(v){if(!/^\d{4}-\d{2}-\d{2}$/.test(v||''))return NaN;let n=Date.parse(v+'T00:00:00Z');return Number.isFinite(n)&&new Date(n).toISOString().slice(0,10)===v?n/86400000:NaN}
function duration(p){let a=dateNum(p.start_date),b=dateNum(p.end_date);return Number.isFinite(a)&&Number.isFinite(b)&&b>=a?b-a+1:null}
function contiguous(previous,current){return !!previous&&previous.currency===current.currency&&Number.isFinite(dateNum(previous.period.end_date))&&dateNum(previous.period.end_date)+1===dateNum(current.period.start_date)}
function comparable(a,b){if(!a||!b||a.currency!==b.currency)return false;let da=duration(a.period),db=duration(b.period);return da!==null&&db!==null&&Math.abs(da-db)<=1&&a.period.start_date.slice(5)===b.period.start_date.slice(5)&&a.period.end_date.slice(5)===b.period.end_date.slice(5)&&dateNum(a.period.end_date)<dateNum(b.period.start_date)}
function calculate(current,previous=null){const out={...current.inputs};let previousOK=contiguous(previous,current);const read=k=>k==='period:days'?(duration(current.period)!==null?{value:duration(current.period),state:'ok',sources:[]}:unavailable('invalid','Période invalide')):k.startsWith('prev:')?(previousOK?previous.results[k.slice(5)]||unavailable('missing','Solde précédent absent'):unavailable('missing','Période précédente contiguë et de même devise requise')):out[k]||unavailable('missing','Donnée indisponible');
 for(const m of defs){let d=m.dep.map(read),src=sourceUnique(d.flatMap(x=>x.sources||[])),missing=d.map((x,i)=>x.state!=='ok'?m.dep[i]+': '+(x.reason||x.state):null).filter(Boolean);if(missing.length){out[m.key]=unavailable(d.some(x=>x.state==='invalid')?'invalid':d.some(x=>x.state==='missing')?'missing':'na',missing.join(' | '),src);continue}try{let v=m.fn(...d.map(x=>x.value));if(!Number.isFinite(v)||m.unit==='amount'&&!Number.isSafeInteger(v))throw Error('Précision ou résultat invalide');out[m.key]={value:v,state:'ok',reason:'',sources:src}}catch(e){out[m.key]=unavailable('na',e.message,src)}}return out}
const controls=defs.filter(m=>m.group==='Contrôles').map(m=>m.key);
function diagnostics(p){let r=p.results;let rules=[...controls.map(k=>({key:k,label:defs.find(x=>x.key===k).label,test:v=>Math.abs(v)>100,alert:'Écart supérieur à 0,01 unité monétaire : vérifier les rubriques, la période et le périmètre.',ok:'Écart dans la tolérance de 0,01.'})),{key:'TN',label:'Trésorerie nette',test:v=>v<0,alert:'Trésorerie nette négative : examiner les concours bancaires et échéances.',ok:'Trésorerie nette non négative.'},{key:'FRNG',label:'Fonds de roulement',test:v=>v<0,alert:'Financements permanents inférieurs aux immobilisations nettes : analyser la structure.',ok:'Fonds de roulement non négatif.'},{key:'NET_PUB',label:'Résultat net publié',test:v=>v<0,alert:'Perte déclarée : analyser les composantes et la clôture.',ok:'Résultat net non négatif.'},{key:'EQUITY',label:'Capitaux propres',test:v=>v<=0,alert:'Capitaux propres non positifs : vérifier les comptes et les obligations applicables.',ok:'Capitaux propres positifs.'},{key:'CURRENT_RATIO',label:'Liquidité générale',test:v=>v<1,alert:'Ratio inférieur à 1 : examiner les échéances et la liquidité réelle.',ok:'Ratio au moins égal à 1 (seuil indicatif, non sectoriel).'}];return rules.map(x=>({key:x.key,label:x.label,state:r[x.key]?.state!=='ok'?'indisponible':x.test(r[x.key].value)?'alerte':'contrôle',message:r[x.key]?.state!=='ok'?'Non évalué : '+(r[x.key]?.reason||'donnée absente'):x.test(r[x.key].value)?x.alert:x.ok}))}
return {VERSION,inputs,defs,parseAmount,resolveInputs,calculate,diagnostics,comparable,contiguous,duration,dateNum,unavailable};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=FI;
