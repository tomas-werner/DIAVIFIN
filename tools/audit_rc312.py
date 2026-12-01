"""RC31.2 bounded cross-layer audit: DDL inventory, route/asset wiring, JS and Python syntax.
Static paths only; dynamic URL construction and actual PG execution require separate tests.
"""
import argparse,ast,inspect,json,re,subprocess,sys,tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from fastapi.routing import APIRoute
from tools.audit_rc311 import audit as previous_audit,MIGRATIONS,Inventory
from backend.server import app
from backend import normalized_read as nr,normalized_bridge as nb
from backend.legacy_normalization import ALIASES
from backend.accounting_ledger import JOURNAL

class Page(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=False);self.scripts=[];self.links=[];self.current=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='a' and (a.get('href') or '').startswith('/') and not a['href'].startswith('//'):self.links.append(a['href'])
        if tag=='script':
            if a.get('src'):self.links.append(a['src'])
            elif a.get('type','').lower() in ('','text/javascript','application/javascript','module'):self.current=[]
    def handle_data(self,data):
        if self.current is not None:self.current.append(data)
    def handle_endtag(self,tag):
        if tag=='script' and self.current is not None:self.scripts.append(''.join(self.current));self.current=None

def resolve_file(node):
    if isinstance(node,ast.Name) and node.id=='ROOT':return ROOT
    if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Div) and isinstance(node.right,ast.Constant) and isinstance(node.right.value,str):return resolve_file(node.left)/node.right.value
    raise ValueError('Non-literal asset path')

def audit(include_private=False):
    prev=previous_audit();inv=Inventory()
    for f in [*MIGRATIONS,'migrations/022_legacy_normalization_RC311.sql']:inv.feed(ROOT/'database'/f)
    errors=[];contracts=[]
    def check_cols(table,cols):
        missing=sorted(set(cols)-set(inv.tables.get(table,{}).get('columns',{})));contracts.append({'table':table,'columns_checked':len(set(cols)),'missing':missing})
        if missing:errors.append('Missing SQL columns: '+table+':'+','.join(missing))
    for t in nb.TABLES:check_cols(t,nb.VALUE_COLUMNS[t]|set(nb.REFERENCE_COLUMNS[t])|set(nr.COLUMNS[t]))
    for t,cols in {JOURNAL:'id company_id code name journal_type source_type validation_status deleted_at', 'ledger_projection.binding':'workspace_id source_company_id company_id','ledger_projection.snapshot':'workspace_id company_id revision source_sha256 entry_count line_count total_debit total_credit','ledger_projection.entry':'workspace_id company_id revision source_entry_id journal_id period_id','ledger_projection.line':'workspace_id company_id revision source_line_id source_entry_id account_id debit credit','ledger_projection.seal':'workspace_id company_id revision','accounting.journal_entry':'company_id'}.items():check_cols(t,cols.split())
    # The source_map is created transactionally by the bridge, not part of baseline DDL.
    runtime=ROOT/'backend/normalized_bridge.py';dynamic_inventory=Inventory();src=runtime.read_text(encoding='utf-8')
    for ddl in re.findall(r"text\('(CREATE TABLE pilot_bridge\.[a-z_]+ \([^'\n]+\))'\)",src):
        with tempfile.TemporaryDirectory() as td:
            f=Path(td)/'runtime.sql';f.write_text(ddl+';');dynamic_inventory.feed(f)
    for t,cols in {'pilot_bridge.projection_manifest':'workspace_id company_id source_revision source_state_sha256 summary','pilot_bridge.source_map':'workspace_id source_revision source_id target_table target_id source_status row_sha256'}.items():
        missing=sorted(set(cols.split())-set(dynamic_inventory.tables.get(t,{}).get('columns',{})));contracts.append({'table':t,'columns_checked':len(cols.split()),'missing':missing,'runtime_ddl':True})
        if missing:errors.append('Missing runtime bridge columns: '+t)
    routes=[r for r in app.routes if isinstance(r,APIRoute)];assets=[];literal_links=[];direct_fetch=[];workspace_bases=[];dynamic=[];js_files=[];py_files=[]
    def matches(path,method=None):return any(r.path_regex.fullmatch(path) and (method is None or method in r.methods) for r in routes)
    for r in routes:
        if r.path.startswith('/api/'):continue
        tree=ast.parse(inspect.getsource(r.endpoint));found=[n for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='FileResponse']
        if len(found)!=1:errors.append('UI endpoint without unique FileResponse: '+r.path);continue
        try:p=resolve_file(found[0].args[0]);rel=p.relative_to(ROOT).as_posix()
        except (ValueError,TypeError,IndexError):errors.append('Unknown UI asset: '+r.path);continue
        assets.append({'route':r.path,'asset':rel,'exists':p.is_file()})
        if not p.is_file():errors.append('Missing UI asset: '+rel)
    for p in sorted((ROOT/'backend').glob('*.py')):
        try:compile(p.read_text(encoding='utf-8'),p.name,'exec');py_files.append(p.name)
        except (SyntaxError,UnicodeError):errors.append('Python syntax: '+p.name)
    frontend=ROOT/'frontend';pages=sorted(p for p in frontend.glob('*.html') if p.name!='index.template.html');pages+=[ROOT/'DIAVIFIN.html']
    if include_private:pages.append(ROOT/'DIAVIFIN_MPI.html')
    blocks=[]
    for p in pages:
        h=Page();h.feed(p.read_text(encoding='utf-8'));name=p.relative_to(ROOT).as_posix()
        for i,s in enumerate(h.scripts):blocks.append((f'{name}#script{i+1}',s))
        if p.parent==frontend:
            for path in sorted(set(h.links)):
                path=urlsplit(path).path;ok=matches(path,'GET');literal_links.append({'asset':name,'path':path,'matched':ok})
                if not ok:errors.append('Unknown literal navigation: '+name+' '+path)
    for p in sorted(frontend.glob('*.js')):blocks.append((p.relative_to(ROOT).as_posix(),p.read_text(encoding='utf-8')))
    # Match explicit static fetch paths and workspace root paths, not arbitrary
    # concatenated suffixes (covered separately by browser/API tests).
    for p in sorted([*frontend.glob('*.js'),*frontend.glob('*.html')]):
        s=p.read_text(encoding='utf-8');name=p.name
        for m in re.finditer(r"\bfetch\(\s*(['\"])(/api/[^'\"?]+)\1\s*(,|\))",s):
            path=m[2];opt=s[m.end():m.end()+140];meth=re.match(r"\s*\{\s*method\s*:\s*['\"](GET|POST|PUT|PATCH|DELETE)['\"]",opt);method=meth[1] if meth else 'GET';ok=matches(path,method);direct_fetch.append({'asset':name,'method':method,'path':path,'matched':ok})
            if not ok:errors.append('Unmatched direct fetch: '+name+' '+method+' '+path)
        for m in re.finditer(r"['\"]/api/collab/workspaces/['\"]\s*\+\s*encodeURIComponent\([^\n]*?\)\s*\+\s*['\"](/[a-z][a-z0-9-]+)(?=[?'\"])",s):
            path='/api/collab/workspaces/RC312'+m[1]
            # This page declares a common URL prefix; it never fetches the prefix itself.
            if name=='financial_automation.html' and m[1]=='/financial-automation':
                suffixes=sorted(set(re.findall(r"\bapi\(\s*['\"](/[a-z-]+)['\"]",s)))
                if not suffixes:errors.append('Missing explicit automation suffixes')
                for suffix in suffixes:
                    ok=matches(path+suffix,'GET');workspace_bases.append({'asset':name,'path':path+suffix,'matched':ok,'prefix_expanded':True})
                    if not ok:errors.append('Unmatched automation endpoint: '+path+suffix)
            else:
                ok=matches(path);workspace_bases.append({'asset':name,'path':path,'matched':ok})
                if not ok:errors.append('Unmatched workspace path: '+name+' '+path)
        if re.search(r'\bfetch\(\s*(?:base|root|url|path|[\'\"]/api/collab[\'\"])',s):dynamic.append(name)
    with tempfile.TemporaryDirectory(prefix='diavifin-syntax-') as td:
        f=Path(td)/'script.js'
        for name,s in blocks:
            f.write_text(s,encoding='utf-8')
            try:r=subprocess.run(['node','--check',str(f)],capture_output=True,timeout=10);ok=r.returncode==0
            except (OSError,subprocess.TimeoutExpired):ok=False
            js_files.append({'asset':name,'syntax_ok':ok})
            if not ok:errors.append('JavaScript syntax: '+name)
    api_schema=app.openapi();documented=sum(len(v) for v in api_schema.get('paths',{}).values());ops=[v.get('operationId') for x in api_schema.get('paths',{}).values() for v in x.values() if isinstance(v,dict) and 'operationId' in v];dup=sorted({x for x in ops if ops.count(x)>1})
    if dup:errors.append('Duplicate OpenAPI operation IDs')
    return {'version':'3.0 RC31.2','scope':'static declarations and local syntax, not SQL execution or security certification','normalized_sql':prev['normalized_sql'],'pilot_tables':prev['pilot_tables'],'catalog':prev['catalog'],'api':{**prev['api'],'openapi_operations':documented,'duplicate_operation_ids':dup},'bridge':{**prev['bridge'],'additional_journal_reference_table':JOURNAL,'combined_business_reference_tables':len(set(nb.TABLES)|set(ALIASES.values())|{JOURNAL}),'ledger_projection_only_tables':['ledger_projection.entry','ledger_projection.line'],'column_contracts':contracts,'atomic_disposable_recipe_prepared':True,'full_normalized_migration':False},'frontend':{'page_routes':assets,'literal_navigation':literal_links,'direct_fetch':direct_fetch,'workspace_path_checks':workspace_bases,'dynamic_fetch_files_not_exhaustively_resolved':sorted(set(dynamic)),'js_checks':js_files,'template_excluded_from_syntax':'index.template.html (compiled bundles checked instead)','private_bundle_checked':include_private},'backend':{'python_syntax_files':py_files},'errors':errors+prev['contract_errors'],'structural_checks_passed':not errors and prev['structural_checks_passed'],'postgresql_executed':False,'production_authorized':False}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path);p.add_argument('--private-mpi',action='store_true');a=p.parse_args();r=audit(a.private_mpi);s=json.dumps(r,ensure_ascii=False,indent=2)+'\n'
    if a.output:
        with a.output.open('x',encoding='utf-8') as f:f.write(s)
    else:print(s,end='')
    sys.exit(not r['structural_checks_passed'])
