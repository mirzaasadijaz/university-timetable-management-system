"""Scheduling conflict detection.

Two timetable entries conflict when they share a teacher, a room or a section
(student group) and their time slots fall on the same day with overlapping
time ranges. Ranges are half-open, so 09:00-10:00 and 10:00-11:00 can be
booked back to back. Archived entries are ignored.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import or_

from app import db
from app.models.room import Room
from app.models.schedule import ClassTimeSchedule
from app.models.section import Section
from app.models.timeslot import TimeSlot

#: Conflict categories in the order they are shown to users.
KINDS = ('duplicate', 'teacher', 'room', 'section', 'time_slot')

KIND_LABELS = {
    'duplicate': 'Duplicate entry',
    'teacher':   'Teacher',
    'room':      'Room',
    'section':   'Class / section',
    'time_slot': 'Invalid time slot',
}

INACTIVE_STATUSES = ('archived',)


def _when(slot):
    return f'{slot.day} {slot.start_time}–{slot.end_time}'


def _overlap_phrase(a, b):
    if a.id == b.id:
        return f'in the same time slot ({_when(a)})'
    return f'at {_when(b)}, which overlaps {a.start_time}–{a.end_time}'


def _describe(entry):
    room = entry.room
    return (f'{entry.course.code} for section {entry.section.label} with {entry.teacher.full_name} '
            f'in room {room.room_number}{f" ({room.building})" if room.building else ""}')


@dataclass
class Conflict:
    """A conflict between two stored entries (``b`` is None for single-entry issues)."""
    kind: str
    a: ClassTimeSchedule
    b: Optional[ClassTimeSchedule]
    message: str

    @property
    def label(self):
        return KIND_LABELS.get(self.kind, self.kind.title())


@dataclass
class CheckResult:
    """Outcome of validating a proposed entry."""
    errors: dict = field(default_factory=dict)    # kind -> [messages]; blocks saving
    warnings: list = field(default_factory=list)  # advisory only

    def add(self, kind, message):
        self.errors.setdefault(kind, []).append(message)

    def __bool__(self):
        return bool(self.errors)


class ClashDetector:

    @staticmethod
    def _active_entries():
        return ClassTimeSchedule.query.filter(
            ClassTimeSchedule.status.notin_(INACTIVE_STATUSES))

    @staticmethod
    def validate(teacher_id, room_id, section_id, time_slot_id,
                 course_id=None, exclude_id=None):
        """Validate a proposed entry against every stored active entry.

        Returns a :class:`CheckResult`. ``result.errors`` maps a conflict kind
        to a list of human-readable reasons; it is empty when the entry can be
        saved.
        """
        result = CheckResult()
        slot = db.session.get(TimeSlot, time_slot_id) if time_slot_id else None
        room = db.session.get(Room, room_id) if room_id else None
        section = db.session.get(Section, section_id) if section_id else None

        if slot is None:
            result.add('time_slot', 'The selected time slot does not exist.')
            return result
        if not slot.is_valid_range:
            result.add('time_slot',
                       f'Time slot {_when(slot)} has an invalid time range: the start '
                       f'time must be earlier than the end time (24-hour HH:MM).')
            return result

        if room is not None:
            if not room.is_available:
                result.add('room', f'Room {room.room_number} is marked as unavailable.')
            if section is not None and section.strength and room.capacity \
                    and section.strength > room.capacity:
                result.warnings.append(
                    f'Room {room.room_number} seats {room.capacity}, but section '
                    f'{section.label} has {section.strength} students.')

        q = (ClashDetector._active_entries()
             .join(TimeSlot, ClassTimeSchedule.time_slot_id == TimeSlot.id)
             .filter(TimeSlot.day == slot.day)
             .filter(or_(ClassTimeSchedule.teacher_id == teacher_id,
                         ClassTimeSchedule.room_id == room_id,
                         ClassTimeSchedule.section_id == section_id)))
        if exclude_id:
            q = q.filter(ClassTimeSchedule.id != exclude_id)

        for e in q.order_by(TimeSlot.start_time).all():
            if not slot.overlaps(e.time_slot):
                continue
            where = _overlap_phrase(slot, e.time_slot)
            if (course_id and e.course_id == course_id and e.section_id == section_id
                    and e.time_slot_id == slot.id):
                result.add('duplicate',
                           f'This entry already exists: {e.course.code} for section '
                           f'{e.section.label} {where} (entry #{e.id}).')
                continue
            if e.teacher_id == teacher_id:
                result.add('teacher',
                           f'{e.teacher.full_name} is already teaching {e.course.code} '
                           f'(section {e.section.label}, room {e.room.room_number}) {where}.')
            if e.room_id == room_id:
                result.add('room',
                           f'Room {e.room.room_number} is already booked for {e.course.code} '
                           f'(section {e.section.label}, {e.teacher.full_name}) {where}.')
            if e.section_id == section_id:
                result.add('section',
                           f'Section {e.section.label} already has {e.course.code} '
                           f'with {e.teacher.full_name} {where}.')
        return result

    @staticmethod
    def check_all(teacher_id, room_id, section_id, time_slot_id,
                  exclude_id=None, course_id=None):
        """Backward-compatible wrapper: return only the blocking errors."""
        return ClashDetector.validate(teacher_id, room_id, section_id, time_slot_id,
                                      course_id=course_id, exclude_id=exclude_id).errors

    @staticmethod
    def get_all_clashes():
        """Scan the stored schedule and return conflicts grouped by kind."""
        entries = ClashDetector._active_entries().all()
        clashes = {k: [] for k in KINDS}

        by_day = defaultdict(list)
        for e in entries:
            if not e.time_slot.is_valid_range:
                clashes['time_slot'].append(Conflict(
                    'time_slot', e, None,
                    f'{_describe(e)} uses time slot {_when(e.time_slot)}, '
                    f'whose start time is not before its end time.'))
                continue
            by_day[e.time_slot.day].append(e)

        for day_entries in by_day.values():
            day_entries.sort(key=lambda x: (x.time_slot.start_minutes, x.id))
            for i, a in enumerate(day_entries):
                for b in day_entries[i + 1:]:
                    if b.time_slot.start_minutes >= a.time_slot.end_minutes:
                        break  # sorted by start: no later entry can overlap a
                    where = _overlap_phrase(a.time_slot, b.time_slot)
                    if (a.section_id == b.section_id and a.course_id == b.course_id
                            and a.time_slot_id == b.time_slot_id):
                        clashes['duplicate'].append(Conflict(
                            'duplicate', a, b,
                            f'{a.course.code} for section {a.section.label} is scheduled '
                            f'twice {where}.'))
                        continue
                    if a.teacher_id == b.teacher_id:
                        clashes['teacher'].append(Conflict(
                            'teacher', a, b,
                            f'{a.teacher.full_name} is booked for {a.course.code} and '
                            f'{b.course.code} {where}.'))
                    if a.room_id == b.room_id:
                        clashes['room'].append(Conflict(
                            'room', a, b,
                            f'Room {a.room.room_number} is booked for {a.course.code} and '
                            f'{b.course.code} {where}.'))
                    if a.section_id == b.section_id:
                        clashes['section'].append(Conflict(
                            'section', a, b,
                            f'Section {a.section.label} has {a.course.code} and '
                            f'{b.course.code} {where}.'))
        return clashes

    @staticmethod
    def count(clashes=None):
        clashes = clashes if clashes is not None else ClashDetector.get_all_clashes()
        return sum(len(v) for v in clashes.values())
