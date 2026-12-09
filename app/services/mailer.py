"""Minimal outgoing email for password resets.

``MAIL_BACKEND`` selects how messages are delivered:

* ``console``  - print the message to the application log (development default);
* ``smtp``     - send through ``MAIL_SERVER`` (STARTTLS or SSL);
* ``memory``   - keep messages in ``app.extensions['mail_outbox']`` (tests);
* ``disabled`` - do not send; the forgot-password page explains that email
  reset is not available (production default when ``MAIL_SERVER`` is unset).
"""
import smtplib
import ssl
import threading
from email.message import EmailMessage

from flask import current_app


class MailError(RuntimeError):
    pass


def mail_enabled(app=None):
    app = app or current_app
    return app.config.get('MAIL_BACKEND', 'console') != 'disabled'


def _build(app, to, subject, body):
    msg = EmailMessage()
    msg['Subject'] = subject
    msg['From'] = app.config['MAIL_DEFAULT_SENDER']
    msg['To'] = to
    msg.set_content(body)
    return msg


def _smtp_send(cfg, msg):
    context = ssl.create_default_context()
    if cfg['MAIL_USE_SSL']:
        server = smtplib.SMTP_SSL(cfg['MAIL_SERVER'], cfg['MAIL_PORT'], timeout=15, context=context)
    else:
        server = smtplib.SMTP(cfg['MAIL_SERVER'], cfg['MAIL_PORT'], timeout=15)
    with server:
        if cfg['MAIL_USE_TLS'] and not cfg['MAIL_USE_SSL']:
            server.starttls(context=context)
        if cfg['MAIL_USERNAME']:
            server.login(cfg['MAIL_USERNAME'], cfg['MAIL_PASSWORD'] or '')
        server.send_message(msg)


def send_mail(to, subject, body):
    """Send one plain-text email. SMTP delivery runs in a background thread,
    so a slow mail server does not delay the response (and response times do
    not reveal whether an account exists)."""
    app = current_app._get_current_object()
    backend = app.config.get('MAIL_BACKEND', 'console')
    msg = _build(app, to, subject, body)

    if backend == 'disabled':
        raise MailError('Email is not configured (MAIL_BACKEND=disabled).')
    if backend == 'memory':
        app.extensions.setdefault('mail_outbox', []).append(msg)
        return
    if backend == 'console':
        app.logger.warning('Email (console backend, not sent):\n%s', msg.as_string())
        print('\n----- email (console backend, not sent) -----\n'
              f'{msg.as_string()}\n----- end of email -----\n', flush=True)
        return
    if backend == 'smtp':
        cfg = {k: app.config.get(k) for k in (
            'MAIL_SERVER', 'MAIL_PORT', 'MAIL_USE_TLS', 'MAIL_USE_SSL',
            'MAIL_USERNAME', 'MAIL_PASSWORD')}

        def _run():
            try:
                _smtp_send(cfg, msg)
                app.logger.info('Password reset email sent.')
            except Exception:  # noqa: BLE001 - log any delivery failure
                app.logger.exception('Sending email via %s failed', cfg['MAIL_SERVER'])

        if app.config.get('MAIL_SEND_SYNC'):
            _run()
        else:
            threading.Thread(target=_run, daemon=True).start()
        return
    raise MailError(f'Unknown MAIL_BACKEND "{backend}".')
