from urllib.parse import urlsplit

import hashlib

from flask import (Blueprint, render_template, redirect, url_for, flash, request,
                   current_app)
from flask_login import login_user, logout_user, login_required, current_user
from flask_wtf import FlaskForm
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import func
from wtforms import StringField, PasswordField, BooleanField, SubmitField
from wtforms.validators import DataRequired, EqualTo, Length, Regexp
from app import db
from app.models.user import User
from app.services import throttle
from app.services.mailer import MailError, mail_enabled, send_mail

auth_bp = Blueprint('auth', __name__)


def _safe_next(target):
    """Only allow redirects to a path on this site (prevents open redirects)."""
    if not target:
        return None
    target = target.replace('\\', '/')
    parts = urlsplit(target)
    if parts.scheme or parts.netloc or not target.startswith('/') or target.startswith('//'):
        return None
    return target

class LoginForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired(), Length(3,80)])
    password = PasswordField('Password', validators=[DataRequired()])
    remember = BooleanField('Remember Me')
    submit   = SubmitField('Login')

@auth_bp.route('/login', methods=['GET','POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))
    form = LoginForm()
    if form.validate_on_submit():
        cfg = current_app.config
        ukey, ikey = throttle.user_key(form.username.data), throttle.ip_key()
        wait = max(throttle.locked_for(ukey), throttle.locked_for(ikey))
        if wait:
            # Checked before the password so a locked account cannot be probed.
            flash(f'Too many failed sign-in attempts. Try again in '
                  f'{max(1, round(wait / 60))} minute(s).', 'danger')
            return render_template('auth/login.html', form=form), 429
        user = User.query.filter_by(username=form.username.data.strip()).first()
        if user is None or not user.check_password(form.password.data):
            locked = throttle.hit(ukey, cfg['LOGIN_MAX_ATTEMPTS'])
            locked = throttle.hit(ikey, cfg['LOGIN_IP_MAX_ATTEMPTS']) or locked
            if locked:
                flash(f'Too many failed sign-in attempts. Sign-in is locked for '
                      f'{cfg["LOGIN_LOCKOUT_MINUTES"]} minutes.', 'danger')
                return render_template('auth/login.html', form=form), 429
            flash('Invalid username or password.', 'danger')
            return redirect(url_for('auth.login'))
        throttle.clear(ukey)
        if not user.is_active:
            flash('Account is deactivated. Contact administrator.', 'warning')
            return redirect(url_for('auth.login'))
        login_user(user, remember=form.remember.data)
        flash(f'Welcome back, {user.username}!', 'success')
        next_page = _safe_next(request.args.get('next'))
        return redirect(next_page or url_for('dashboard.index'))
    return render_template('auth/login.html', form=form)

@auth_bp.route('/logout', methods=['POST'])
@login_required
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('auth.login'))

@auth_bp.route('/change-password', methods=['GET','POST'])
@login_required
def change_password():
    from flask_wtf import FlaskForm
    from wtforms import PasswordField, SubmitField
    from wtforms.validators import DataRequired, EqualTo, Length
    class CPForm(FlaskForm):
        current  = PasswordField('Current Password', validators=[DataRequired()])
        new_pw   = PasswordField('New Password', validators=[DataRequired(), Length(8)])
        confirm  = PasswordField('Confirm', validators=[DataRequired(), EqualTo('new_pw', message='Passwords must match.')])
        submit   = SubmitField('Update Password')
    form = CPForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current.data):
            flash('Current password is incorrect.', 'danger')
        elif form.new_pw.data == form.current.data:
            flash('The new password must be different from the current one.', 'danger')
        else:
            current_user.set_password(form.new_pw.data)
            from app import db; db.session.commit()
            flash('Password updated successfully.', 'success')
            return redirect(url_for('dashboard.index'))
    return render_template('auth/change_password.html', form=form)



# ---------------------------------------------------------------------------
# Password reset by email (SRS F-AUTH03 / F-AUTH04)
# ---------------------------------------------------------------------------

RESET_SALT = 'ctms-password-reset'
GENERIC_RESET_MESSAGE = ('If an active account uses that email address, a password reset '
                         'link has been sent to it. The link is valid for {minutes} minutes.')


def _serializer():
    return URLSafeTimedSerializer(current_app.config['SECRET_KEY'], salt=RESET_SALT)


def _password_fingerprint(user):
    # Part of the token: once the password changes, older links stop working,
    # which makes every link single-use.
    return hashlib.sha256(user.password_hash.encode()).hexdigest()[:20]


def make_reset_token(user):
    return _serializer().dumps({'uid': user.id, 'pw': _password_fingerprint(user)})


def user_from_reset_token(token):
    """Return the active user for a valid, unexpired, unused token, else None."""
    try:
        data = _serializer().loads(token, max_age=current_app.config['PASSWORD_RESET_MAX_AGE'])
    except (SignatureExpired, BadSignature):
        return None
    if not isinstance(data, dict):
        return None
    user = db.session.get(User, data.get('uid')) if isinstance(data.get('uid'), int) else None
    if user is None or not user.is_active or data.get('pw') != _password_fingerprint(user):
        return None
    return user


def _reset_link(token):
    path = url_for('auth.reset_password', token=token)
    base = current_app.config.get('APP_BASE_URL')
    if base:
        return base + path
    # Development fallback only (production requires APP_BASE_URL).
    return request.host_url.rstrip('/') + path


class ForgotPasswordForm(FlaskForm):
    # Loose format check only: the address is just looked up, never trusted.
    email  = StringField('Email address', validators=[
        DataRequired(), Length(max=120),
        Regexp(r'^[^@\s]+@[^@\s]+$', message='Enter an email address.')])
    submit = SubmitField('Send reset link')


class ResetPasswordForm(FlaskForm):
    new_pw  = PasswordField('New Password', validators=[DataRequired(), Length(8, 128)])
    confirm = PasswordField('Confirm New Password',
                            validators=[DataRequired(), EqualTo('new_pw', message='Passwords must match.')])
    submit  = SubmitField('Set new password')


@auth_bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if current_user.is_authenticated:
        return redirect(url_for('auth.change_password'))
    enabled = mail_enabled()
    form = ForgotPasswordForm()
    if enabled and form.validate_on_submit():
        cfg = current_app.config
        email = form.email.data.strip().lower()
        ikey, ekey = throttle.ip_key('reset-ip'), 'reset-email:' + email[:150]
        if throttle.locked_for(ikey) or throttle.locked_for(ekey):
            flash('Too many reset requests. Please wait a few minutes and try again.', 'danger')
            return render_template('auth/forgot_password.html', form=form, enabled=enabled), 429
        throttle.hit(ikey, cfg['RESET_MAX_REQUESTS'])
        throttle.hit(ekey, cfg['RESET_MAX_REQUESTS'])

        user = User.query.filter(func.lower(User.email) == email).first()
        if user is not None and user.is_active:
            link = _reset_link(make_reset_token(user))
            minutes = cfg['PASSWORD_RESET_MAX_AGE'] // 60
            body = (f'Hello {user.username},\n\n'
                    f'Someone (hopefully you) asked to reset the password for your '
                    f'Class Timetable Management System account.\n\n'
                    f'Open this link within {minutes} minutes to choose a new password:\n'
                    f'{link}\n\n'
                    f'The link works once. If you did not ask for this, ignore this email; '
                    f'your password has not changed.\n')
            try:
                send_mail(user.email, 'Reset your CTMS password', body)
            except MailError:
                current_app.logger.exception('Password reset email could not be sent')
        # Same answer whether or not the address exists (no account enumeration).
        flash(GENERIC_RESET_MESSAGE.format(minutes=cfg['PASSWORD_RESET_MAX_AGE'] // 60), 'info')
        return redirect(url_for('auth.login'))
    return render_template('auth/forgot_password.html', form=form, enabled=enabled)


@auth_bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    if current_user.is_authenticated:
        logout_user()
    user = user_from_reset_token(token)
    if user is None:
        flash('That password reset link is invalid, has expired or has already been used. '
              'Request a new one.', 'danger')
        return redirect(url_for('auth.forgot_password'))
    form = ResetPasswordForm()
    if form.validate_on_submit():
        user.set_password(form.new_pw.data)
        db.session.commit()
        throttle.clear(throttle.user_key(user.username))
        flash('Your password has been changed. You can now sign in.', 'success')
        return redirect(url_for('auth.login'))
    return render_template('auth/reset_password.html', form=form), 200, {
        'Referrer-Policy': 'no-referrer', 'Cache-Control': 'no-store'}
