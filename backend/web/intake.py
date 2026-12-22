"""Local document and workbook imports. Access is attached at composition time."""

from datetime import date, datetime
from io import BytesIO
import shutil

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

router = APIRouter()


async def read_limited(file: UploadFile, limit: int = 20 * 1024 * 1024):
    data = await file.read(limit + 1)
    await file.close()
    if len(data) > limit:
        raise HTTPException(413, "Fichier trop volumineux (20 Mo max).")
    if not data:
        raise HTTPException(400, "Fichier vide.")
    return data


@router.post("/api/ocr")
async def extract(file: UploadFile = File(...), language: str = Form("fra+eng")):
    if language not in {"fra+eng", "fra+eng+ara"}:
        raise HTTPException(400, "Langue OCR non autorisée.")
    data = await read_limited(file)
    try:
        from starlette.concurrency import run_in_threadpool

        return await run_in_threadpool(extract_document, data, language)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Extraction impossible : document invalide ou non pris en charge.")


def extract_document(data, language):
    import pymupdf
    import pytesseract
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = 30_000_000
    pages = []

    def perform_ocr(image):
        if not shutil.which("tesseract"):
            raise HTTPException(503, "Installer Tesseract et les langues fra, eng, ara.")
        return pytesseract.image_to_string(
            ImageOps.exif_transpose(image).convert("RGB"), lang=language, timeout=25
        )

    if data.startswith(b"%PDF-"):
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise HTTPException(422, "PDF protégé par mot de passe.")
            if len(doc) > 20:
                raise HTTPException(413, "20 pages maximum par traitement.")
            for idx, page in enumerate(doc):
                text = page.get_text("text", sort=True)
                if len(text.strip()) >= 30:
                    method = "text"
                else:
                    factor = min(2.5, (20_000_000 / max(1, page.rect.width * page.rect.height)) ** 0.5)
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(factor, factor), alpha=False)
                    text = perform_ocr(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
                    method = "ocr"
                pages.append({"page": idx + 1, "method": method, "text": text})
    else:
        from PIL import ImageSequence

        with Image.open(BytesIO(data)) as image:
            if image.format not in {"PNG", "JPEG", "TIFF"}:
                raise HTTPException(415, "Format image non pris en charge.")
            if getattr(image, "n_frames", 1) > 20:
                raise HTTPException(413, "20 images maximum.")
            for idx, frame in enumerate(ImageSequence.Iterator(image)):
                if frame.width * frame.height > 30_000_000:
                    raise HTTPException(413, "Image trop grande.")
                pages.append({"page": idx + 1, "method": "ocr", "text": perform_ocr(frame.copy())})
    return {
        "pages": pages,
        "text": "\n\n".join(f"--- Page {p['page']} ({p['method']}) ---\n{p['text']}" for p in pages),
    }


@router.post("/api/document-review")
async def document_review(file: UploadFile = File(...), language: str = Form("fra+eng")):
    if language not in {"fra+eng", "fra+eng+ara"}:
        raise HTTPException(400, "Langue OCR non autorisée.")
    data = await read_limited(file)
    from starlette.concurrency import run_in_threadpool

    try:
        return await run_in_threadpool(review_document, data, language)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Extraction impossible : document invalide ou non pris en charge.")


def review_document(data, language):
    import hashlib
    import pymupdf

    result = extract_document(data, language)
    result["sha256"] = hashlib.sha256(data).hexdigest()
    result["tables"] = []
    result["warnings"] = []
    # Native ruled PDF tables only; no inferred debit/credit columns from OCR.
    if data.startswith(b"%PDF-"):
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            for p in result["pages"]:
                if p["method"] != "text":
                    continue
                page = doc[p["page"] - 1]
                try:
                    for t in page.find_tables(strategy="lines_strict").tables:
                        if len(result["tables"]) >= 30:
                            result["warnings"].append("Limite de 30 tableaux atteinte.")
                            return result
                        if t.row_count > 501 or t.col_count > 30:
                            result["warnings"].append(f"Tableau page {p['page']} trop grand.")
                            continue
                        cells = t.extract()
                        if len(cells) < 2 or t.col_count < 2:
                            continue
                        result["tables"].append(
                            {"page": p["page"], "rows": [[str(x or "")[:4000] for x in r] for r in cells]}
                        )
                except Exception:
                    result["warnings"].append(f"Détection de tableaux indisponible page {p['page']}.")
    return result


@router.post("/api/xlsx")
async def xlsx(file: UploadFile = File(...)):
    data = await read_limited(file)
    from starlette.concurrency import run_in_threadpool

    try:
        return await run_in_threadpool(read_workbook, data)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Classeur illisible ou non pris en charge.")


# A workbook's dimension metadata is not authoritative. Check actual worksheet
# coordinates before iterating, including sparse rows and understated dimensions.
XLSX_MAX_ROWS = 50_001
XLSX_MAX_COLS = 200
XLSX_MAX_CELLS = 1_000_000
XLSX_MAX_TEXT = 8 * 1024 * 1024


def worksheet_extent(z, path):
    from defusedxml.ElementTree import iterparse
    from openpyxl.utils.cell import coordinate_to_tuple

    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    max_row = max_col = last_row = col = 0
    in_row = False
    with z.open(path) as stream:
        for event, elem in iterparse(stream, events=("start", "end"), forbid_dtd=True):
            if event == "start" and elem.tag == ns + "row":
                if in_row:
                    raise ValueError("Nested row")
                row = int(elem.get("r", str(last_row + 1)))
                if row <= last_row:
                    raise ValueError("Unordered row")
                if row > XLSX_MAX_ROWS:
                    raise HTTPException(413, "Limite de lignes Excel depassee.")
                last_row = row
                max_row = row
                col = 0
                in_row = True
            elif event == "end" and elem.tag == ns + "c":
                if not in_row:
                    raise ValueError("Cell outside row")
                address = elem.get("r")
                if address:
                    r, c = coordinate_to_tuple(address)
                    if r != last_row or c <= col:
                        raise ValueError("Inconsistent cell coordinate")
                else:
                    c = col + 1
                if c > XLSX_MAX_COLS:
                    raise HTTPException(413, "Limite de colonnes Excel depassee.")
                col = c
                max_col = max(max_col, col)
                if max_row * max_col > XLSX_MAX_CELLS:
                    raise HTTPException(413, "Limite de cellules Excel depassee.")
                elem.clear()
            elif event == "end" and elem.tag == ns + "row":
                if not in_row:
                    raise ValueError("Unexpected row end")
                in_row = False
                elem.clear()
                if max_row * max_col > XLSX_MAX_CELLS:
                    raise HTTPException(413, "Limite de cellules Excel depassee.")
    return max_row, max_col


def read_workbook(data):
    from zipfile import ZipFile
    from openpyxl import load_workbook
    from openpyxl.worksheet._read_only import ReadOnlyWorksheet

    with ZipFile(BytesIO(data)) as z:
        entries = z.infolist()
        if len(entries) > 2000 or sum(i.file_size for i in entries) > 100 * 1024 * 1024:
            raise HTTPException(413, "Classeur decompresse trop volumineux.")
        if len({i.filename for i in entries}) != len(entries):
            raise ValueError("Duplicate ZIP entries")
        wb = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
        try:
            ws = wb.active
            if not isinstance(ws, ReadOnlyWorksheet):
                raise HTTPException(422, "Feuille active non tabulaire.")
            nrows, ncols = worksheet_extent(z, ws._worksheet_path)
            if not nrows or not ncols:
                raise HTTPException(422, "Feuille active vide.")
            ws.reset_dimensions()

            def val(x):
                if isinstance(x, datetime):
                    return x.date().isoformat() if x.time() == datetime.min.time() else x.isoformat()
                if isinstance(x, date):
                    return x.isoformat()
                return "" if x is None else str(x)

            rows = []
            size = 0
            for row in ws.iter_rows(min_row=1, max_row=nrows, min_col=1, max_col=ncols, values_only=True):
                out = [val(c) for c in row]
                size += sum(len(c.encode("utf-8")) for c in out)
                if size > XLSX_MAX_TEXT:
                    raise HTTPException(413, "Contenu texte Excel trop volumineux.")
                rows.append(out)
            while rows and not any(rows[-1]):
                rows.pop()
            if not rows:
                raise HTTPException(422, "Feuille active vide.")
            return {"sheet": ws.title, "rows": rows}
        finally:
            wb.close()
