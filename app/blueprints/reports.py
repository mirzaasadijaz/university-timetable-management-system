"""Reports: teacher workload, PDF timetables, conflict report exports."""
import csv
import io

from flask import Blueprint, Response, abort, render_template, request
from flask_login import current_user, login_required

from app import db
from app.models.department import Department
from app.models.room import Room
from app.models.schedule import ClassTimeSchedule
from app.models.section import Section
from app.models.teacher import Teacher
from app.services.clash_detector import ClashDetector, KIND_LABELS, WEEK_DAYS
from app.services.export_service import _safe
from app.services.pdf_service import table_pdf, timetable_pdf
from app.services.workload import teacher_workloads
from app.utils.decorators import role_required

reports_bp = Blueprint('reports', __name__)


def _pdf_response(data, filename):
    return Response(data, mimetype='application/pdf', headers={
        'Content-Disposition': f'attachment; filename="{filename}"',
        'Cache-Control': 'no-store'})


def _csv_response(headers, rows, filename):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(headers)
    for row in rows:
        w.writerow([_safe(v) for v in row])
    return Response(buf.getvalue(), mimetype='text/csv',
                    headers={'Content-Disposition': f'attachment; filename="{filename}"'})


# ---------------------------------------------------------------- workload
def _workload_rows(department_id):
    return teacher_workloads(department_id)


@reports_bp.route('/workload')
@login_required
@role_required('super_admin', 'admin', 'manager')
def workload():
    dept = request.args.get('department_id', type=int)
    rows = _workload_rows(dept)
    departments = Department.query.order_by(Department.name).all()
    summary = {
        'over': sum(1 for r in rows if r.status == 'over'),
        'near': sum(1 for r in rows if r.status == 'near'),
        'no_cap': sum(1 for r in rows if r.status == 'no-cap'),
        'hours': round(sum(r.total_minutes for r in rows) / 60, 1),
    }
    scale = max([r.total_hours for r in rows] + [r.cap_hours or 0 for r in rows] + [1])
    return render_template('reports/workload.html', rows=rows, departments=departments,
                           sel_dept=dept, summary=summary, scale=scale)


WORKLOAD_HEADERS = ['Teacher', 'Employee code', 'Department', 'Classes', 'Published hours',
                    'Draft hours', 'Total hours', 'Cap (hours)', 'Load %', 'Status']


def _workload_table(rows):
    return [[r.teacher.full_name, r.teacher.employee_code,
             r.teacher.department.name if r.teacher.department else '',
             r.classes, f'{r.published_hours:g}', f'{r.draft_hours:g}', f'{r.total_hours:g}',
             r.cap_hours or '', f'{r.percent}%' if r.percent is not None else '',
             r.status_label] for r in rows]


@reports_bp.route('/workload.csv')
@login_required
@role_required('super_admin', 'admin', 'manager')
def workload_csv():
    rows = _workload_rows(request.args.get('department_id', type=int))
    return _csv_response(WORKLOAD_HEADERS, _workload_table(rows), 'teacher-workload.csv')


@reports_bp.route('/workload.pdf')
@login_required
@role_required('super_admin', 'admin', 'manager')
def workload_pdf():
    dept_id = request.args.get('department_id', type=int)
    rows = _workload_rows(dept_id)
    dept = db.session.get(Department, dept_id) if dept_id else None
    over = [i for i, r in enumerate(rows) if r.status == 'over']
    data = table_pdf('Teacher Workload Report',
                     f'{dept.name if dept else "All departments"} · hours per week from scheduled '
                     f'slot lengths (published + draft)',
                     WORKLOAD_HEADERS, _workload_table(rows),
                     col_widths=[22, 12, 22, 7, 10, 9, 9, 9, 8, 11], highlight_rows=over)
    return _pdf_response(data, 'teacher-workload.pdf')


# --------------------------------------------------------- timetable PDF
@reports_bp.route('/timetable.pdf')
@login_required
def timetable_pdf_view():
    """Printable weekly timetable of published entries, with the grid's filters."""
    semester = request.args.get('semester', type=int)
    section_id = request.args.get('section_id', type=int)
    teacher_id = request.args.get('teacher_id', type=int)
    room_id = request.args.get('room_id', type=int)

    if current_user.role == 'teacher':
        profile = Teacher.query.filter_by(user_id=current_user.id).first()
        if profile is None:
            abort(404)
        teacher_id, room_id = profile.id, None

    q = ClassTimeSchedule.query.filter(ClassTimeSchedule.status == 'published')
    parts, title = [], 'Weekly Timetable'
    show = {'show_teacher': True, 'show_section': True, 'show_room': True}
    if semester:
        q = q.join(Section, ClassTimeSchedule.section_id == Section.id).filter(Section.semester == semester)
        parts.append(f'Semester {semester}')
    if section_id:
        section = db.get_or_404(Section, section_id)
        q = q.filter(ClassTimeSchedule.section_id == section_id)
        title = f'Section Timetable: {section.label}'
        show['show_section'] = False
    if teacher_id:
        teacher = db.get_or_404(Teacher, teacher_id)
        q = q.filter(ClassTimeSchedule.teacher_id == teacher_id)
        if section_id:
            parts.append(f'Teacher: {teacher.full_name}')
        else:
            title = f'Teacher Timetable: {teacher.full_name}'
            show['show_teacher'] = False
    if room_id:
        room = db.get_or_404(Room, room_id)
        q = q.filter(ClassTimeSchedule.room_id == room_id)
        label = room.room_number + (f' ({room.building})' if room.building else '')
        if section_id or teacher_id:
            parts.append(f'Room {label}')
        else:
            title = f'Room Schedule: {label}'
            show['show_room'] = False
    entries = q.all()
    subtitle = ' · '.join(parts + ['Published classes only'])
    data = timetable_pdf(entries, list(WEEK_DAYS), title, subtitle, **show)
    slug = ''.join(ch if ch.isalnum() else '-' for ch in title.lower()).strip('-')
    while '--' in slug:
        slug = slug.replace('--', '-')
    return _pdf_response(data, f'{slug or "timetable"}.pdf')


# ------------------------------------------------------- conflict report
CLASH_HEADERS = ['Type', 'Conflict', 'Entry A', 'Entry B']


def _clash_rows():
    clashes = ClashDetector.get_all_clashes()
    rows = []
    for kind, items in clashes.items():
        for c in items:
            rows.append([KIND_LABELS.get(kind, kind), c.message,
                         f'#{c.a.id} ({c.a.status})', f'#{c.b.id} ({c.b.status})' if c.b else ''])
    return rows


@reports_bp.route('/clashes.csv')
@login_required
@role_required('super_admin', 'admin', 'manager')
def clashes_csv():
    return _csv_response(CLASH_HEADERS, _clash_rows(), 'conflict-report.csv')


@reports_bp.route('/clashes.pdf')
@login_required
@role_required('super_admin', 'admin', 'manager')
def clashes_pdf():
    rows = _clash_rows()
    data = table_pdf('Conflict Detection Report',
                     f'{len(rows)} conflict{"s" if len(rows) != 1 else ""} in draft and published entries',
                     CLASH_HEADERS, rows, col_widths=[14, 62, 12, 12])
    return _pdf_response(data, 'conflict-report.pdf')
