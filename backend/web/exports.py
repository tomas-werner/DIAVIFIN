"""Validation and office document downloads for the local reporting tools."""

from io import BytesIO
import re
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

router = APIRouter()


class Report(BaseModel):
    title: str
    rows: list[list[str | float | int | None]]
    note: str = ""


def protect_excel(value):
    # Preserve numeric values; untrusted strings must remain inert.
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "@", "-"))
    ):
        return "'" + value
    return value


def validate_report(report, fmt):
    import math

    if (
        not report.rows
        or not report.rows[0]
        or len(report.rows) > 5000
        or len(report.rows[0]) > 50
        or len(report.title) > 250
        or len(report.note) > 3000
    ):
        raise HTTPException(400, "Dimensions du rapport non prises en charge.")
    width = len(report.rows[0])
    if any(len(r) != width for r in report.rows):
        raise HTTPException(400, "Table non rectangulaire.")
    if width * len(report.rows) > 50_000:
        raise HTTPException(413, "Rapport trop volumineux.")
    if fmt == "docx" and (width > 12 or len(report.rows) > 1000):
        raise HTTPException(413, "Rapport Word trop volumineux. Utiliser Excel ou scinder le rapport.")
    if fmt == "pptx" and max(1, (len(report.rows) - 1 + 9) // 10) * max(1, (width - 1 + 4) // 5) > 100:
        raise HTTPException(413, "Rapport PowerPoint trop volumineux. Scinder le rapport.")
    # XML 1.0 legal character range: reject, rather than silently strip input.
    invalid = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
    total = 0
    for v in (report.title, report.note):
        if invalid.search(v):
            raise HTTPException(422, "Caractere non pris en charge dans le rapport.")
        total += len(v)
    for row in report.rows:
        for v in row:
            if isinstance(v, str):
                if invalid.search(v):
                    raise HTTPException(422, "Caractere non pris en charge dans le rapport.")
                if len(v) > 5000:
                    raise HTTPException(413, "Cellule du rapport trop longue.")
                total += len(v)
            elif v is not None:
                try:
                    valid = math.isfinite(v)
                except (ValueError, OverflowError, TypeError):
                    valid = False
                if not valid:
                    raise HTTPException(422, "Nombre non fini dans le rapport.")
            if total > 1_000_000:
                raise HTTPException(413, "Contenu texte du rapport trop volumineux.")


@router.post("/api/export/{fmt}")
def export(fmt: Literal["xlsx", "docx", "pptx"], report: Report):
    validate_report(report, fmt)
    buf = BytesIO()
    if fmt == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter

        wb = Workbook()
        ws = wb.active
        ws.title = "Analyse indicative"
        ws.append([protect_excel(report.title)])
        ws.append([protect_excel(report.note)])
        ws.append([])
        for r in report.rows:
            ws.append([protect_excel(v) for v in r])
        for c in ws[4]:
            c.fill = PatternFill("solid", fgColor="102B43")
            c.font = Font(color="FFFFFF", bold=True)
        ws.freeze_panes = "B5"
        ws.auto_filter.ref = f"A4:{get_column_letter(len(report.rows[0]))}{len(report.rows) + 3}"
        ws.column_dimensions["A"].width = 40
        for i in range(2, len(report.rows[0]) + 1):
            ws.column_dimensions[get_column_letter(i)].width = 20
        for row in ws.iter_rows(min_row=5):
            for c in row[1:]:
                if isinstance(c.value, (int, float)):
                    c.number_format = "#,##0.00;[Red]-#,##0.00"
        wb.save(buf)
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif fmt == "docx":
        from docx import Document
        from docx.shared import Inches, Pt, RGBColor

        doc = Document()
        doc.add_heading(report.title, 0)
        doc.add_paragraph(report.note)
        table = doc.add_table(rows=0, cols=len(report.rows[0]))
        table.style = "Light Shading Accent 1"
        for row in report.rows:
            cells = table.add_row().cells
            for c, v in zip(cells, row):
                c.text = "" if v is None else (f"{v:,.2f}" if isinstance(v, (int, float)) else str(v))
        doc.save(buf)
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        from pptx import Presentation
        from pptx.util import Inches, Pt
        from pptx.dml.color import RGBColor

        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        # Paginate rows and year columns so the table stays legible.
        width = len(report.rows[0])
        column_groups = [[0] + list(range(start, min(start + 5, width))) for start in range(1, width, 5)] or [[0]]
        for indices in column_groups:
            for offset in range(1, len(report.rows), 10) if len(report.rows) > 1 else [1]:
                segment = [report.rows[0]] + report.rows[offset : offset + 10]
                slide = prs.slides.add_slide(prs.slide_layouts[6])
                bg = slide.background.fill
                bg.solid()
                bg.fore_color.rgb = RGBColor(244, 247, 251)
                box = slide.shapes.add_textbox(Inches(0.5), Inches(0.35), Inches(12.3), Inches(0.8))
                p = box.text_frame.paragraphs[0]
                p.text = report.title
                p.font.size = Pt(25)
                p.font.bold = True
                p.font.color.rgb = RGBColor(16, 43, 67)
                t = slide.shapes.add_table(
                    len(segment),
                    len(indices),
                    Inches(0.5),
                    Inches(1.35),
                    Inches(12.3),
                    Inches(min(4.75, len(segment) * 0.43)),
                ).table
                t.columns[0].width = Inches(4.0)
                for j in range(1, len(indices)):
                    t.columns[j].width = Inches(8.3 / (len(indices) - 1))
                for r, row in enumerate(segment):
                    for j, col in enumerate(indices):
                        c = t.cell(r, j)
                        v = row[col]
                        c.text = "" if v is None else (f"{v:,.2f}" if isinstance(v, (int, float)) else str(v))
                        c.fill.solid()
                        c.fill.fore_color.rgb = (
                            RGBColor(16, 43, 67)
                            if r == 0
                            else RGBColor(255, 255, 255)
                            if r % 2
                            else RGBColor(235, 242, 247)
                        )
                        for p in c.text_frame.paragraphs:
                            p.font.size = Pt(12)
                            p.font.bold = r == 0
                            p.font.color.rgb = RGBColor(255, 255, 255) if r == 0 else RGBColor(16, 43, 67)
                b = slide.shapes.add_textbox(Inches(0.5), Inches(6.35), Inches(12.3), Inches(0.75))
                b.text_frame.word_wrap = True
                p = b.text_frame.paragraphs[0]
                p.text = report.note
                p.font.size = Pt(11)
        if not len(prs.slides):
            slide = prs.slides.add_slide(prs.slide_layouts[5])
            slide.shapes.title.text = report.title
        prs.save(buf)
        mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    buf.seek(0)
    return StreamingResponse(
        buf, media_type=mime, headers={"Content-Disposition": f'attachment; filename="DIAVIFIN_analyse.{fmt}"'}
    )
