"""Build a source-only, checked release archive; never include live storage.
Call with --check-only to validate required files before a recipe.
"""
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import argparse,hashlib
ROOT=Path(__file__).resolve().parents[1]
ROOT_NAMES={'README.md','DIAVIFIN.html','build.py','run_recipe.py','compose.recipe.yaml','compose.transfer.rc14.yaml','.gitignore'}
DIRS={'backend','frontend','database','docs','deployment','tests','tools','integrations','.github'}
EXTS={'.py','.js','.cjs','.css','.html','.sql','.md','.png','.pq','.yml','.yaml','.example','.json'}
REQUIRED={'backend/server.py','backend/collaboration.py','backend/schema_guard.py','backend/financial_runner.cjs','frontend/financial_engine.js','frontend/reporting_engine.js','frontend/formula_engine.js','frontend/catalog.json','frontend/index.template.html','DIAVIFIN.html','database/DIAVIFIN_database.sql','database/pilot_schema_RC12.sql','database/migrations/016_normalized_integrity_RC12.sql','database/RC12_integrity_test.sql','database/recipe_pilot_rc12.sh','database/RC13_projection_rls.sql','database/recipe_projection_rc13.sh','backend/normalized_read.py','frontend/normalized.html','tests/test_projection_rc13.py','backend/requirements.txt','backend/requirements-postgres.txt','tests/test_schema_rc12.py','tools/audit_schema.py','tools/package_release.py','run_recipe.py','.github/workflows/recipe.yml','backend/pilot_transfer.py','tests/test_pilot_transfer_rc14.py','database/recipe_pilot_transfer_rc14.sh','database/RC14_pilot_runtime_grants.sql','backend/postgres_readiness.py','compose.transfer.rc14.yaml'}
REQUIRED.update({'backend/statement_builder.py','frontend/statement_builder.html','tests/test_statement_builder_rc15.py','tests/smoke_statement_builder_rc15.py'})
EXCLUDED={'__pycache__','.venv','venv','node_modules','data','private','secrets','uploads','backups','.git','.pytest_cache'}
def safe_files():
    files=[]
    for p in ROOT.rglob('*'):
        if not p.is_file() or p.is_symlink():continue
        r=p.relative_to(ROOT);parts=r.parts
        if any(x in EXCLUDED for x in parts):continue
        if len(parts)==1:
            if p.name in ROOT_NAMES or p.suffix in {'.bat','.sh'}:files.append(r)
        elif parts[0] in DIRS:
            if p.suffix in EXTS or (parts[0]=='backend' and p.name in {'requirements.txt','requirements-postgres.txt'}) or (parts[0]=='database' and p.name in {'recipe_normalized.sh','recipe_pilot_rc12.sh','recipe_projection_rc13.sh','recipe_pilot_transfer_rc14.sh'}):files.append(r)
    names={x.as_posix() for x in files};missing=REQUIRED-names
    if missing:raise RuntimeError('Missing release assets: '+', '.join(sorted(missing)))
    return sorted(files,key=lambda p:p.as_posix())
def package(output):
    files=safe_files();prefix=ROOT.name
    manifest=''.join(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()+'  '+p.as_posix()+'\n' for p in files)
    with ZipFile(output,'w',compression=ZIP_DEFLATED,compresslevel=6) as z:
        for p in files:z.write(ROOT/p,prefix+'/'+p.as_posix())
        z.writestr(prefix+'/SHA256SUMS.txt',manifest)
    with ZipFile(output) as z:
        if z.testzip():raise RuntimeError('CRC failure')
        for p in files:
            if z.read(prefix+'/'+p.as_posix())!=(ROOT/p).read_bytes():raise RuntimeError('Content mismatch: '+str(p))
        print(f'Archive verified: {len(z.namelist())} files, {output.stat().st_size} bytes; SHA256 manifest included')
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--output',type=Path);a.add_argument('--check-only',action='store_true');p=a.parse_args()
    if p.check_only:print('Required release assets present:',len(safe_files()))
    elif p.output:package(p.output)
    else:a.error('--output or --check-only required')
