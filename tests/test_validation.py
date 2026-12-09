"""Input validation on forms and imports."""
import io

import pytest

from app.models.course import Course
from app.models.room import Room
from app.models.schedule import ClassTimeSchedule
from app.models.teacher import Teacher
from app.models.timeslot import TimeSlot
from app.models.user import User
from tests.conftest import entry_form


@pytest.mark.parametrize('start,end,message', [
    ('9:00', '10:00', 'HH:MM'),
    ('25:00', '26:00', 'HH:MM'),
    ('aa:bb', '10:00', 'HH:MM'),
    ('10:00', '09:00', 'End time must be later'),
    ('10:00', '10:00', 'End time must be later'),
])
def test_timeslot_rejects_invalid_times(as_role, start, end, message):
    c = as_role('admin')
    resp = c.post('/timeslots/add', data={'day': 'Monday', 'start_time': start,
                                          'end_time': end, 'label': ''})
    assert resp.status_code == 200
    assert message in resp.get_data(as_text=True)
    assert TimeSlot.query.count() == 0


def test_timeslot_rejects_duplicates(as_role, data):
    c = as_role('admin')
    resp = c.post('/timeslots/add', data={'day': 'Monday', 'start_time': '09:00',
                                          'end_time': '10:00', 'label': ''})
    assert 'already exists' in resp.get_data(as_text=True)


def test_timeslot_accepts_valid_input(as_role):
    c = as_role('admin')
    resp = c.post('/timeslots/add', data={'day': 'Friday', 'start_time': '13:00',
                                          'end_time': '14:30', 'label': 'Afternoon'})
    assert resp.status_code == 302
    assert TimeSlot.query.one().label == 'Afternoon'


def test_schedule_rejects_unknown_ids(as_role, data):
    c = as_role('admin')
    form = entry_form(data)
    form['teacher_id'] = 99999
    resp = c.post('/schedules/add', data=form)
    assert resp.status_code == 200
    assert 'Not a valid choice' in resp.get_data(as_text=True)
    assert ClassTimeSchedule.query.count() == 0


def test_schedule_rejects_non_numeric_ids(as_role, data):
    c = as_role('admin')
    form = entry_form(data)
    form['room_id'] = 'abc'
    resp = c.post('/schedules/add', data=form)
    assert resp.status_code == 200
    assert ClassTimeSchedule.query.count() == 0


def test_new_user_requires_password(as_role):
    c = as_role('super_admin')
    resp = c.post('/users/add', data={'username': 'nopass', 'email': 'n@example.com',
                                      'role': 'teacher', 'is_active': 'y'})
    assert resp.status_code == 200
    assert 'password is required' in resp.get_data(as_text=True)
    assert User.query.filter_by(username='nopass').first() is None


def test_user_email_is_validated(as_role):
    c = as_role('super_admin')
    c.post('/users/add', data={'username': 'bademail', 'email': 'not-an-email',
                               'password': 'password-123', 'role': 'teacher'})
    assert User.query.filter_by(username='bademail').first() is None


def test_course_code_duplicate_on_edit_is_reported(as_role, data):
    c = as_role('admin')
    c2 = data['courses'][1]
    resp = c.post(f'/courses/{c2.id}/edit', data={'code': 'TST101', 'title': 'x',
                                                  'credit_hours': 3, 'course_type': 'theory',
                                                  'department_id': 0})
    assert resp.status_code == 200
    assert 'already exists' in resp.get_data(as_text=True)


def test_room_capacity_must_be_positive(as_role):
    c = as_role('admin')
    c.post('/rooms/add', data={'room_number': 'X1', 'floor': 'Ground', 'building': 'Main',
                               'capacity': 0, 'room_type': 'classroom'})
    assert Room.query.count() == 0


def test_teacher_cannot_link_an_account_twice(as_role, data, users):
    c = as_role('admin')
    resp = c.post('/teachers/add', data={'full_name': 'Dup Link', 'employee_code': 'T-9',
                                         'user_id': users['teacher'].id,  # already linked
                                         'designation': 'Lecturer', 'department_id': 0})
    assert resp.status_code == 200
    assert Teacher.query.filter_by(employee_code='T-9').first() is None


def _csv(text, name='data.csv'):
    return {'csv_file': (io.BytesIO(text.encode()), name)}


def test_import_teachers_reports_bad_rows(as_role, data):
    c = as_role('admin')
    body = ('full_name,employee_code,designation\n'
            'Valid Person,IMP-1,Lecturer\n'
            ',IMP-2,Lecturer\n'
            'Bad Title,IMP-3,Wizard\n'
            'Existing,T-1,Lecturer\n')
    resp = c.post('/data/import/teachers', data=_csv(body), content_type='multipart/form-data')
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert Teacher.query.filter_by(employee_code='IMP-1').one().user is None
    assert Teacher.query.filter(Teacher.employee_code.in_(['IMP-2', 'IMP-3'])).count() == 0
    assert 'Unknown designation' in html


def test_import_rooms_validates_capacity(as_role):
    c = as_role('admin')
    body = 'room_number,building,capacity,room_type\nZ1,Annex,abc,classroom\nZ2,Annex,30,lab\n'
    c.post('/data/import/rooms', data=_csv(body), content_type='multipart/form-data')
    assert [r.room_number for r in Room.query.all()] == ['Z2']


def test_import_rejects_non_csv(as_role):
    c = as_role('admin')
    resp = c.post('/data/import/rooms', data=_csv('x', name='rooms.xlsx'),
                  content_type='multipart/form-data', follow_redirects=True)
    assert 'Please upload a .csv file' in resp.get_data(as_text=True)


def test_csv_export_neutralises_formulas(as_role, data, db):
    data['teachers'][0].full_name = '=HYPERLINK("http://x")'
    db.session.add(ClassTimeSchedule(teacher=data['teachers'][0], course=data['courses'][0],
                                     room=data['rooms'][0], section=data['sections'][0],
                                     time_slot=data['slots']['mon_9_10']))
    db.session.commit()
    body = as_role('manager').get('/data/export/csv').get_data(as_text=True)
    assert "'=HYPERLINK" in body
