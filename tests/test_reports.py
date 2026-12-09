"""Workload report, PDF exports and conflict report exports."""
import csv
import io

from app.models.schedule import ClassTimeSchedule
from app.services.workload import teacher_workloads, workload_for


def _add(db, data, teacher=0, slot='mon_9_10', status='published', room=0, section=0, course=0):
    e = ClassTimeSchedule(teacher=data['teachers'][teacher], course=data['courses'][course],
                          room=data['rooms'][room], section=data['sections'][section],
                          time_slot=data['slots'][slot], status=status)
    db.session.add(e); db.session.commit()
    return e


# ---------------------------------------------------------------- workload
def test_workload_counts_slot_lengths(db, data):
    _add(db, data, slot='mon_8_12')                       # 4 h published
    _add(db, data, slot='tue_9_10', status='draft')       # 1 h draft
    _add(db, data, slot='mon_8_12', status='archived', room=1, section=1)  # ignored
    w = workload_for(data['teachers'][0])
    assert (w.published_hours, w.draft_hours, w.total_hours, w.classes) == (4, 1, 5, 2)
    assert data['teachers'][0].get_weekly_hours() == 5


def test_workload_status(db, data):
    t = data['teachers'][0]
    t.max_hours_per_week = 4
    db.session.commit()
    _add(db, data, slot='mon_8_12')
    assert workload_for(t).status == 'near' and workload_for(t).percent == 100
    _add(db, data, slot='tue_9_10')
    assert workload_for(t).status == 'over'
    t.max_hours_per_week = 20
    assert workload_for(t).status == 'ok'
    assert workload_for(data['teachers'][1]).status == 'no-cap'


def test_workload_department_filter(db, data):
    assert len(teacher_workloads()) == 2
    assert len(teacher_workloads(department_id=data['dept'].id)) == 2
    assert teacher_workloads(department_id=9999) == []


def test_workload_page(as_role, db, data):
    data['teachers'][0].max_hours_per_week = 2
    db.session.commit()
    _add(db, data, slot='mon_8_12')
    html = as_role('manager').get('/reports/workload').get_data(as_text=True)
    assert 'Teacher One' in html and 'Over cap' in html and '200% of cap' in html


def test_workload_csv_and_pdf(as_role, db, data):
    _add(db, data, slot='mon_8_12')
    c = as_role('manager')
    resp = c.get('/reports/workload.csv')
    rows = list(csv.reader(io.StringIO(resp.get_data(as_text=True))))
    assert rows[0][0] == 'Teacher' and rows[1][0] == 'Teacher One' and rows[1][6] == '4'
    resp = c.get('/reports/workload.pdf')
    assert resp.mimetype == 'application/pdf' and resp.data.startswith(b'%PDF')


# ------------------------------------------------------------ timetable PDF
def _pdf_text(data):
    from pypdf import PdfReader
    return ' '.join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages)


def test_section_timetable_pdf(as_role, db, data):
    _add(db, data)
    _add(db, data, slot='tue_9_10', status='draft', room=1)
    resp = as_role('manager').get(f'/reports/timetable.pdf?section_id={data["sections"][0].id}')
    assert resp.status_code == 200 and resp.mimetype == 'application/pdf'
    assert 'section-timetable' in resp.headers['Content-Disposition']
    text = _pdf_text(resp.data)
    assert 'Section Timetable' in text and 'TST101' in text and 'Monday' in text
    assert 'R2' not in text  # the draft is not printed


def test_teacher_pdf_is_limited_to_own_timetable(as_role, db, data):
    _add(db, data)
    _add(db, data, teacher=1, room=1, section=1, course=1)
    resp = as_role('teacher').get(f'/reports/timetable.pdf?teacher_id={data["teachers"][1].id}')
    text = _pdf_text(resp.data)
    assert 'Teacher One' in text and 'TST201' not in text


def test_room_pdf_and_empty_pdf(as_role, db, data):
    _add(db, data)
    c = as_role('admin')
    text = _pdf_text(c.get(f'/reports/timetable.pdf?room_id={data["rooms"][0].id}').data)
    assert 'Room Schedule' in text
    text = _pdf_text(c.get(f'/reports/timetable.pdf?room_id={data["rooms"][1].id}').data)
    assert 'No published classes' in text
    assert c.get('/reports/timetable.pdf?section_id=999').status_code == 404


def test_grid_has_pdf_link_with_filters(as_role, data):
    html = as_role('manager').get(f'/schedules/timetable?section_id={data["sections"][0].id}').get_data(as_text=True)
    assert f'/reports/timetable.pdf?section_id={data["sections"][0].id}' in html


# --------------------------------------------------------- conflict exports
def test_clash_exports(as_role, db, data):
    _add(db, data, status='draft')
    _add(db, data, status='draft', teacher=1, section=1, course=1, slot='mon_930_1030')
    c = as_role('manager')
    rows = list(csv.reader(io.StringIO(c.get('/reports/clashes.csv').get_data(as_text=True))))
    assert rows[0] == ['Type', 'Conflict', 'Entry A', 'Entry B']
    assert rows[1][0] == 'Room'
    text = _pdf_text(c.get('/reports/clashes.pdf').data)
    assert 'Conflict Detection Report' in text and '1 conflict' in text


def test_teacher_dashboard_shows_published_only_and_load(as_role, db, data):
    data['teachers'][0].max_hours_per_week = 10
    db.session.commit()
    _add(db, data)
    _add(db, data, slot='tue_9_10', status='draft', course=1)
    html = as_role('teacher').get('/dashboard').get_data(as_text=True)
    assert 'TST101' in html and 'TST201' not in html
    assert '1 hours published of a 10-hour cap' in html
