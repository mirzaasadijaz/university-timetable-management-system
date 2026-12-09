"""Bundled front-end assets, security headers and the new master-data fields."""
import os
import re

from app.models.section import Section
from app.models.teacher import Teacher

ROOT = os.path.dirname(os.path.dirname(__file__))


def test_no_external_assets_in_templates():
    for folder, _, files in os.walk(os.path.join(ROOT, 'app', 'templates')):
        for name in files:
            with open(os.path.join(folder, name), encoding='utf-8') as f:
                text = f.read()
            assert not re.search(r'(src|href)=[\'"]https?://', text), name


def test_bootstrap_is_served_locally(client):
    html = client.get('/login').get_data(as_text=True)
    for path in ('/static/vendor/bootstrap/css/bootstrap.min.css',
                 '/static/vendor/bootstrap-icons/bootstrap-icons.min.css',
                 '/static/vendor/bootstrap/js/bootstrap.bundle.min.js'):
        assert path in html
        resp = client.get(path)
        assert resp.status_code == 200 and len(resp.data) > 10_000
    assert client.get('/static/vendor/bootstrap-icons/fonts/bootstrap-icons.woff2').status_code == 200
    assert b'v5.3.2' in client.get('/static/vendor/bootstrap/css/bootstrap.min.css').data


def test_vendor_licenses_are_included():
    for lib in ('bootstrap', 'bootstrap-icons'):
        assert os.path.isfile(os.path.join(ROOT, 'app', 'static', 'vendor', lib, 'LICENSE'))


def test_content_security_policy(client):
    csp = client.get('/login').headers['Content-Security-Policy']
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert 'cdn.jsdelivr.net' not in csp


def test_teacher_form_saves_courses_and_cap(as_role, data, db):
    t = data['teachers'][1]
    c1, c2 = data['courses']
    resp = as_role('admin').post(f'/teachers/{t.id}/edit', data={
        'full_name': t.full_name, 'employee_code': t.employee_code, 'designation': 'Lecturer',
        'department_id': 0, 'user_id': 0, 'contact': '', 'max_hours_per_week': 14,
        'course_ids': [c1.id, c2.id]})
    assert resp.status_code == 302
    t = db.session.get(Teacher, t.id)
    assert t.max_hours_per_week == 14 and {c.code for c in t.courses} == {'TST101', 'TST201'}
    html = as_role('admin').get(f'/teachers/{t.id}/edit').get_data(as_text=True)
    assert 'Courses this teacher can teach' in html


def test_teacher_cap_is_validated(as_role, data):
    t = data['teachers'][1]
    resp = as_role('admin').post(f'/teachers/{t.id}/edit', data={
        'full_name': t.full_name, 'employee_code': t.employee_code, 'designation': 'Lecturer',
        'department_id': 0, 'user_id': 0, 'max_hours_per_week': 500})
    assert resp.status_code == 200


def test_section_form_saves_courses(as_role, data, db):
    c1 = data['courses'][0]
    resp = as_role('admin').post('/sections/add', data={
        'name': 'Z', 'program': 'BS Testing', 'semester': 2, 'strength': 20,
        'course_ids': [c1.id]})
    assert resp.status_code == 302
    s = Section.query.filter_by(name='Z').one()
    assert [c.code for c in s.courses] == ['TST101']
    resp = as_role('admin').post(f'/sections/{s.id}/edit', data={
        'name': 'Z', 'program': 'BS Testing', 'semester': 2, 'strength': 20})
    assert resp.status_code == 302
    assert db.session.get(Section, s.id).courses == []
