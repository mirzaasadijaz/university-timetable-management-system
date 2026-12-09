from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required
from flask_wtf import FlaskForm
from wtforms import IntegerField, SelectField, SelectMultipleField, StringField, SubmitField
from wtforms.validators import DataRequired, Length, NumberRange, Optional
from app import db
from app.models.teacher    import Teacher
from app.models.department import Department
from app.models.user       import User
from app.models.course     import Course
from app.utils.decorators  import role_required

teachers_bp = Blueprint('teachers', __name__)

class TeacherForm(FlaskForm):
    full_name     = StringField('Full Name', validators=[DataRequired(), Length(max=120)])
    employee_code = StringField('Employee Code', validators=[DataRequired(), Length(max=20)])
    
    # Optional link to a login account with the "teacher" role.
    user_id       = SelectField('Linked User Account', coerce=int,
                                description='Only teacher accounts not linked to another teacher are listed.')
    
    designation   = SelectField('Designation', choices=[
        ('Lecturer','Lecturer'),('Senior Lecturer','Senior Lecturer'),
        ('Assistant Professor','Assistant Professor'),
        ('Associate Professor','Associate Professor'),('Professor','Professor')])
    department_id = SelectField('Department', coerce=int)
    contact       = StringField('Contact', validators=[Optional(), Length(max=20)])
    max_hours_per_week = IntegerField('Max teaching hours per week',
                                      validators=[Optional(), NumberRange(1, 60)],
                                      description='Leave empty for no cap. Used by the workload '
                                                  'report and timetable generation.')
    course_ids    = SelectMultipleField('Courses this teacher can teach', coerce=int,
                                        description='Hold Ctrl (Cmd on Mac) to pick several.')
    submit        = SubmitField('Save')
    
    def __init__(self, *a, teacher=None, **kw):
        super().__init__(*a,**kw)
        self.course_ids.choices = [(c.id, f'{c.code} – {c.title}')
                                   for c in Course.query.order_by(Course.code)]
        self.department_id.choices = [(0,'-- None --')] + [
            (d.id,d.name) for d in Department.query.order_by('name').all()]

        linked = db.session.query(Teacher.user_id).filter(Teacher.user_id.isnot(None))
        if teacher is not None:
            linked = linked.filter(Teacher.id != teacher.id)
        users = (User.query.filter(User.role == 'teacher', User.id.notin_(linked))
                 .order_by(User.username).all())
        self.user_id.choices = [(0, '-- No login account --')] + [(u.id, u.username) for u in users]

@teachers_bp.route('/')
@login_required
@role_required('super_admin','admin','manager')
def list_teachers():
    search = request.args.get('search','')
    page   = request.args.get('page',1,type=int)
    q = Teacher.query
    if search: q = q.filter(Teacher.full_name.ilike(f'%{search}%'))
    teachers = q.order_by(Teacher.full_name).paginate(page=page,per_page=20)
    return render_template('teachers/list.html', teachers=teachers, search=search)

@teachers_bp.route('/add', methods=['GET','POST'])
@login_required
@role_required('super_admin','admin')
def add_teacher():
    form = TeacherForm()
    if form.validate_on_submit():
        if Teacher.query.filter_by(employee_code=form.employee_code.data.strip()).first():
            flash('Employee code already exists.','danger')
            return render_template('teachers/form.html',form=form,title='Add Teacher')
        
 
        t = Teacher(full_name=form.full_name.data.strip(),
                    employee_code=form.employee_code.data.strip(),
                    designation=form.designation.data,
                    department_id=form.department_id.data or None,
                    contact=form.contact.data,
                    max_hours_per_week=form.max_hours_per_week.data or None,
                    user_id=form.user_id.data or None)
        t.courses = Course.query.filter(Course.id.in_(form.course_ids.data or [])).all()

        db.session.add(t); db.session.commit()
        flash(f'Teacher {t.full_name} added.','success')
        return redirect(url_for('teachers.list_teachers'))
    return render_template('teachers/form.html',form=form,title='Add Teacher')

@teachers_bp.route('/<int:id>/edit', methods=['GET','POST'])
@login_required
@role_required('super_admin','admin')
def edit_teacher(id):
    t = db.get_or_404(Teacher, id)
    form = TeacherForm(obj=t, teacher=t)
    if request.method == 'GET':
        form.user_id.data = t.user_id or 0
        form.department_id.data = t.department_id or 0
        form.course_ids.data = [c.id for c in t.courses]
    if form.validate_on_submit():
        if Teacher.query.filter(Teacher.employee_code == form.employee_code.data.strip(),
                                Teacher.id != t.id).first():
            flash('Employee code already exists.','danger')
            return render_template('teachers/form.html',form=form,title='Edit Teacher')
        t.full_name=form.full_name.data; t.employee_code=form.employee_code.data
        t.designation=form.designation.data; t.contact=form.contact.data
        t.department_id=form.department_id.data or None
        t.user_id=form.user_id.data or None
        t.max_hours_per_week = form.max_hours_per_week.data or None
        t.courses = Course.query.filter(Course.id.in_(form.course_ids.data or [])).all()
        
        db.session.commit()
        flash('Teacher updated.','success')
        return redirect(url_for('teachers.list_teachers'))
    return render_template('teachers/form.html',form=form,title='Edit Teacher')

@teachers_bp.route('/<int:id>/delete', methods=['POST'])
@login_required
@role_required('super_admin')
def delete_teacher(id):
    t = db.get_or_404(Teacher, id)
    if t.schedules.count():
        flash('Cannot delete: teacher has schedule entries.','danger')
        return redirect(url_for('teachers.list_teachers'))
    db.session.delete(t); db.session.commit()
    flash('Teacher deleted.','info')
    return redirect(url_for('teachers.list_teachers'))