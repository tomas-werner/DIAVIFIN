"""Bounded V4 source conversion, including explicit PDF page ranges. No OCR or posting."""
import base64
import binascii
import csv
import io
import re
import unicodedata
from datetime import date, datetime, time
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from fastapi import HTTPException
from pydantic import Field, StrictBool, StrictInt, StrictStr
from .accounting_ledger import StrictModel

MAX_FILE = 2 * 1024 * 1024
MAX_ENCODED = 4 * ((MAX_FILE + 2) // 3)
MAX_EXPANDED = 16 * 1024 * 1024
MAX_ROWS = 2000
MAX_COLUMNS = 80
MAX_CSV = 750000
MAX_PAGES = 20
IDENTIFIERS = {'cheque_number', 'ice', 'bank_reference', 'payment_reference', 'invoice_number',
               'code', 'party_code', 'account_code', 'supplier_code', 'treasury_code', 'asset_code'}
DATES = {'operation_date', 'value_date', 'invoice_date', 'due_date', 'payment_date',
         'acquisition_date', 'commissioning_date', 'movement_date'}
OPTIONAL = {
    'accounts': {'expected_side', 'auxiliary_type'},
    'sage_parties': {'ice'},
    'parties': {'ice', 'account_code'},
    'bank': {'value_date', 'bank_reference', 'cheque_number', 'reported_balance', 'party_code'},
    'invoices': {'account_code'}, 'payments': {'cheque_number'},
    'assets': {'supplier_code'}, 'asset_movements': {'sale_proceeds'},
}


def fail(message, status=422):
    raise HTTPException(status, message)


class SourceSelection(StrictModel):
    filename: StrictStr = Field(min_length=1, max_length=180)
    content_b64: StrictStr = Field(min_length=1, max_length=MAX_ENCODED)
    sheet: StrictStr = Field(default='', max_length=100)
    page: StrictInt = Field(default=1, ge=1, le=MAX_PAGES)
    last_page: StrictInt = Field(default=0, ge=0, le=MAX_PAGES)
    table: StrictInt = Field(default=1, ge=1, le=30)
    header_row: StrictInt = Field(default=1, ge=1, le=200)
    last_row: StrictInt = Field(default=0, ge=0, le=MAX_ROWS+200)


class SourceFile(SourceSelection):
    mapping: dict[str, StrictInt] = Field(max_length=MAX_COLUMNS)
    archive: StrictBool = False
    reviewed_scan: StrictBool = False


def header_for(kind):
    from .import_center import ACCOUNT_HEADER, PARTY_HEADER, BANK_HEADER
    from .commercial_import import INVOICE_HEADER, PAYMENT_HEADER
    from .asset_import import ASSET_HEADER, MOVEMENT_HEADER
    headers = dict(accounts=ACCOUNT_HEADER, sage_parties=PARTY_HEADER, parties=PARTY_HEADER, bank=BANK_HEADER, invoices=INVOICE_HEADER,
                   payments=PAYMENT_HEADER, assets=ASSET_HEADER, asset_movements=MOVEMENT_HEADER)
    if kind not in headers:
        fail('Type de lot inconnu.')
    return headers[kind]


# Suggestions only, not a financial inference. Exact aliases for bank exports;
# unknown or colliding columns remain unassigned for the operator.
BANK_ALIASES = {
    'operation_date': ('date', 'date operation', 'date d operation', 'date comptable'),
    'value_date': ('valeur', 'date valeur', 'date de valeur'),
    'original_label': ('libelle', 'libelle operation', 'description'),
    'bank_reference': ('reference', 'reference bancaire', 'reference operation'),
    'cheque_number': ('cheque', 'numero cheque', 'numero de cheque', 'n cheque'),
    'debit': ('debit', 'montant debit'),
    'credit': ('credit', 'montant credit'),
    'reported_balance': ('solde', 'solde declare', 'solde apres operation'),
    'party_code': ('code tiers',),
}


def column_key(text):
    text = unicodedata.normalize('NFKD', text.casefold())
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', ''.join(c for c in text if not unicodedata.combining(c))).split())


def suggest_mapping(columns, header, kind):
    keys = [column_key(x) for x in columns]
    candidates = {}
    for field in header:
        aliases = {column_key(field)}
        if kind == 'bank':
            aliases.update(BANK_ALIASES.get(field, ()))
        elif kind == 'accounts':
            aliases.update({'code': ('cg num', 'numero compte general'), 'name': ('cg intitule', 'intitule')}.get(field, ()))
        elif kind == 'sage_parties':
            aliases.update({'code': ('ct num', 'numero compte tiers'), 'legal_name': ('ct intitule', 'intitule'), 'account_code': ('cg num', 'compte general')}.get(field, ()))
        matches = [i for i, key in enumerate(keys, 1) if key in aliases]
        if len(matches) == 1:
            candidates[field] = matches[0]
    return {f: i for f, i in candidates.items() if list(candidates.values()).count(i) == 1}


def read_raw(selection):
    name = selection.filename
    if (name != Path(name).name or '\\' in name or any(ord(c)<32 or ord(c)==127 for c in name)):
        fail('Nom de fichier invalide.')
    try:
        raw = base64.b64decode(selection.content_b64, validate=True)
    except (ValueError, binascii.Error):
        fail('Encodage du fichier invalide.')
    if not raw or len(raw)>MAX_FILE:
        fail('Fichier vide ou trop volumineux (2 Mio maximum).', 413)
    ext = Path(name).suffix.lower()
    if ext == '.xlsx':
        validate_xlsx(raw)
    elif ext == '.pdf':
        if not raw.startswith(b'%PDF-'):
            fail('Signature PDF invalide.', 415)
    else:
        fail('Formats pris en charge : XLSX et PDF textuel.', 415)
    return raw, ext[1:]


def validate_xlsx(raw):
    """Bound compressed input and reject macro/external-link/embedded packages."""
    try:
        with ZipFile(io.BytesIO(raw)) as z:
            files = z.infolist()
            names = [f.filename for f in files]
            if (len(files)>300 or len(set(names))!=len(names)
                    or sum(f.file_size for f in files)>MAX_EXPANDED
                    or any(f.flag_bits & 1 or f.file_size>MAX_EXPANDED or f.filename.startswith('/')
                           or '..' in f.filename.split('/') or '\\' in f.filename for f in files)):
                fail('Classeur trop complexe ou archive non admissible.', 413)
            if not {'[Content_Types].xml','xl/workbook.xml'} <= set(names):
                fail('Structure XLSX invalide.', 415)
            if any(any(x in n.lower() for x in ('vbaproject','externallinks/','embeddings/','activex/')) for n in names):
                fail('Macros, liaisons externes et objets embarques interdits.')
            # Validate XML without allowing DTD/entities. Keep spreadsheet parsing read-only.
            from defusedxml.ElementTree import fromstring
            for n in names:
                if n.endswith(('.xml','.rels')):
                    root = fromstring(z.read(n))
                    if re.fullmatch(r'xl/worksheets/sheet[^/]*\.xml', n):
                        from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
                        for cell in root.iter('{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c'):
                            col, row = coordinate_from_string(cell.get('r',''))
                            if row>MAX_ROWS+200 or column_index_from_string(col)>MAX_COLUMNS:
                                fail('Cellule hors limites de la plage Excel.',413)
                    if n.endswith('.rels') and any(e.get('TargetMode','').lower()=='external' for e in root):
                        fail('Relation externe interdite dans le classeur.')
    except HTTPException:
        raise
    except Exception:
        fail('Classeur XLSX illisible ou non admissible.', 415)


def cell_text(cell, field):
    value = cell.value
    if value is None:
        return ''
    if cell.data_type in ('f','e'):
        fail('Formule ou erreur Excel dans une cellule utilisee : '+cell.coordinate)
    if isinstance(value, bool):
        if field not in ('is_customer','is_supplier','active'):
            fail('Booleen Excel inattendu : '+cell.coordinate)
        return '1' if value else '0'
    if isinstance(value, datetime):
        if field not in DATES or value.time()!=time(0):
            fail('Date/heure Excel incompatible : '+cell.coordinate)
        return value.date().isoformat()
    if isinstance(value, date):
        if field not in DATES:
            fail('Date Excel dans une colonne non date : '+cell.coordinate)
        return value.isoformat()
    if isinstance(value, (int,float,Decimal)):
        number=Decimal(str(value))
        if not number.is_finite() or abs(number)>=Decimal('1000000000000000'):
            fail('Valeur numerique Excel hors precision : '+cell.coordinate)
        if field in DATES:
            fail('Date Excel non reconnue : '+cell.coordinate)
        if field in IDENTIFIERS:
            if number!=number.to_integral_value() or number<0:
                fail('Identifiant Excel non entier : '+cell.coordinate)
            # Plain numbers cannot prove a missing leading zero; require explicit text
            # or a literal zero mask for sensitive references.
            mask=cell.number_format
            if re.fullmatch(r'0{2,40}', mask):
                return str(int(number)).zfill(len(mask))
            if field in ('cheque_number','ice','bank_reference','payment_reference','invoice_number'):
                fail('Reference sensible : stocker en texte ou format 000... ('+cell.coordinate+').')
            return str(int(number))
        if '%' in cell.number_format and field not in ('discount_rate','tax_rate'):
            fail('Pourcentage Excel dans une colonne qui ne porte pas un taux ('+cell.coordinate+').')
        return format(number,'f')
    if not isinstance(value,str):
        fail('Type de cellule Excel non pris en charge.')
    return value.strip()


def display(cell):
    if cell.value is None:
        return ''
    if cell.data_type in ('f','e'):
        return '[formule/erreur]'
    if isinstance(cell.value,(int,float)) and not isinstance(cell.value,bool) and re.fullmatch(r'0{2,40}',cell.number_format):
        return str(int(cell.value)).zfill(len(cell.number_format)) if cell.value==int(cell.value) else str(cell.value)
    return str(cell.value)[:250]


def table_data(raw, fmt, selection, kind):
    if fmt=='xlsx':
        if selection.last_page:
            fail('Une plage de pages est reservee aux PDF.')
        from openpyxl import load_workbook
        try:
            wb=load_workbook(io.BytesIO(raw),read_only=True,data_only=False,keep_links=False)
        except Exception:
            fail('Classeur Excel illisible.')
        try:
            sheets=[s.title for s in wb.worksheets if s.sheet_state=='visible']
            if not sheets or len(sheets)>30:
                fail('Nombre de feuilles visibles non admissible.')
            name=selection.sheet or sheets[0]
            if name not in sheets:
                fail('Feuille visible introuvable.')
            ws=wb[name]
            # Bounds apply to the real row iteration, not only claimed sheet dimensions.
            ws.reset_dimensions()
            ws.calculate_dimension(force=True)
            if not ws.max_row or not ws.max_column or ws.max_column>MAX_COLUMNS or ws.max_row>MAX_ROWS+200:
                fail('Dimensions Excel non admissibles (80 colonnes, 2200 lignes).',413)
            end=selection.last_row or ws.max_row
            if not selection.header_row<end<=ws.max_row or end-selection.header_row>MAX_ROWS:
                fail('Plage Excel invalide.')
            cells=list(ws.iter_rows(min_row=selection.header_row,max_row=end,max_col=ws.max_column))
            if len(cells)<2:
                fail('Aucune ligne de donnees.')
            return sheets,name,1,1, cells, end, []
        finally:
            wb.close()
    if kind!='bank':
        fail('Les tableaux PDF sont reserves aux releves bancaires.')
    import fitz
    try:
        with fitz.open(stream=raw,filetype='pdf') as doc:
            if doc.needs_pass or not 1<=doc.page_count<=MAX_PAGES or selection.page>doc.page_count:
                fail('PDF chiffre ou nombre de pages non admissible (20 maximum).')
            last_page = selection.last_page or selection.page
            if not selection.page <= last_page <= doc.page_count:
                fail('Plage de pages PDF invalide.')
            multi = last_page > selection.page
            if multi and selection.last_row:
                fail('PDF multipage : utiliser derniere ligne 0 (fin de chaque tableau).')
            combined, page_rows = [], []
            first_header, first_tables = None, 0
            for number in range(selection.page, last_page+1):
                pg=doc[number-1]
                if pg.rect.width>3000 or pg.rect.height>3000 or not pg.get_text().strip():
                    fail(f'Page {number} sans texte exploitable ou trop grande : OCR non pris en charge.')
                tables=pg.find_tables(strategy='lines_strict').tables
                if not tables or len(tables)>30 or selection.table>len(tables):
                    fail(f'Page {number} : tableau PDF structure introuvable. Export CSV/XLSX requis.')
                data=tables[selection.table-1].extract()
                if not data or len(data)>MAX_ROWS+200 or max(map(len,data))>MAX_COLUMNS:
                    fail(f'Page {number} : dimensions du tableau PDF non admissibles.')
                end=selection.last_row or len(data)
                if not selection.header_row<end<=len(data) or end-selection.header_row>MAX_ROWS:
                    fail(f'Page {number} : plage du tableau PDF invalide.')
                selected=data[selection.header_row-1:end]
                if multi:
                    # No inferred continuation, reordering or dropped footer. Only the
                    # explicitly selected repeated header may be removed on later pages.
                    columns=tuple(str(v or '').strip() for v in selected[0])
                    if (not all(columns) or len(set(columns))!=len(columns)
                            or any(len(row)!=len(columns) for row in selected)):
                        fail(f'Page {number} : en-tete ou colonnes ambigus.')
                    if first_header is not None and columns != first_header:
                        fail(f'Page {number} : en-tete different, importer separement.')
                    if any(tuple(str(v or '').strip() for v in row)==columns for row in selected[1:]):
                        fail(f'Page {number} : en-tete repete dans les donnees.')
                    first_header=columns
                if not combined:
                    combined.extend(selected)
                    first_tables=len(tables)
                else:
                    combined.extend(selected[1:])
                page_rows.append({'page':number,'header_row':selection.header_row,'last_row':end,'selected_rows':len(selected)-1})
                if len(combined)-1>MAX_ROWS:
                    fail('PDF multipage : 2000 lignes au total maximum.',413)
            # Preserve single-page RC7 metadata and historical restoration semantics.
            return [],'',doc.page_count,first_tables,combined,page_rows[0]['last_row'],page_rows if multi else []
    except HTTPException:
        raise
    except Exception:
        fail('Extraction du tableau PDF impossible. Export CSV/XLSX requis.')


def prepare(selection,kind,convert=False):
    if getattr(selection, "reviewed_scan", False):
        fail("Utiliser la transcription controlee du scan, pas le convertisseur de tableau.")
    header=header_for(kind)
    raw,fmt=read_raw(selection)
    sheets,sheet,pages,tables,cells,end,page_rows=table_data(raw,fmt,selection,kind)
    def show(row):
        return [display(cell) if fmt=='xlsx' else str(cell or '')[:250] for cell in row]
    columns=show(cells[0]); width=len(columns)
    if not width:
        fail('Entete vide.')
    metadata=dict(format=fmt,filename=selection.filename,raw_sha256=sha256(raw).hexdigest(),sheet=sheet,
                  page=selection.page if fmt=='pdf' else 1,table=selection.table if fmt=='pdf' else 1,
                  header_row=selection.header_row,last_row=end)
    if page_rows:
        metadata.update(last_page=page_rows[-1]['page'],page_rows=page_rows,last_row=0)
    result=dict(source=metadata,sheets=sheets,page_count=pages,table_count=tables,columns=columns,
                sample=[show(r) for r in cells[1:6]],target_columns=list(header),
                optional_columns=sorted(OPTIONAL[kind]),selected_rows=len(cells)-1,
                suggested_mapping=suggest_mapping(columns,header,kind))
    if not convert:
        return result,raw
    mapping=selection.mapping
    if (set(mapping)-set(header) or set(header)-OPTIONAL[kind]-set(mapping)
            or len(set(mapping.values()))!=len(mapping) or any(i<1 or i>width for i in mapping.values())):
        fail('Correspondance des colonnes incomplete, invalide ou reutilisee.')
    # No source rows silently dropped merely because their mapped values are empty.
    out=io.StringIO(newline=''); writer=csv.writer(out,delimiter=';',lineterminator='\n');writer.writerow(header)
    count=0
    for pos,row in enumerate(cells[1:],selection.header_row+1):
        values=show(row)
        if not any(v.strip() for v in values):
            continue
        line=[]
        for field in header:
            if field not in mapping:
                line.append('');continue
            index=mapping[field]-1
            cell=row[index] if index<len(row) else None
            v=(cell_text(cell,field) if cell is not None else '') if fmt=='xlsx' else str(cell or '').strip()
            if kind in ('accounts','sage_parties') and field in ('code','account_code') and re.fullmatch(r'[0-9]{10}', v) is None:
                fail(f'Compte sur 10 chiffres requis : ligne {pos}. Vérifier les zéros initiaux dans Excel.')
            if field in DATES and re.fullmatch(r'\d{2}/\d{2}/\d{4}',v):
                try:
                    v=datetime.strptime(v,'%d/%m/%Y').date().isoformat()
                except ValueError:
                    fail(f'Date source invalide : ligne {pos}.')
            if '\x00' in v or len(v)>2000 or '\n' in v or '\r' in v:
                fail(f'Cellule multiligne ou trop longue : ligne {pos}.')
            line.append(v)
        if not any(line):
            fail(f'Ligne {pos} contient des donnees hors correspondance.')
        writer.writerow(line);count+=1
    csv_text=out.getvalue()
    if not count or len(csv_text.encode('utf-8'))>MAX_CSV:
        fail('CSV normalise vide ou trop volumineux.',413)
    result.update(csv_text=csv_text,row_count=count,source={**metadata,'mapping':dict(mapping),'archive':selection.archive})
    return result,raw
