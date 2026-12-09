"""Automatic timetable generation.

Input
-----
* each **section** and the courses it takes (``Section.courses``);
* for each course, the **teachers** allowed to teach it (``Teacher.courses``);
* the **rooms** and **time slots** already in the database;
* everything already scheduled (drafts and published entries are kept and
  treated as fixed; archived entries are ignored).

What a course needs per week
----------------------------
Weekly contact time is ``credit_hours x 60`` minutes for theory and seminar
courses and ``credit_hours x 180`` minutes for labs (one lab credit = a three
hour session). Time already scheduled for that section and course counts
towards it, so running the generator again only fills gaps. Sessions are added
until the weekly time is reached (within ``TOLERANCE_MINUTES``).

Hard rules (never broken)
-------------------------
* no teacher, room or section is double-booked, including overlapping slots
  of different lengths (same half-open overlap rule as ``ClashDetector``);
* rooms must be marked available and seat the whole section;
* lab courses go in rooms of type ``lab``; other courses never use labs;
* a section has a given course at most once per day;
* a teacher's ``max_hours_per_week`` cap is respected when set;
* a section keeps the teacher it already has for a course, otherwise one of
  the course's assigned teachers is chosen (least loaded first);
* only Monday-Saturday slots with a valid time range are used.

Preferences (used to choose between valid options)
--------------------------------------------------
Theory sessions of at most two hours, slots whose length fits the remaining
time, days on which the section and the
teacher have the least teaching (spreads the week), the smallest room that
fits, then earlier days and times.

Method
------
A greedy constructive search that places the most constrained requirement
first, repeated with deterministic random tie-breaking (``attempts``, seeded)
and keeping the best result. It is not guaranteed to find a complete timetable
when one exists, so anything it cannot place is reported with the reason;
nothing is ever forced into a clash. Generated entries are saved as
**drafts** for review and publishing.
"""
import random
import time
from collections import defaultdict
from dataclasses import dataclass, field

from app import db
from app.models.course import Course
from app.models.room import Room
from app.models.schedule import ClassTimeSchedule
from app.models.section import Section
from app.models.teacher import Teacher
from app.models.timeslot import TimeSlot, DAYS
from app.services.clash_detector import ClashDetector, WEEK_DAYS
from app.services.occupancy import Occupancy, INACTIVE_STATUSES

LAB_MINUTES_PER_CREDIT = 180
THEORY_MINUTES_PER_CREDIT = 60
#: A requirement counts as met when no more than this many minutes are missing
#: (e.g. 2 credit hours = 120 minutes with 90-minute periods: one period less
#: 30 minutes short is accepted rather than adding a whole extra period).
TOLERANCE_MINUTES = 30
#: Theory sessions longer than this are only used when nothing shorter fits.
LONG_THEORY_SESSION = 120


def required_minutes(course):
    per = LAB_MINUTES_PER_CREDIT if course.course_type == 'lab' else THEORY_MINUTES_PER_CREDIT
    return max(0, (course.credit_hours or 0)) * per


@dataclass
class Placement:
    section: Section
    course: Course
    teacher: Teacher
    room: Room
    slot: TimeSlot

    def as_dict(self):
        return {'section': self.section.label, 'course': self.course.code,
                'teacher': self.teacher.full_name, 'room': self.room.room_number,
                'slot': self.slot.display}


@dataclass
class Shortfall:
    section: Section
    course: Course
    missing_minutes: int
    reason: str


@dataclass
class Plan:
    placements: list = field(default_factory=list)
    shortfalls: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    requirements: int = 0
    satisfied_already: int = 0
    replaced_drafts: list = field(default_factory=list)  # entry ids removed on apply
    attempts_used: int = 0
    seed: int = 0

    @property
    def complete(self):
        return not self.shortfalls

    @property
    def placed_minutes(self):
        return sum(p.slot.duration_minutes for p in self.placements)


@dataclass
class _Req:
    section: Section
    course: Course
    remaining: int
    teachers: list            # candidate teachers, preferred first
    fixed_teacher: bool
    days_used: set
    rooms: list = field(default_factory=list)  # suitable rooms, smallest first


class _Slot:
    """Plain copy of a TimeSlot with times pre-parsed (the search reads them a lot)."""
    __slots__ = ('obj', 'id', 'day', 'day_index', 'start_minutes', 'end_minutes',
                 'duration_minutes')

    def __init__(self, slot):
        self.obj, self.id, self.day = slot, slot.id, slot.day
        self.day_index = DAYS.index(slot.day)
        self.start_minutes, self.end_minutes = slot.start_minutes, slot.end_minutes
        self.duration_minutes = self.end_minutes - self.start_minutes


def _week_slots():
    slots = [s for s in TimeSlot.query.all() if s.is_valid_range and s.day in WEEK_DAYS]
    slots.sort(key=lambda s: (DAYS.index(s.day), s.start_time, s.end_time))
    return slots


def _room_ok(room, course, section):  # noqa: D401 - simple predicate
    if not room.is_available:
        return False
    if course.course_type == 'lab':
        if room.room_type != 'lab':
            return False
    elif room.room_type == 'lab':
        return False
    return not (section.strength and room.capacity and room.capacity < section.strength)


class TimetableGenerator:

    def __init__(self, section_ids=None, replace_drafts=False, seed=0, attempts=25,
                 time_budget=15.0):
        self.section_ids = [int(i) for i in section_ids] if section_ids else None
        self.replace_drafts = replace_drafts
        self.seed = int(seed)
        self.attempts = max(1, int(attempts))
        # Extra attempts stop once this many seconds have been spent.
        self.time_budget = time_budget

    # ------------------------------------------------------------------ setup
    def _sections(self):
        q = Section.query
        if self.section_ids:
            q = q.filter(Section.id.in_(self.section_ids))
        return q.order_by(Section.program, Section.semester, Section.name).all()

    def _draft_ids_to_replace(self, sections):
        if not self.replace_drafts or not sections:
            return []
        return [e.id for e in ClassTimeSchedule.query.filter(
            ClassTimeSchedule.section_id.in_([s.id for s in sections]),
            ClassTimeSchedule.status == 'draft')]

    def _build(self, plan):
        sections = self._sections()
        plan.replaced_drafts = self._draft_ids_to_replace(sections)
        skip = set(plan.replaced_drafts)
        active = [e for e in ClassTimeSchedule.query.filter(
            ClassTimeSchedule.status.notin_(INACTIVE_STATUSES)) if e.id not in skip]

        scheduled = defaultdict(int)          # (section, course) -> minutes
        days_used = defaultdict(set)          # (section, course) -> {day}
        current_teacher = {}                  # (section, course) -> teacher
        teacher_minutes = defaultdict(int)
        for e in active:
            key = (e.section_id, e.course_id)
            scheduled[key] += e.time_slot.duration_minutes
            days_used[key].add(e.time_slot.day)
            current_teacher.setdefault(key, e.teacher)
            teacher_minutes[e.teacher_id] += e.time_slot.duration_minutes

        reqs = []
        for section in sections:
            if not section.courses:
                plan.notes.append(f'Section {section.label} has no courses assigned; '
                                  f'add them on the section page.')
                continue
            for course in sorted(section.courses, key=lambda c: c.code):
                need = required_minutes(course)
                plan.requirements += 1
                key = (section.id, course.id)
                remaining = need - scheduled[key]
                if remaining <= TOLERANCE_MINUTES:
                    plan.satisfied_already += 1
                    continue
                if key in current_teacher:
                    teachers, fixed = [current_teacher[key]], True
                else:
                    teachers = sorted(course.teachers.all(),
                                      key=lambda t: (teacher_minutes[t.id], t.full_name))
                    fixed = False
                if not teachers:
                    plan.shortfalls.append(Shortfall(
                        section, course, remaining,
                        f'No teacher is assigned to {course.code}. Tick the course on a '
                        f"teacher's page."))
                    continue
                reqs.append(_Req(section, course, remaining, teachers, fixed,
                                 set(days_used[key])))
        return reqs, skip

    # ------------------------------------------------------------- searching
    def _options(self, req, occ, slots, teacher_load, caps, rng, jitter, first_only=False):
        """Valid (score, slot, teacher, room) choices for one more session."""
        out = []
        sid = req.section.id
        rooms = req.rooms
        if not rooms:
            return out
        is_lab = req.course.course_type == 'lab'
        for slot in slots:
            if slot.day in req.days_used or not occ.is_free('section', sid, slot):
                continue
            room = next((r for r in rooms if occ.is_free('room', r.id, slot)), None)
            if room is None:
                continue
            dur = slot.duration_minutes
            for t_rank, teacher in enumerate(req.teachers):
                cap = caps.get(teacher.id)
                if cap and teacher_load[teacher.id] + dur > cap:
                    continue
                if not occ.is_free('teacher', teacher.id, slot):
                    continue
                if first_only:
                    return [None]
                fit = (req.remaining - dur) if dur <= req.remaining else (dur - req.remaining) * 2
                score = (not is_lab and dur > LONG_THEORY_SESSION, fit,
                         occ.minutes_on_day('section', sid, slot.day),
                         occ.minutes_on_day('teacher', teacher.id, slot.day),
                         t_rank,
                         rng.random() if jitter else 0,
                         slot.day_index, slot.start_minutes)
                out.append((score, slot, teacher, room))
                break  # first (preferred) free teacher for this slot is enough
        return out

    def _count(self, req, occ, slots, teacher_load, caps):
        """Number of slots where one more session could go (for ordering)."""
        n = 0
        for slot in slots:
            if slot.day in req.days_used or not occ.is_free('section', req.section.id, slot):
                continue
            if not any(occ.is_free('room', r.id, slot) for r in req.rooms):
                continue
            dur = slot.duration_minutes
            if any(not (caps.get(t.id) and teacher_load[t.id] + dur > caps[t.id])
                   and occ.is_free('teacher', t.id, slot) for t in req.teachers):
                n += 1
        return n

    def _failure_reason(self, req, slots, teacher_load, caps):
        if not req.rooms:
            kind = 'lab' if req.course.course_type == 'lab' else 'non-lab'
            return f'No available {kind} room seats {req.section.strength} students.'
        if all(caps.get(t.id) and teacher_load[t.id] >= caps[t.id] - 30 for t in req.teachers):
            return 'Every teacher for this course has reached their weekly hour cap.'
        if not ({s.day for s in slots} - req.days_used):
            return 'The course already meets on every teaching day.'
        return ('No time slot left where the section, a teacher for this course and a '
                'suitable room are all free.')

    def _attempt(self, reqs, occ_factory, slots, base_teacher_load, caps, rng, jitter):
        occ = occ_factory()
        teacher_load = defaultdict(int, base_teacher_load)
        state = [_Req(r.section, r.course, r.remaining, list(r.teachers), r.fixed_teacher,
                      set(r.days_used), r.rooms) for r in reqs]
        if jitter:
            for r in state:
                if not r.fixed_teacher:
                    rng.shuffle(r.teachers)
                    r.teachers.sort(key=lambda t: teacher_load[t.id] // 90)
        placements, failed = [], []
        counts = {id(r): self._count(r, occ, slots, teacher_load, caps) for r in state}
        ties = {id(r): (rng.random() if jitter else i) for i, r in enumerate(state)}
        pending = list(state)
        while pending:
            # Most constrained requirement first (fewest places left).
            req = min(pending, key=lambda r: (counts[id(r)], ties[id(r)]))
            opts = self._options(req, occ, slots, teacher_load, caps, rng, jitter)
            if not opts:
                failed.append((req, self._failure_reason(req, slots, teacher_load, caps)))
                pending.remove(req)
                continue
            _, slot, teacher, room = min(opts, key=lambda o: o[0])
            occ.add(teacher.id, room.id, req.section.id, slot)
            teacher_load[teacher.id] += slot.duration_minutes
            req.days_used.add(slot.day)
            req.remaining -= slot.duration_minutes
            if not req.fixed_teacher:
                # Keep one teacher per section and course.
                req.teachers, req.fixed_teacher = [teacher], True
            placements.append(Placement(req.section, req.course, teacher, room, slot.obj))
            if req.remaining <= TOLERANCE_MINUTES:
                pending.remove(req)
            # Refresh the counts of requirements sharing the section or a teacher.
            for r in pending:
                if r.section.id == req.section.id or any(t.id == teacher.id for t in r.teachers):
                    counts[id(r)] = self._count(r, occ, slots, teacher_load, caps)
        return placements, failed

    def generate(self):
        plan = Plan(seed=self.seed)
        reqs, skip = self._build(plan)
        slots = [_Slot(s) for s in _week_slots()]
        rooms = Room.query.order_by(Room.capacity, Room.building, Room.room_number).all()
        for r in reqs:
            r.rooms = [room for room in rooms if _room_ok(room, r.course, r.section)]
        caps = {t.id: t.max_hours_per_week * 60
                for t in Teacher.query.filter(Teacher.max_hours_per_week.isnot(None))
                if t.max_hours_per_week}
        if not slots:
            plan.notes.append('There are no Monday-Saturday time slots to schedule into.')
        base_teacher_load = defaultdict(int)
        for e in ClassTimeSchedule.query.filter(ClassTimeSchedule.status.notin_(INACTIVE_STATUSES)):
            if e.id not in skip:
                base_teacher_load[e.teacher_id] += e.time_slot.duration_minutes

        def occ_factory():
            return Occupancy.from_db(exclude_ids=skip)

        best = None
        started = time.monotonic()
        for i in range(self.attempts if reqs else 1):
            rng = random.Random(self.seed * 7919 + i)
            placements, failed = self._attempt(reqs, occ_factory, slots, base_teacher_load,
                                               caps, rng, jitter=i > 0)
            missing = sum(max(0, r.remaining) for r, _ in failed)
            key = (missing, len(failed), len(placements))
            plan.attempts_used = i + 1
            if best is None or key < best[0]:
                best = (key, placements, failed)
            if not failed or time.monotonic() - started > self.time_budget:
                break

        if best:
            _, placements, failed = best
            plan.placements = placements
            plan.shortfalls += [Shortfall(r.section, r.course, max(0, r.remaining), reason)
                                for r, reason in failed]
        return plan

    # --------------------------------------------------------------- saving
    @staticmethod
    def apply(plan, user_id=None):
        """Save the plan's placements as draft entries in one transaction.

        Every placement is re-validated against the database first; if the
        schedule changed since the preview and anything now clashes, nothing
        is saved and the problems are returned.
        """
        if plan.replaced_drafts:
            ClassTimeSchedule.query.filter(
                ClassTimeSchedule.id.in_(plan.replaced_drafts),
                ClassTimeSchedule.status == 'draft').delete(synchronize_session=False)
            db.session.flush()
        created, problems = [], []
        for p in plan.placements:
            result = ClashDetector.validate(p.teacher.id, p.room.id, p.section.id, p.slot.id,
                                            course_id=p.course.id)
            if result:
                problems += [m for msgs in result.errors.values() for m in msgs]
                continue
            e = ClassTimeSchedule(teacher_id=p.teacher.id, course_id=p.course.id,
                                  room_id=p.room.id, section_id=p.section.id,
                                  time_slot_id=p.slot.id, status='draft',
                                  semester_label=f'{p.section.semester} Semester',
                                  created_by=user_id)
            db.session.add(e)
            db.session.flush()  # later placements are validated against this one
            created.append(e)
        if problems:
            db.session.rollback()
            return [], problems
        db.session.commit()
        return created, []
