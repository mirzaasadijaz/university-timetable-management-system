"""In-memory view of who and what is busy when.

Used by the conflict suggestions and by the timetable generator, which need to
test many candidate (slot, room) combinations without a query per candidate.
"""
from collections import defaultdict

from app.models.schedule import ClassTimeSchedule
from app.models.timeslot import intervals_overlap

INACTIVE_STATUSES = ('archived',)


class Occupancy:
    def __init__(self):
        # (kind, id) -> {day: [(start, end), ...]}
        self._busy = defaultdict(lambda: defaultdict(list))

    @classmethod
    def from_db(cls, exclude_id=None, exclude_ids=()):
        occ = cls()
        q = ClassTimeSchedule.query.filter(ClassTimeSchedule.status.notin_(INACTIVE_STATUSES))
        skip = set(exclude_ids or ())
        if exclude_id:
            skip.add(exclude_id)
        for e in q.all():
            if e.id in skip or not e.time_slot.is_valid_range:
                continue
            occ.add(e.teacher_id, e.room_id, e.section_id, e.time_slot)
        return occ

    def add(self, teacher_id, room_id, section_id, slot):
        span = (slot.start_minutes, slot.end_minutes)
        for key in (('teacher', teacher_id), ('room', room_id), ('section', section_id)):
            self._busy[key][slot.day].append(span)

    def is_free(self, kind, id_, slot):
        for s, e in self._busy.get((kind, id_), {}).get(slot.day, ()):
            if intervals_overlap(s, e, slot.start_minutes, slot.end_minutes):
                return False
        return True

    def all_free(self, slot, teacher_id=None, room_id=None, section_id=None):
        return ((teacher_id is None or self.is_free('teacher', teacher_id, slot)) and
                (room_id is None or self.is_free('room', room_id, slot)) and
                (section_id is None or self.is_free('section', section_id, slot)))

    def minutes_on_day(self, kind, id_, day):
        return sum(e - s for s, e in self._busy.get((kind, id_), {}).get(day, ()))

    def total_minutes(self, kind, id_):
        return sum(e - s for spans in self._busy.get((kind, id_), {}).values() for s, e in spans)
