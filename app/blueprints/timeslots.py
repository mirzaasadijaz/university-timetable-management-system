from flask import Blueprint, render_template, redirect, url_for, flash
from flask_login import login_required
from flask_wtf import FlaskForm
from wtforms import StringField, SelectField, SubmitField
from wtforms.validators import DataRequired, Length, Optional, Regexp, ValidationError
from sqlalchemy.exc import IntegrityError
from app import db
from app.models.constraints import is_conflict_error
from app.models.timeslot  import TimeSlot, DAYS, parse_hhmm
from app.services.clash_detector import ClashDetector
from app.utils.decorators import role_required

timeslots_bp = Blueprint('timeslots', __name__)

HHMM = Regexp(r'^([01]\d|2[0-3]):[0-5]\d$', message='Use 24-hour HH:MM format, e.g. 09:30.')


class SlotForm(FlaskForm):
    day        = SelectField('Day', choices=[(d,d) for d in DAYS])
    start_time = StringField('Start (HH:MM)', validators=[DataRequired(), Length(5,5), HHMM])
    end_time   = StringField('End   (HH:MM)', validators=[DataRequired(), Length(5,5), HHMM])
    label      = StringField('Label', validators=[Optional(), Length(max=50)])
    submit     = SubmitField('Save')

    def validate_end_time(self, field):
        start, end = parse_hhmm(self.start_time.data), parse_hhmm(field.data)
        if start is not None and end is not None and end <= start:
            raise ValidationError('End time must be later than the start time.')


def _duplicate(form, exclude_id=None):
    q = TimeSlot.query.filter_by(day=form.day.data, start_time=form.start_time.data,
                                 end_time=form.end_time.data)
    if exclude_id:
        q = q.filter(TimeSlot.id != exclude_id)
    return q.first() is not None


@timeslots_bp.route('/')
@login_required
def list_slots():
    slots = TimeSlot.query.all()
    slots.sort(key=lambda s: (DAYS.index(s.day) if s.day in DAYS else 99, s.start_time))
    return render_template('timeslots/list.html', slots=slots)


@timeslots_bp.route('/add', methods=['GET','POST'])
@login_required
@role_required('super_admin','admin')
def add_slot():
    form = SlotForm()
    if form.validate_on_submit():
        if _duplicate(form):
            flash('That time slot already exists.', 'danger')
        else:
            s = TimeSlot(day=form.day.data, start_time=form.start_time.data,
                         end_time=form.end_time.data, label=form.label.data or None)
            db.session.add(s); db.session.commit()
            flash('Time slot added.','success')
            return redirect(url_for('timeslots.list_slots'))
    return render_template('timeslots/form.html',form=form,title='Add Time Slot')


@timeslots_bp.route('/<int:id>/edit', methods=['GET','POST'])
@login_required
@role_required('super_admin','admin')
def edit_slot(id):
    s = db.get_or_404(TimeSlot, id)
    form = SlotForm(obj=s)
    if form.validate_on_submit():
        if _duplicate(form, exclude_id=s.id):
            flash('That time slot already exists.', 'danger')
            return render_template('timeslots/form.html',form=form,title='Edit Slot')
        old = (s.day, s.start_time, s.end_time)
        s.day=form.day.data; s.start_time=form.start_time.data
        s.end_time=form.end_time.data; s.label=form.label.data or None
        try:
            db.session.flush()
        except IntegrityError as exc:
            db.session.rollback()
            if not is_conflict_error(exc):
                raise
            flash(f'Slot not changed from {old[0]} {old[1]}–{old[2]}: published entries '
                  f'would overlap at the new time.', 'danger')
            return render_template('timeslots/form.html',form=form,title='Edit Slot')
        # Moving a slot that is in use must not create new conflicts.
        problems = []
        for e in s.schedule_entries:
            result = ClashDetector.validate(e.teacher_id, e.room_id, e.section_id, s.id,
                                            course_id=e.course_id, exclude_id=e.id)
            problems += [m for msgs in result.errors.values() for m in msgs]
        if problems:
            db.session.rollback()
            flash(f'Slot not changed from {old[0]} {old[1]}–{old[2]}: the new time would '
                  f'create conflicts. ' + ' '.join(problems[:5]), 'danger')
            return render_template('timeslots/form.html',form=form,title='Edit Slot')
        db.session.commit(); flash('Slot updated.','success')
        return redirect(url_for('timeslots.list_slots'))
    return render_template('timeslots/form.html',form=form,title='Edit Slot')


@timeslots_bp.route('/<int:id>/delete', methods=['POST'])
@login_required
@role_required('super_admin')
def delete_slot(id):
    s = db.get_or_404(TimeSlot, id)
    if s.schedule_entries:
        flash('Cannot delete: slot used in schedule.','danger')
        return redirect(url_for('timeslots.list_slots'))
    db.session.delete(s); db.session.commit()
    flash('Slot deleted.','info')
    return redirect(url_for('timeslots.list_slots'))
