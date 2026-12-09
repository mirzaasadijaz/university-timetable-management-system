"""Teacher workload (SRS F-TCH-08 / dashboard teacher load report).

Hours come from the length of each scheduled slot, so a three-hour lab counts
three hours. Archived entries are ignored.
"""
from collections import defaultdict
from dataclasses import dataclass

from app.models.schedule import ClassTimeSchedule
from app.models.teacher import Teacher

NEAR_CAP_RATIO = 0.9


@dataclass
class Workload:
    teacher: Teacher
    published_minutes: int
    draft_minutes: int
    classes: int
    cap_hours: int | None

    @property
    def total_minutes(self):
        return self.published_minutes + self.draft_minutes

    @property
    def published_hours(self):
        return round(self.published_minutes / 60, 2)

    @property
    def draft_hours(self):
        return round(self.draft_minutes / 60, 2)

    @property
    def total_hours(self):
        return round(self.total_minutes / 60, 2)

    @property
    def percent(self):
        if not self.cap_hours:
            return None
        return round(100 * self.total_minutes / (self.cap_hours * 60))

    @property
    def status(self):
        """'over', 'near', 'ok', or 'no-cap'."""
        if not self.cap_hours:
            return 'no-cap'
        if self.total_minutes > self.cap_hours * 60:
            return 'over'
        if self.total_minutes >= NEAR_CAP_RATIO * self.cap_hours * 60:
            return 'near'
        return 'ok'

    @property
    def status_label(self):
        return {'over': 'Over cap', 'near': 'Near cap', 'ok': 'Within cap',
                'no-cap': 'No cap set'}[self.status]


def teacher_workloads(department_id=None):
    q = Teacher.query
    if department_id:
        q = q.filter(Teacher.department_id == department_id)
    teachers = q.order_by(Teacher.full_name).all()
    ids = [t.id for t in teachers]
    pub, draft, count = defaultdict(int), defaultdict(int), defaultdict(int)
    if ids:
        entries = ClassTimeSchedule.query.filter(ClassTimeSchedule.teacher_id.in_(ids),
                                                 ClassTimeSchedule.status != 'archived')
        for e in entries:
            minutes = e.time_slot.duration_minutes
            (pub if e.status == 'published' else draft)[e.teacher_id] += minutes
            count[e.teacher_id] += 1
    return [Workload(t, pub[t.id], draft[t.id], count[t.id], t.max_hours_per_week)
            for t in teachers]


def workload_for(teacher):
    """Workload of a single teacher (None if no teacher)."""
    if teacher is None:
        return None
    pub = draft = count = 0
    for e in teacher.active_entries():
        if e.status == 'published':
            pub += e.time_slot.duration_minutes
        else:
            draft += e.time_slot.duration_minutes
        count += 1
    return Workload(teacher, pub, draft, count, teacher.max_hours_per_week)
