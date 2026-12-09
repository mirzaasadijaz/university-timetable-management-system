"""PDF documents (SRS F-IE-03 / F-DSH-08 timetable, F-CDE-08 clash report,
teacher workload report). Built with ReportLab, so no browser or system
libraries are needed."""
import io
from datetime import datetime, timezone

from flask import current_app
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)
from xml.sax.saxutils import escape

HEADER_BG = colors.HexColor('#1F3864')
GRID = colors.HexColor('#9AA5B1')
CELL_BG = colors.HexColor('#EAF1FB')

_styles = getSampleStyleSheet()
TITLE = ParagraphStyle('ctms-title', parent=_styles['Title'], fontSize=16, spaceAfter=2)
SUBTITLE = ParagraphStyle('ctms-sub', parent=_styles['Normal'], fontSize=9.5,
                          textColor=colors.HexColor('#444444'), alignment=TA_CENTER)
HEAD = ParagraphStyle('ctms-head', parent=_styles['Normal'], fontSize=8.5,
                      textColor=colors.white, fontName='Helvetica-Bold', alignment=TA_CENTER)
CELL = ParagraphStyle('ctms-cell', parent=_styles['Normal'], fontSize=7.2, leading=8.6)
SMALL = ParagraphStyle('ctms-small', parent=_styles['Normal'], fontSize=8, leading=10)


def _p(text, style=CELL):
    return Paragraph(escape(str(text)).replace('\n', '<br/>'), style)


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont('Helvetica', 7.5)
    canvas.setFillColor(colors.HexColor('#666666'))
    stamp = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    canvas.drawString(12 * mm, 8 * mm, f'Generated {stamp} by the Class Timetable Management System')
    canvas.drawRightString(doc.pagesize[0] - 12 * mm, 8 * mm, f'Page {doc.page}')
    canvas.restoreState()


def _document(buf, title):
    return SimpleDocTemplate(buf, pagesize=landscape(A4), title=title,
                             author=current_app.config.get('INSTITUTION_NAME', ''),
                             leftMargin=12 * mm, rightMargin=12 * mm,
                             topMargin=12 * mm, bottomMargin=14 * mm)


def _heading(title, subtitle):
    inst = current_app.config.get('INSTITUTION_NAME') or 'University Timetable'
    return [_p(inst, SUBTITLE), _p(title, TITLE), _p(subtitle, SUBTITLE), Spacer(1, 4 * mm)]


def timetable_pdf(entries, days, title, subtitle, show_teacher=True, show_section=True,
                  show_room=True):
    """Weekly grid: one column per day, one row per distinct time period."""
    periods = sorted({(e.time_slot.start_time, e.time_slot.end_time) for e in entries})
    grid = {(d, p): [] for d in days for p in periods}
    for e in entries:
        key = (e.time_slot.day, (e.time_slot.start_time, e.time_slot.end_time))
        if key in grid:
            grid[key].append(e)

    rows = [[_p('Time', HEAD)] + [_p(d, HEAD) for d in days]]
    for period in periods:
        row = [_p(f'{period[0]}\n{period[1]}', ParagraphStyle('t', parent=CELL, fontName='Helvetica-Bold'))]
        for d in days:
            parts = []
            for e in sorted(grid[(d, period)], key=lambda x: x.course.code):
                lines = [f'<b>{escape(e.course.code)}</b> {escape(e.course.title)}']
                if show_section:
                    lines.append(escape(e.section.label))
                if show_teacher:
                    lines.append(escape(e.teacher.full_name))
                if show_room:
                    room = e.room.room_number + (f' ({e.room.building})' if e.room.building else '')
                    lines.append('Room ' + escape(room))
                parts.append('<br/>'.join(lines))
            row.append(Paragraph('<br/><br/>'.join(parts), CELL) if parts else '')
        rows.append(row)

    buf = io.BytesIO()
    doc = _document(buf, title)
    story = _heading(title, subtitle)
    if not periods:
        story.append(_p('No published classes match this selection.', SMALL))
    else:
        width = doc.width
        time_w = 20 * mm
        col_w = (width - time_w) / max(1, len(days))
        table = Table(rows, colWidths=[time_w] + [col_w] * len(days), repeatRows=1)
        style = [
            ('BACKGROUND', (0, 0), (-1, 0), HEADER_BG),
            ('GRID', (0, 0), (-1, -1), 0.5, GRID),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('BACKGROUND', (0, 1), (0, -1), colors.HexColor('#F3F5F8')),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ]
        for r, period in enumerate(periods, start=1):
            for c, d in enumerate(days, start=1):
                if grid[(d, period)]:
                    style.append(('BACKGROUND', (c, r), (c, r), CELL_BG))
        table.setStyle(TableStyle(style))
        story.append(table)
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()


def table_pdf(title, subtitle, headers, rows, col_widths=None, highlight_rows=()):
    """Simple tabular report."""
    buf = io.BytesIO()
    doc = _document(buf, title)
    story = _heading(title, subtitle)
    if not rows:
        story.append(_p('Nothing to report.', SMALL))
    else:
        data = [[_p(h, HEAD) for h in headers]] + [[_p(v) for v in row] for row in rows]
        widths = None
        if col_widths:
            total = sum(col_widths)
            widths = [doc.width * w / total for w in col_widths]
        table = Table(data, colWidths=widths, repeatRows=1)
        style = [
            ('BACKGROUND', (0, 0), (-1, 0), HEADER_BG),
            ('GRID', (0, 0), (-1, -1), 0.5, GRID),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F6F8FB')]),
        ]
        for i in highlight_rows:
            style.append(('BACKGROUND', (0, i + 1), (-1, i + 1), colors.HexColor('#FBE3E4')))
        table.setStyle(TableStyle(style))
        story.append(table)
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()
