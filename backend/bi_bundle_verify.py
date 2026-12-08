"""Verify operational BI ZIP bytes, schema and referential integrity without extraction.
Checksums detect corruption/mixed exports, not a maliciously rewritten manifest.
This is not a Power BI Desktop/Service execution or a financial certification.
"""
import argparse
import csv
import io
import json
import re
import zipfile
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from . import operational_bi as ob
from .release import RELEASE

MAX_BYTES=128*1024*1024
HEX=re.compile(r'[0-9a-f]{64}')


def unique_object(items):
    result={}
    for k,v in items:
        if k in result:raise ValueError('Duplicate manifest key')
        result[k]=v
    return result


def verify(source, expected_digest=None):
    names={n+'.csv' for n in ob.SCHEMA}
    with zipfile.ZipFile(source) as z:
        entries=z.infolist()
        if len(entries)!=len(names)+1 or {x.filename for x in entries}!=names|{'manifest.json'} or sum(x.file_size for x in entries)>MAX_BYTES:
            raise ValueError('Unexpected archive members or size')
        if z.getinfo('manifest.json').file_size>65536:raise ValueError('Manifest too large')
        m=json.loads(z.read('manifest.json'),object_pairs_hook=unique_object)
        if (m['version']!=ob.VERSION or m['schema']!=ob.SCHEMA or m['keys']!=ob.KEYS or m['relationships']!=ob.RELATIONS or m['exact_decimal_columns']!=ob.AMOUNTS or m['note']!=ob.NOTE):
            raise ValueError('Schema mismatch')
        digest=m['digest']
        if not isinstance(digest,str) or not HEX.fullmatch(digest) or (expected_digest is not None and digest!=expected_digest):raise ValueError('Dataset identity mismatch')
        counts=m['row_counts'];hashes=m['csv_sha256']
        if set(counts)!=set(ob.SCHEMA) or any(type(n) is not int or n<0 for n in counts.values()) or sum(counts.values())>ob.MAX_ROWS or not 1<=counts['Sources']<=6 or set(hashes)!=names:
            raise ValueError('Invalid manifest coverage')
        tables={}
        for name,fields in ob.SCHEMA.items():
            filename=name+'.csv';raw=z.read(filename)
            if hashes[filename]!=sha256(raw).hexdigest():raise ValueError('CSV integrity mismatch')
            rows=csv.reader(io.StringIO(raw.decode('utf-8-sig'),newline=''),delimiter=';',strict=True)
            if next(rows,None)!=['dataset_digest',*fields]:raise ValueError('CSV header mismatch')
            table=[]
            for values in rows:
                if len(values)!=len(fields)+1 or values[0]!=digest or len(table)>=counts[name]:raise ValueError('CSV record mismatch')
                row=dict(zip(fields,values[1:]))
                for key in ob.AMOUNTS.get(name,[]):
                    value=row[key]
                    if value and (not re.fullmatch(r'-?[0-9]+(?:\.[0-9]+)?',value) or not Decimal(value).is_finite()):raise ValueError('Invalid exact decimal')
                table.append(row)
            if len(table)!=counts[name]:raise ValueError('CSV row count mismatch')
            tables[name]=table
        ob.validate(tables)
    return {'release':RELEASE,'scope':'local_bi_bundle_integrity','verified':True,'tables':len(tables),'rows':sum(counts.values()),'dataset_digest':digest,'expected_digest_checked':expected_digest is not None,'manifest_authenticated':False,'powerbi_execution_verified':False,'production_authorized':False}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('archive',type=Path);p.add_argument('--expected-digest');a=p.parse_args()
    try:report=verify(a.archive,a.expected_digest)
    except Exception as exc:report={'release':RELEASE,'verified':False,'error_type':type(exc).__name__,'production_authorized':False}
    print(json.dumps(report,indent=2));return 0 if report['verified'] else 1

if __name__=='__main__':raise SystemExit(main())
