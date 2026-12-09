"""JSON endpoints used by the browser (SRS F-CDE-04 real-time clash check)."""
from flask import Blueprint, jsonify, request
from flask_login import login_required

from app import db
from app.models.schedule import ClassTimeSchedule
from app.services.clash_detector import ClashDetector, KIND_LABELS
from app.utils.decorators import role_required

api_bp = Blueprint('api', __name__)

FIELDS = ('teacher_id', 'course_id', 'room_id', 'section_id', 'time_slot_id')


def _int(value):
    if isinstance(value, bool):
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


@api_bp.route('/check-clash', methods=['POST'])
@login_required
@role_required('super_admin', 'admin')
def check_clash():
    """Validate a proposed entry without saving it.

    Body (JSON or form): teacher_id, course_id, room_id, section_id,
    time_slot_id and optionally entry_id (the entry being edited).
    The CSRF token is sent in the ``X-CSRFToken`` header.
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        payload = request.form.to_dict()
    values = {f: _int(payload.get(f)) for f in FIELDS}
    missing = [f for f, v in values.items() if v is None]
    if missing:
        return jsonify({'ok': False, 'complete': False, 'missing': missing,
                        'message': 'Choose a teacher, course, section, room and time slot to check.'}), 400

    exclude_id = _int(payload.get('entry_id'))
    if exclude_id and db.session.get(ClassTimeSchedule, exclude_id) is None:
        return jsonify({'ok': False, 'message': 'Unknown entry.'}), 404

    result = ClashDetector.validate(values['teacher_id'], values['room_id'], values['section_id'],
                                    values['time_slot_id'], course_id=values['course_id'],
                                    exclude_id=exclude_id)
    errors = [{'kind': kind, 'label': KIND_LABELS.get(kind, kind.title()), 'message': m}
              for kind, msgs in result.errors.items() for m in msgs]
    body = {'ok': not errors, 'complete': True, 'errors': errors, 'warnings': result.warnings}
    if errors:
        body['suggestions'] = ClashDetector.suggest(
            values['teacher_id'], values['room_id'], values['section_id'],
            values['time_slot_id'], course_id=values['course_id'], exclude_id=exclude_id)
    return jsonify(body)
