"""Static, deliberately bounded DDL inventory for DIAVIFIN's checked-in SQL.
Not a PostgreSQL parser. Does not execute SQL. Checks the simple identifiers,
keys and CREATE TABLE/INDEX / ALTER TABLE ADD patterns used in the repository.
Pilot DDL is compiled separately from SQLAlchemy metadata.
"""
from pathlib import Path
from collections import Counter, defaultdict
import argparse,json,re,sys
ROOT=Path(__file__).resolve().parents[1]
IDENT=r'[a-zA-Z_][a-zA-Z_0-9]*'
NAME=IDENT+r'(?:\.'+IDENT+r')?'

def parts(s,sep=';',nest=False):
    """Split outside literals/comments/dollar quotes and optionally parentheses."""
    out=[];buf=[];i=0;depth=0;quote=None
    while i<len(s):
        if quote:
            if s.startswith(quote,i):
                buf.append(quote);i+=len(quote)
                if quote in ("'",'"') and s.startswith(quote,i):buf.append(quote);i+=len(quote)
                else:quote=None
            else:buf.append(s[i]);i+=1
            continue
        if s.startswith('--',i):
            end=s.find('\n',i);i=len(s) if end<0 else end;buf.append(' ');continue
        if s.startswith('/*',i):
            end=s.find('*/',i+2)
            if end<0:raise ValueError('unclosed comment')
            i=end+2;buf.append(' ');continue
        ch=s[i]
        if ch in ('"',"'"):quote=ch;buf.append(ch);i+=1;continue
        if ch=='$':
            m=re.match(r'\$(?:[a-zA-Z_][a-zA-Z_0-9]*)?\$',s[i:])
            if m:quote=m[0];buf.append(quote);i+=len(quote);continue
        if ch=='(' :depth+=1
        elif ch==')':depth-=1
        if depth<0:raise ValueError('unbalanced parentheses')
        if ch==sep and (not nest or depth==0):
            if ''.join(buf).strip():out.append(''.join(buf).strip())
            buf=[]
        else:buf.append(ch)
        i+=1
    if quote or depth:raise ValueError('unbalanced literals/parentheses')
    if ''.join(buf).strip():out.append(''.join(buf).strip())
    return out

def cols(s):
    c=tuple(v.strip().lower() for v in s.split(','))
    return c if all(re.fullmatch(IDENT,v) for v in c) else ()

class Inventory:
    def __init__(self):
        self.tables={};self.schemas=set();self.views=set();self.functions=set();self.triggers=[];self.fks=[];self.errors=[];self.ignored=[];self.indexes=[];self.ddl_counts=Counter();self.seen=[]
    def table(self,name):return self.tables[name]
    def key(self,t,c):
        if c:self.table(t)['keys'].append(c);self.table(t)['indexes'].append(c)
    def item(self,t,clause):
        s=clause.strip();s=re.sub(r'^CONSTRAINT\s+'+IDENT+r'\s+','',s,flags=re.I)
        m=re.match(r'(?:PRIMARY\s+KEY|UNIQUE)\s*\(([^)]*)\)',s,re.I)
        if m:self.key(t,cols(m[1]));return
        m=re.match(r'FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+('+NAME+r')\s*\(([^)]*)\)',s,re.I)
        if m:self.fks.append((t,cols(m[1]),m[2].lower(),cols(m[3])));return
        if re.match(r'CHECK\b',s,re.I):return
        m=re.match('('+IDENT+r')\s+(.+)',s,re.S)
        if not m:self.errors.append(f'{t}: clause non reconnue');return
        name,decl=m[1].lower(),m[2];tab=self.table(t)
        if name in tab['columns']:self.errors.append(f'{t}.{name}: duplicate column')
        tab['columns'][name]=decl
        if re.search(r'\b(?:PRIMARY\s+KEY|UNIQUE)\b',decl,re.I):self.key(t,(name,))
        fk=re.search(r'\bREFERENCES\s+('+NAME+r')\s*\(([^)]*)\)',decl,re.I)
        if fk:self.fks.append((t,(name,),fk[1].lower(),cols(fk[2])))
    def feed(self,path):
        self.seen.append(path.name)
        for s in parts(path.read_text(encoding='utf-8')):
            self.ddl_counts[s.split()[0].upper()]+=1
            m=re.fullmatch(r'CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?('+NAME+r')\s*\((.*)\)',s,re.I|re.S)
            if m:
                name=m[1].lower()
                if name in self.tables:self.errors.append('duplicate table '+name);continue
                self.tables[name]={'columns':{},'keys':[],'indexes':[],'file':path.name}
                for cl in parts(m[2],',',True):self.item(name,cl)
                continue
            m=re.match(r'ALTER\s+TABLE\s+('+NAME+r')\s+(.+)',s,re.I|re.S)
            if m:
                t=m[1].lower()
                if t not in self.tables:self.errors.append('unknown alter table '+t);continue
                for clause in parts(m[2],',',True):
                    a=re.match(r'ADD\s+(?:COLUMN\s+)?(.+)',clause,re.I|re.S)
                    if a:self.item(t,a[1])
                    else:self.ignored.append(f'{t}: ALTER other than ADD')
                continue
            m=re.match(r'CREATE\s+(UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:'+IDENT+r'\s+)?ON\s+('+NAME+r')\s*\(([^)]*)\)(.*)',s,re.I|re.S)
            if m:
                t=m[2].lower();k=cols(m[3]);self.indexes.append((t,k,'partial' if re.search(r'\bWHERE\b',m[4],re.I) else 'full'))
                if t not in self.tables:self.errors.append('unknown index table '+t)
                elif k and not re.search(r'\bWHERE\b',m[4],re.I):
                    self.table(t)['indexes'].append(k)
                    if m[1]:self.table(t)['keys'].append(k)
                continue
            for kind,dest in [('SCHEMA',self.schemas),('VIEW',self.views),('FUNCTION',self.functions)]:
                m=re.match(r'CREATE\s+(?:OR\s+REPLACE\s+)?'+kind+r'\s+('+NAME+r')\b',s,re.I)
                if m:dest.add(m[1].lower());break
            m=re.match(r'CREATE\s+(?:CONSTRAINT\s+)?TRIGGER\s+('+IDENT+r')\b.*?\bON\s+('+NAME+r')\b.*?EXECUTE\s+(?:FUNCTION|PROCEDURE)\s+('+NAME+r')',s,re.I|re.S)
            if m:self.triggers.append(tuple(x.lower() for x in m.groups()))
    def report(self):
        errors=list(self.errors);unindexed=[];unscoped=[]
        for t,d in self.tables.items():
            for k in d['keys']:
                if not set(k)<=set(d['columns']):errors.append('invalid key '+t+':'+','.join(k))
        for t,cc,rt,rc in self.fks:
            if not cc or not rc or len(cc)!=len(rc) or not set(cc)<=set(self.table(t)['columns']):errors.append('invalid FK columns '+str((t,cc,rt,rc)));continue
            if rt not in self.tables:errors.append('FK missing table '+rt);continue
            dest=self.table(rt)
            if not set(rc)<=set(dest['columns']) or not any(set(rc)==set(k) and len(rc)==len(k) for k in dest['keys']):errors.append('FK missing candidate key '+str((t,cc,rt,rc)))
            if not any(tuple(k[:len(cc)])==cc or set(k[:len(cc)])==set(cc) for k in self.table(t)['indexes']):unindexed.append({'table':t,'columns':list(cc),'target':rt})
            if 'company_id' in self.table(t)['columns'] and 'company_id' in dest['columns'] and not ('company_id' in cc and 'company_id' in rc):unscoped.append({'table':t,'columns':list(cc),'target':rt})
        for trigger,t,f in self.triggers:
            if t not in self.tables or f not in self.functions:errors.append('trigger target/function missing '+str((trigger,t,f)))
        return {'files':self.seen,'schemas':len(self.schemas),'tables':len(self.tables),'columns':sum(len(d['columns']) for d in self.tables.values()),'foreign_keys':len(self.fks),'unique_or_pk_keys':sum(len(d['keys']) for d in self.tables.values()),'explicit_indexes':len(self.indexes),'views':len(self.views),'functions':len(self.functions),'triggers':len(self.triggers),'errors':errors,'foreign_keys_without_full_index_prefix':unindexed,'company_fk_review':unscoped,'unparsed_alter_clauses':self.ignored,'table_counts_by_schema':dict(sorted(Counter(t.split('.')[0] for t in self.tables).items()))}

def dictionary_seed(base, path):
    forms={};fields=set();errors=[]
    def literal(x):
        if not x.startswith("'") or not x.endswith("'"):raise ValueError('expected SQL string literal')
        return x[1:-1].replace("''", "'")
    for statement in parts(path.read_text(encoding='utf-8')):
        m=re.match(r'INSERT\s+INTO\s+configuration\.(form_definition|form_field)\s*\([^)]*\)\s+VALUES\s+(.+)',statement,re.I|re.S)
        if not m:continue
        for item in parts(m[2],',',True):
            if not item.startswith('(') or not item.endswith(')'):raise ValueError('expected SQL seed tuple')
            v=parts(item[1:-1],',',True);form=literal(v[0])
            if m[1]=='form_definition':
                if form in forms:errors.append('duplicate form '+form)
                table=literal(v[3])+'.'+literal(v[4]);forms[form]=table
                if table not in base.tables:errors.append('form table not found '+table)
            else:
                field=literal(v[1]);key=(form,field)
                if key in fields:errors.append('duplicate field '+str(key))
                fields.add(key)
                table=forms.get(form)
                if table not in base.tables or field not in base.table(table)['columns']:errors.append('field not found '+str(key))
    return {'forms':len(forms),'fields':len(fields),'errors':errors}

def inventory():
    db=ROOT/'database';base=Inventory();base.feed(db/'DIAVIFIN_database.sql');b=base.report()
    target=Inventory()
    for f in ['DIAVIFIN_database.sql','migrations/0002_collaboration_DRAFT.sql','migrations/009_reporting_dashboard.sql','migrations/010_group_review.sql']:
        target.feed(db/f)
    before=target.report();target.feed(db/'migrations/016_normalized_integrity_RC12.sql');report=target.report();catalog=json.loads((ROOT/'frontend/catalog.json').read_text(encoding='utf-8'));missing=[];extensions=[];known=0
    for f in catalog['forms']:
        code=f['code'];keys=[a['key'] for a in f['fields']]
        if code not in target.tables:extensions.append({'form':code,'fields':len(keys)});continue
        known+=1
        for k in keys:
            if k not in target.table(code)['columns']:missing.append({'form':code,'field':k})
    return {'foundation':b,'sql_dictionary':dictionary_seed(base,db/'DIAVIFIN_database.sql'),'normalized_target_before_rc12':before,'normalized_target_after_rc12':report,'catalog':{'forms':len(catalog['forms']),'fields':sum(len(f['fields']) for f in catalog['forms']),'forms_with_sql_table':known,'local_or_unmapped_forms':extensions,'unmatched_fields':missing}}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path);a=p.parse_args();r=inventory();s=json.dumps(r,indent=2,ensure_ascii=False);print(s if not a.output else 'Inventory written: '+str(a.output));
    if a.output:a.output.write_text(s+'\n',encoding='utf-8')
    sys.exit(bool(r['foundation']['errors'] or r['sql_dictionary']['errors'] or r['normalized_target_before_rc12']['errors'] or r['normalized_target_after_rc12']['errors']))
