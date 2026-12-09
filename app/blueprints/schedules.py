from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from flask_wtf import FlaskForm
import hashlib

from wtforms import (BooleanField, HiddenField, IntegerField, SelectField,
                     SelectMultipleField, SubmitField)
from wtforms.validators import DataRequired, NumberRange, Optional
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from app import db
from app.models.constraints import is_conflict_error
from app.models.schedule  import ClassTimeSchedule
from app.models.teacher   import Teacher
from app.models.course    import Course
from app.models.room      import Room
from app.models.timeslot  import TimeSlot, DAYS
from app.models.section   import Section
from app.services.clash_detector import ClashDetector, KIND_LABELS
from app.utils.decorators import role_required

schedules_bp = Blueprint('schedules', __name__)

UNASSIGNED = 'Unassigned'

class ScheduleForm(FlaskForm):
    teacher_id      = SelectField('Teacher',   coerce=int, validators=[DataRequired()])
    course_id       = SelectField('Course',    coerce=int, validators=[DataRequired()])

    # building / semester_filter / day only narrow the dependent dropdowns in
    # the browser; they are not stored, so their value is not validated.
    building        = SelectField('Building', validate_choice=False)
    room_id         = SelectField('Room',      coerce=int, validators=[DataRequired()])

    semester_filter = SelectField('Semester',  coerce=int, validate_choice=False, choices=[
        (1,'1st Sem'), (2,'2nd Sem'), (3,'3rd Sem'), (4,'4th Sem'),
        (5,'5th Sem'), (6,'6th Sem'), (7,'7th Sem'), (8,'8th Sem')
    ])
    section_id      = SelectField('Section',   coerce=int, validators=[DataRequired()])

    day             = SelectField('Day', validate_choice=False,
                                  choices=[(d, d) for d in DAYS[:6]])
    time_slot_id    = SelectField('Time Slot', coerce=int, validators=[DataRequired()])

    submit          = SubmitField('Check & Save')

    def __init__(self,*a,**kw):
        super().__init__(*a,**kw)
        self.teacher_id.choices  = [(t.id,t.full_name) for t in Teacher.query.order_by('full_name').all()]
        self.course_id.choices   = [(c.id,f'{c.code} – {c.title}') for c in Course.query.order_by('code').all()]

        rooms = Room.query.order_by(Room.building, Room.room_number).all()
        buildings = sorted({r.building or UNASSIGNED for r in rooms})
        self.building.choices = [(b, b) for b in buildings]

        self.room_id.choices = [
            (r.id, f"{r.building or UNASSIGNED}|{r.room_type} {r.room_number}"
                   f"{f' - {r.floor.title()} Floor' if r.floor else ''}"
                   f"{'' if r.is_available else ' (unavailable)'}")
            for r in rooms]

        self.section_id.choices  = [(s.id, f"{s.semester}|{s.program} - {s.name}") for s in Section.query.order_by('name').all()]

        slots = TimeSlot.query.all()
        slots.sort(key=lambda s: (DAYS.index(s.day) if s.day in DAYS else 99, s.start_time))
        self.time_slot_id.choices= [(s.id, f"{s.day}|{s.start_time} - {s.end_time}") for s in slots]


def _save_entry(form, entry=None):
    """Validate the form's entry against the schedule and save it.

    Returns (saved_entry_or_None, CheckResult).
    """
    result = ClashDetector.validate(
        teacher_id=form.teacher_id.data, room_id=form.room_id.data,
        section_id=form.section_id.data, time_slot_id=form.time_slot_id.data,
        course_id=form.course_id.data, exclude_id=entry.id if entry else None)
    if result:
        return None, result

    section = db.session.get(Section, form.section_id.data)
    if entry is None:
        entry = ClassTimeSchedule(created_by=current_user.id)
        db.session.add(entry)
    entry.teacher_id = form.teacher_id.data
    entry.course_id = form.course_id.data
    entry.room_id = form.room_id.data
    entry.time_slot_id = form.time_slot_id.data
    entry.section_id = form.section_id.data
    entry.semester_label = f"{section.semester} Semester"
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        if is_conflict_error(exc):
            # Another change was saved at the same moment; the database's own
            # safeguard refused this one.
            result.add('database', 'The database refused this change because it clashes with '
                                   'a published entry that was saved in the meantime. '
                                   'Reload and check again.')
        else:
            result.add('database', 'The entry could not be saved. Please try again.')
        return None, result
    except SQLAlchemyError:
        db.session.rollback()
        result.add('database', 'The entry could not be saved. Please try again.')
        return None, result
    return entry, result


@schedules_bp.route('/')
@login_required
@role_required('super_admin','admin','manager')
def list_schedules():
    from app.models.timeslot import DAYS 
    page = request.args.get('page', 1, type=int)
    
    semester_val = request.args.get('semester', type=int)
    tf = request.args.get('teacher_id', type=int)
    sf = request.args.get('section_id', type=int)
    
    day_val = request.args.get('day', type=str)
    time_val = request.args.get('time', type=str)  
    
    q = ClassTimeSchedule.query
    
    if semester_val:
        q = q.join(Section).filter(Section.semester == semester_val)
    if sf:
        q = q.filter(ClassTimeSchedule.section_id == sf)
    if tf:
        q = q.filter(ClassTimeSchedule.teacher_id == tf)
        
    if day_val or time_val:
        q = q.join(TimeSlot)
        if day_val:
            q = q.filter(TimeSlot.day == day_val)
        if time_val:
            all_s = TimeSlot.query.all()
            valid_slot_ids = [s.id for s in all_s if f"{s.start_time}-{s.end_time}" == time_val]
            q = q.filter(ClassTimeSchedule.time_slot_id.in_(valid_slot_ids))
            
    schedules = q.paginate(page=page, per_page=30)
    
    # SMART BACKEND FILTERING FOR DROPDOWNS
    # A. Semesters
    sem_q = db.session.query(Section.semester).distinct()
    if tf:
        sem_q = sem_q.join(ClassTimeSchedule, ClassTimeSchedule.section_id == Section.id)\
                     .filter(ClassTimeSchedule.teacher_id == tf)
    semesters = [s[0] for s in sem_q.order_by(Section.semester).all()]

    # B. Sections
    sec_q = Section.query
    if semester_val:
        sec_q = sec_q.filter(Section.semester == semester_val)
    if tf:
        sec_q = sec_q.join(ClassTimeSchedule).filter(ClassTimeSchedule.teacher_id == tf).distinct()
    sections = sec_q.order_by(Section.program, Section.name).all()

    # C. Teachers
    tea_q = Teacher.query
    if semester_val or sf:
        tea_q = tea_q.join(ClassTimeSchedule)
        if sf:
            tea_q = tea_q.filter(ClassTimeSchedule.section_id == sf)
        elif semester_val:
            tea_q = tea_q.join(Section, ClassTimeSchedule.section_id == Section.id)\
                         .filter(Section.semester == semester_val)
        tea_q = tea_q.distinct()
    teachers = tea_q.order_by(Teacher.full_name).all()

    days_list = DAYS[:6] # Mon - Sat
    
    all_slots = TimeSlot.query.order_by(TimeSlot.start_time).all()
    unique_times = []
    seen_t = set()
    for s in all_slots:
        tk = f"{s.start_time}-{s.end_time}"
        if tk not in seen_t:
            unique_times.append({'start_time': s.start_time, 'end_time': s.end_time, 'key': tk})
            seen_t.add(tk)

    return render_template('schedules/list.html',
        schedules=schedules, teachers=teachers, sections=sections, semesters=semesters,
        days_list=days_list, unique_times=unique_times, 
        tf=tf, sf=sf, semester_val=semester_val,
        day_val=day_val, time_val=time_val) 

@schedules_bp.route('/add', methods=['GET','POST'])
@login_required
@role_required('super_admin','admin')
def add_schedule():
    form = ScheduleForm()
    clashes, warnings = {}, []
    if form.validate_on_submit():
        saved, result = _save_entry(form)
        clashes, warnings = result.errors, result.warnings
        if saved:
            for w in warnings:
                flash(f'Warning: {w}', 'warning')
            flash('Schedule entry added successfully. No conflicts found.','success')
            return redirect(url_for('schedules.list_schedules'))
        flash('The entry was not saved because it conflicts with the existing schedule.', 'danger')
    elif request.method == 'POST':
        flash('Please correct the highlighted fields.', 'danger')
    return render_template('schedules/form.html', form=form, title='Add Schedule',
                           clashes=clashes, warnings=warnings, labels=KIND_LABELS)

@schedules_bp.route('/<int:id>/edit', methods=['GET','POST'])
@login_required
@role_required('super_admin','admin')
def edit_schedule(id):
    s = db.get_or_404(ClassTimeSchedule, id)
    form = ScheduleForm(obj=s)

    if request.method == 'GET':
        form.day.data = s.time_slot.day
        form.semester_filter.data = s.section.semester
        form.building.data = s.room.building or UNASSIGNED

    clashes, warnings = {}, []
    if form.validate_on_submit():
        saved, result = _save_entry(form, entry=s)
        clashes, warnings = result.errors, result.warnings
        if saved:
            for w in warnings:
                flash(f'Warning: {w}', 'warning')
            flash('Schedule updated. No conflicts found.','success')
            return redirect(url_for('schedules.list_schedules'))
        db.session.rollback()  # discard any pending changes to s
        flash('The changes were not saved because they conflict with the existing schedule.', 'danger')
    elif request.method == 'POST':
        flash('Please correct the highlighted fields.', 'danger')
    return render_template('schedules/form.html', form=form, title='Edit Schedule',
                           clashes=clashes, warnings=warnings, labels=KIND_LABELS,
                           entry_id=s.id)

@schedules_bp.route('/<int:id>/delete', methods=['POST'])
@login_required
@role_required('super_admin','admin')
def delete_schedule(id):
    s = db.get_or_404(ClassTimeSchedule, id)
    db.session.delete(s); db.session.commit()
    flash('Entry deleted.','info')
    return redirect(url_for('schedules.list_schedules'))

@schedules_bp.route('/<int:id>/publish', methods=['POST'])
@login_required
@role_required('super_admin','admin')
def publish_schedule(id):
    s = db.get_or_404(ClassTimeSchedule, id)
    result = ClashDetector.validate(s.teacher_id, s.room_id, s.section_id,
                                    s.time_slot_id, course_id=s.course_id, exclude_id=s.id)
    if result:
        reasons = ' '.join(m for msgs in result.errors.values() for m in msgs)
        flash(f'Entry not published: it conflicts with the schedule. {reasons}', 'danger')
        return redirect(url_for('schedules.list_schedules'))
    s.status = 'published'
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        if not is_conflict_error(exc):
            raise
        flash('Entry not published: the database refused it because it clashes with '
              'another published entry.', 'danger')
        return redirect(url_for('schedules.list_schedules'))
    flash('Entry published.','success')
    return redirect(url_for('schedules.list_schedules'))

@schedules_bp.route('/timetable')
@login_required
def timetable_grid():
    """Visual weekly timetable grid."""
    from app.models.timeslot import DAYS
    
    semester_val = request.args.get('semester', type=int)
    section_id   = request.args.get('section_id', type=int)
    teacher_id   = request.args.get('teacher_id', type=int)
    room_id      = request.args.get('room_id', type=int)

    time_filter  = request.args.get('time_filter', type=str) 
    
    logged_in_teacher = None
    no_profile = False
    if current_user.role == 'teacher':
        # Teachers only ever see their own timetable.
        room_id = None
        logged_in_teacher = Teacher.query.filter_by(user_id=current_user.id).first()
        if logged_in_teacher:
            teacher_id = logged_in_teacher.id
        else:
            no_profile = True
            teacher_id = -1  # matches nothing

    q = ClassTimeSchedule.query.filter(ClassTimeSchedule.status == 'published')
    if room_id:
        q = q.filter(ClassTimeSchedule.room_id == room_id)
    
    if semester_val: 
        q = q.join(Section).filter(Section.semester == semester_val)
    if section_id: 
        q = q.filter(ClassTimeSchedule.section_id == section_id)
    if teacher_id: 
        q = q.filter(ClassTimeSchedule.teacher_id == teacher_id)
    
    slots = TimeSlot.query.order_by(TimeSlot.start_time).all()
    days  = DAYS[:6]   # Mon–Sat
    
    all_time_periods = []
    seen_times = set()
    for slot in slots:
        time_key = f"{slot.start_time}-{slot.end_time}"
        if time_key not in seen_times:
            all_time_periods.append({
                'start_time': slot.start_time, 
                'end_time': slot.end_time, 
                'key': time_key
            })
            seen_times.add(time_key)

    if time_filter:
        valid_slot_ids = [s.id for s in slots if f"{s.start_time}-{s.end_time}" == time_filter]
        q = q.filter(ClassTimeSchedule.time_slot_id.in_(valid_slot_ids))
        unique_time_periods = [tp for tp in all_time_periods if tp['key'] == time_filter]
    else:
        unique_time_periods = all_time_periods

    entries = q.all()

    grid = {day: {tp['key']: [] for tp in unique_time_periods} for day in days}
    
    for e in entries:
        if e.time_slot and e.time_slot.day in grid:
            time_key = f"{e.time_slot.start_time}-{e.time_slot.end_time}"
            if time_key in grid[e.time_slot.day]:
                grid[e.time_slot.day][time_key].append(e)
                
    sem_q = db.session.query(Section.semester).distinct()
    if teacher_id:
        sem_q = sem_q.join(ClassTimeSchedule, ClassTimeSchedule.section_id == Section.id)\
                     .filter(ClassTimeSchedule.teacher_id == teacher_id, ClassTimeSchedule.status == 'published')
    semesters = [s[0] for s in sem_q.order_by(Section.semester).all()]

    sec_q = Section.query
    if semester_val:
        sec_q = sec_q.filter(Section.semester == semester_val)
    if teacher_id:
        sec_q = sec_q.join(ClassTimeSchedule).filter(
            ClassTimeSchedule.teacher_id == teacher_id, 
            ClassTimeSchedule.status == 'published'
        ).distinct()
    sections = sec_q.order_by(Section.program, Section.name).all()

    tea_q = Teacher.query
    if current_user.role == 'teacher' and logged_in_teacher:
        tea_q = tea_q.filter(Teacher.id == logged_in_teacher.id)
    else:
        if semester_val or section_id:
            tea_q = tea_q.join(ClassTimeSchedule).filter(ClassTimeSchedule.status == 'published')
            if section_id:
                tea_q = tea_q.filter(ClassTimeSchedule.section_id == section_id)
            elif semester_val:
                tea_q = tea_q.join(Section, ClassTimeSchedule.section_id == Section.id)\
                             .filter(Section.semester == semester_val)
            tea_q = tea_q.distinct()
            
    teachers = tea_q.order_by(Teacher.full_name).all()
    rooms = (Room.query.order_by(Room.building, Room.room_number).all()
             if current_user.is_manager_or_above else [])
    draft_count = (ClassTimeSchedule.query.filter(ClassTimeSchedule.status == 'draft').count()
                   if current_user.is_manager_or_above else 0)

    return render_template('schedules/timetable.html',
        rooms=rooms, sel_room=room_id, no_profile=no_profile,
        entry_count=len(entries), draft_count=draft_count,
        grid=grid, days=days, unique_time_periods=unique_time_periods, 
        all_time_periods=all_time_periods, slots=slots, 
        sections=sections, teachers=teachers, semesters=semesters,
        sel_section=section_id, sel_teacher=teacher_id if teacher_id != -1 else None, sel_semester=semester_val,
        sel_time=time_filter) 


# ---------------------------------------------------------------------------
# Automatic timetable generation
# ---------------------------------------------------------------------------

class GenerateForm(FlaskForm):
    section_ids    = SelectMultipleField('Sections', coerce=int)
    replace_drafts = BooleanField('Replace existing draft entries of these sections')
    seed           = IntegerField('Variation', default=0,
                                  validators=[Optional(), NumberRange(0, 1_000_000)])
    fingerprint    = HiddenField()

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.section_ids.choices = [
            (s.id, f'{s.label} ({len(s.courses)} course{"s" if len(s.courses) != 1 else ""})')
            for s in Section.query.order_by(Section.program, Section.semester, Section.name)]


def _fingerprint(plan):
    raw = '|'.join(f'{p.section.id}:{p.course.id}:{p.teacher.id}:{p.room.id}:{p.slot.id}'
                   for p in plan.placements) + f'#{sorted(plan.replaced_drafts)}'
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


@schedules_bp.route('/generate', methods=['GET', 'POST'])
@login_required
@role_required('super_admin', 'admin')
def generate():
    from app.services.timetable_generator import TimetableGenerator

    form = GenerateForm()
    if request.method == 'GET':
        form.section_ids.data = [s.id for s in Section.query if s.courses]
    plan = None
    if form.validate_on_submit():
        action = request.form.get('action', 'preview')
        if action == 'variation':
            form.seed.data = (form.seed.data or 0) + 1
        gen = TimetableGenerator(section_ids=form.section_ids.data or None,
                                 replace_drafts=form.replace_drafts.data,
                                 seed=form.seed.data or 0)
        plan = gen.generate()
        fp = _fingerprint(plan)
        if action == 'apply':
            if not plan.placements:
                flash('There is nothing to save.', 'info')
            elif form.fingerprint.data != fp:
                flash('The schedule changed since the preview, so the plan below was worked out '
                      'again. Review it and save again.', 'warning')
            else:
                created, problems = TimetableGenerator.apply(plan, user_id=current_user.id)
                if problems:
                    flash('Nothing was saved: ' + ' '.join(problems[:5]), 'danger')
                else:
                    msg = f'{len(created)} draft entries created.'
                    if plan.replaced_drafts:
                        msg += f' {len(plan.replaced_drafts)} earlier drafts were replaced.'
                    flash(msg + ' Review them, then publish.', 'success')
                    return redirect(url_for('schedules.list_schedules'))
        form.fingerprint.data = fp
    elif request.method == 'POST':
        flash('Please correct the highlighted fields.', 'danger')
    return render_template('schedules/generate.html', form=form, plan=plan)


@schedules_bp.route('/publish-drafts', methods=['POST'])
@login_required
@role_required('super_admin', 'admin')
def publish_drafts():
    """Publish every draft that does not conflict with the schedule."""
    published, skipped = 0, []
    drafts = ClassTimeSchedule.query.filter_by(status='draft').order_by(ClassTimeSchedule.id).all()
    for e in drafts:
        result = ClashDetector.validate(e.teacher_id, e.room_id, e.section_id, e.time_slot_id,
                                        course_id=e.course_id, exclude_id=e.id)
        if result:
            skipped.append(e.id)
            continue
        e.status = 'published'
        try:
            db.session.commit()
        except IntegrityError as exc:
            db.session.rollback()
            if not is_conflict_error(exc):
                raise
            skipped.append(e.id)
            continue
        published += 1
    if published:
        flash(f'{published} draft entries published.', 'success')
    if skipped:
        flash(f'{len(skipped)} drafts were not published because they conflict with the '
              f'schedule (entries {", ".join(f"#{i}" for i in skipped[:10])}'
              f'{"…" if len(skipped) > 10 else ""}). See the conflict report.', 'warning')
    if not drafts:
        flash('There are no draft entries.', 'info')
    return redirect(url_for('schedules.list_schedules'))
