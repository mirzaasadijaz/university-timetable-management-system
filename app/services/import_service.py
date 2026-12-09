"""CSV import for teachers and rooms.

Each row is validated before it is added; invalid rows are reported and
skipped, valid rows are committed together at the end.
"""
import csv
import io

from sqlalchemy.exc import SQLAlchemyError

from app import db
from app.models.teacher import Teacher
from app.models.room import Room

DESIGNATIONS = ('Lecturer', 'Senior Lecturer', 'Assistant Professor',
                'Associate Professor', 'Professor')
ROOM_TYPES = ('classroom', 'lab', 'seminar', 'auditorium')
MAX_ROWS = 2000


class ImportError_(ValueError):
    """Raised when the uploaded file cannot be read at all."""


def _read(file):
    raw = file.stream.read()
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        raise ImportError_('The file is not valid UTF-8 text.') from exc
    return csv.DictReader(io.StringIO(text))


def _clean(row, key, default=''):
    value = row.get(key)
    return value.strip() if isinstance(value, str) and value.strip() else default


def _commit(results, imported):
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        results.append({'row': '-', 'status': 'error',
                        'msg': 'Database error: nothing was imported.'})
        return results, 0
    return results, imported


def import_teachers(file):
    results = []; imported = 0; seen = set()
    for i, row in enumerate(_read(file), 2):
        if i - 1 > MAX_ROWS:
            results.append({'row': i, 'status': 'error', 'msg': f'Stopped after {MAX_ROWS} rows.'})
            break
        name, code = _clean(row, 'full_name'), _clean(row, 'employee_code')
        designation = _clean(row, 'designation', 'Lecturer')
        if not name or not code:
            results.append({'row':i,'status':'error','msg':'Missing full_name/employee_code'}); continue
        if len(name) > 120 or len(code) > 20:
            results.append({'row':i,'status':'error','msg':'full_name or employee_code is too long'}); continue
        if designation not in DESIGNATIONS:
            results.append({'row':i,'status':'error','msg':f'Unknown designation "{designation}"'}); continue
        if code in seen or Teacher.query.filter_by(employee_code=code).first():
            results.append({'row':i,'status':'skipped','msg':f'Code {code} exists'}); continue
        seen.add(code)
        db.session.add(Teacher(full_name=name, employee_code=code, designation=designation))
        imported += 1
        results.append({'row':i,'status':'ok','msg':name})
    return _commit(results, imported)


def import_rooms(file):
    results = []; imported = 0; seen = set()
    for i, row in enumerate(_read(file), 2):
        if i - 1 > MAX_ROWS:
            results.append({'row': i, 'status': 'error', 'msg': f'Stopped after {MAX_ROWS} rows.'})
            break
        number, building = _clean(row, 'room_number'), _clean(row, 'building')
        room_type = _clean(row, 'room_type', 'classroom').lower()
        if not number or not building:
            results.append({'row':i,'status':'error','msg':'Missing room_number/building'}); continue
        try:
            capacity = int(_clean(row, 'capacity', '40'))
        except ValueError:
            results.append({'row':i,'status':'error','msg':'capacity must be a whole number'}); continue
        if not 1 <= capacity <= 2000:
            results.append({'row':i,'status':'error','msg':'capacity must be between 1 and 2000'}); continue
        if room_type not in ROOM_TYPES:
            results.append({'row':i,'status':'error','msg':f'Unknown room_type "{room_type}"'}); continue
        key = (number, building)
        if key in seen or Room.query.filter_by(room_number=number, building=building).first():
            results.append({'row':i,'status':'skipped','msg':f'Room {number} ({building}) exists'}); continue
        seen.add(key)
        db.session.add(Room(room_number=number, building=building, capacity=capacity,
                            room_type=room_type))
        imported += 1
        results.append({'row':i,'status':'ok','msg':number})
    return _commit(results, imported)
