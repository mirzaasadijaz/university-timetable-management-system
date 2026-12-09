from flask import Blueprint, render_template, redirect, url_for, flash, request, abort
from flask_login import login_required, current_user
from flask_wtf import FlaskForm
from wtforms import StringField, SelectField, BooleanField, PasswordField, SubmitField
from wtforms.validators import DataRequired, Email, Length, Optional, Regexp
from app import db
from app.models.user import User
from app.utils.decorators import role_required
from app.utils.helpers import get_creatable_roles, can_manage_user

users_bp = Blueprint('users', __name__)


class UserForm(FlaskForm):
    username = StringField('Username', validators=[
        DataRequired(), Length(3, 80),
        Regexp(r'^[A-Za-z0-9_.-]+$', message='Use letters, numbers, dots, dashes or underscores.')])
    email    = StringField('Email', validators=[DataRequired(), Email(), Length(max=120)])
    password = PasswordField('Password', validators=[Optional(), Length(min=8, max=128)])
    role     = SelectField('Role', choices=[])
    is_active= BooleanField('Active', default=True)
    submit   = SubmitField('Save User')


def _role_choices(user=None):
    allowed = list(get_creatable_roles(current_user.role))
    # A super admin editing their own account keeps their role.
    if user is not None and user.id == current_user.id and user.role not in allowed:
        allowed = [user.role]
    return [(r, r.replace('_', ' ').title()) for r in allowed]


def _get_manageable(id):
    u = db.get_or_404(User, id)
    if not can_manage_user(current_user, u):
        abort(403)
    return u


@users_bp.route('/')
@login_required
@role_required('super_admin','admin')
def list_users():
    search = request.args.get('search','')
    page   = request.args.get('page',1,type=int)
    q = User.query
    if not current_user.is_super_admin:
        q = q.filter(User.role != 'super_admin')
    if search: q = q.filter(User.username.ilike(f'%{search}%'))
    users = q.order_by(User.created_at.desc()).paginate(page=page, per_page=20)
    return render_template('users/list.html', users=users, search=search,
                           can_manage=lambda u: can_manage_user(current_user, u))


@users_bp.route('/add', methods=['GET','POST'])
@login_required
@role_required('super_admin','admin')
def add_user():
    form = UserForm()
    form.role.choices = _role_choices()
    if form.validate_on_submit():
        username = form.username.data.strip()
        email = form.email.data.strip().lower()
        if not form.password.data:
            form.password.errors.append('A password is required for new users.')
        elif User.query.filter_by(username=username).first():
            flash('Username already taken.','danger')
        elif User.query.filter(db.func.lower(User.email) == email).first():
            flash('Email already registered.','danger')
        else:
            u = User(username=username, email=email,
                     role=form.role.data, is_active=form.is_active.data,
                     created_by=current_user.id)
            u.set_password(form.password.data)
            db.session.add(u); db.session.commit()
            flash(f'User {u.username} created.','success')
            return redirect(url_for('users.list_users'))
    return render_template('users/form.html', form=form, title='Add User')


@users_bp.route('/<int:id>/edit', methods=['GET','POST'])
@login_required
@role_required('super_admin','admin')
def edit_user(id):
    u = _get_manageable(id)
    form = UserForm(obj=u)
    form.role.choices = _role_choices(u)
    if form.validate_on_submit():
        username = form.username.data.strip()
        email = form.email.data.strip().lower()
        if User.query.filter(User.username == username, User.id != u.id).first():
            flash('Username already taken.','danger')
        elif User.query.filter(db.func.lower(User.email) == email, User.id != u.id).first():
            flash('Email already registered.','danger')
        elif u.id == current_user.id and not form.is_active.data:
            flash('You cannot deactivate your own account.','danger')
        else:
            u.username  = username
            u.email     = email
            u.role      = form.role.data
            u.is_active = form.is_active.data
            if form.password.data: u.set_password(form.password.data)
            db.session.commit()
            flash('User updated.','success')
            return redirect(url_for('users.list_users'))
    return render_template('users/form.html', form=form, title='Edit User')


@users_bp.route('/<int:id>/toggle', methods=['POST'])
@login_required
@role_required('super_admin','admin')
def toggle_user(id):
    u = _get_manageable(id)
    if u.id == current_user.id:
        flash('You cannot deactivate your own account.','danger')
        return redirect(url_for('users.list_users'))
    u.is_active = not u.is_active
    db.session.commit()
    state = 'activated' if u.is_active else 'deactivated'
    flash(f'User {u.username} {state}.','info')
    return redirect(url_for('users.list_users'))


@users_bp.route('/<int:id>/delete', methods=['POST'])
@login_required
@role_required('super_admin')
def delete_user(id):
    u = db.get_or_404(User, id)
    if u.id == current_user.id:
        flash('Cannot delete your own account.','danger')
        return redirect(url_for('users.list_users'))
    # Keep the teacher record and its timetable; only remove the login link.
    if u.teacher_profile is not None:
        u.teacher_profile.user_id = None
    # Keep records created by this user, but drop the reference.
    User.query.filter_by(created_by=u.id).update({'created_by': None})
    from app.models.schedule import ClassTimeSchedule
    ClassTimeSchedule.query.filter_by(created_by=u.id).update({'created_by': None})
    db.session.delete(u); db.session.commit()
    flash('User deleted.','info')
    return redirect(url_for('users.list_users'))
