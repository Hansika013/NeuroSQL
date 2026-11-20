import csv
import io
import json
from typing import Any, List

# reportlab raises rather than overflowing once a table is wider than the page,
# so wide results are trimmed with a note instead of failing the download.
PDF_MAX_COLUMNS = 12
PDF_MAX_ROWS = 2000
PDF_MAX_CELL_CHARS = 60


def _cell(value: Any) -> str:
    return '' if value is None else str(value)


def export_csv(columns: List[str], rows: List[List[Any]]) -> bytes:
    output = io.StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow(columns)
    writer.writerows([[_cell(v) for v in row] for row in rows])
    # utf-8-sig so Excel opens non-ASCII data correctly instead of showing mojibake.
    return output.getvalue().encode('utf-8-sig')


def export_json(columns: List[str], rows: List[List[Any]]) -> bytes:
    data = [dict(zip(columns, row)) for row in rows]
    return json.dumps(data, indent=2, default=str, ensure_ascii=False).encode('utf-8')


def export_excel(columns: List[str], rows: List[List[Any]]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Query Results"
    ws.append([_cell(c) for c in columns])

    header_fill = PatternFill('solid', fgColor='6366F1')
    for cell in ws[1]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = header_fill
        cell.alignment = Alignment(vertical='center')

    for row in rows:
        ws.append([_cell(v) for v in row])

    for index, column in enumerate(columns, start=1):
        longest = len(_cell(column))
        for row in rows[:200]:
            if index <= len(row):
                longest = max(longest, len(_cell(row[index - 1])))
        ws.column_dimensions[ws.cell(row=1, column=index).column_letter].width = \
            min(max(longest + 2, 10), 60)

    ws.freeze_panes = 'A2'
    output = io.BytesIO()
    wb.save(output)
    return output.getvalue()


def export_pdf(columns: List[str], rows: List[List[Any]],
               title: str = "Query Results") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)
    from xml.sax.saxutils import escape

    styles = getSampleStyleSheet()
    cell_style = ParagraphStyle('cell', parent=styles['BodyText'], fontSize=7,
                                leading=9)
    head_style = ParagraphStyle('head', parent=styles['BodyText'], fontSize=7.5,
                                leading=9, textColor=colors.white,
                                fontName='Helvetica-Bold')

    shown_columns = columns[:PDF_MAX_COLUMNS]
    shown_rows = rows[:PDF_MAX_ROWS]

    def para(value, style):
        text = _cell(value)
        if len(text) > PDF_MAX_CELL_CHARS:
            text = text[:PDF_MAX_CELL_CHARS - 1] + '…'
        return Paragraph(escape(text), style)

    output = io.BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(A4),
                            leftMargin=24, rightMargin=24,
                            topMargin=24, bottomMargin=24)
    elements = [Paragraph(escape(title), styles['Title']), Spacer(1, 10)]

    notes = []
    if len(columns) > PDF_MAX_COLUMNS:
        notes.append(f'showing the first {PDF_MAX_COLUMNS} of {len(columns)} columns')
    if len(rows) > PDF_MAX_ROWS:
        notes.append(f'showing the first {PDF_MAX_ROWS} of {len(rows)} rows')
    if notes:
        elements.append(Paragraph(f'({"; ".join(notes)})', styles['Italic']))
        elements.append(Spacer(1, 8))

    table_data = [[para(c, head_style) for c in shown_columns]]
    table_data += [[para(v, cell_style) for v in row[:PDF_MAX_COLUMNS]]
                   for row in shown_rows]

    available = doc.width
    col_width = available / max(len(shown_columns), 1)
    table = Table(table_data, repeatRows=1,
                  colWidths=[col_width] * len(shown_columns))
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#6366f1')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1),
         [colors.white, colors.HexColor('#f4f5fb')]),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#dfe3ec')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
    ]))
    elements.append(table)
    doc.build(elements)
    return output.getvalue()
