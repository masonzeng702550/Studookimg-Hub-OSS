import os

from flask import Blueprint, redirect, url_for, session, flash, request, render_template, make_response
from authlib.integrations.flask_client import OAuth
from flask_login import login_user, logout_user, login_required, current_user
from app.models import db, User, AuditLog, now_tw
import json

auth_bp = Blueprint('auth', __name__, url_prefix='/auth')
oauth = OAuth()


def init_oauth(app):
    """Initialize OAuth with the Flask app and register the Google provider."""
    oauth.init_app(app)
    oauth.register(
        name='google',
        server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
        client_kwargs={
            'scope': 'openid email profile https://www.googleapis.com/auth/calendar.events',
        },
    )


def _admin_emails():
    raw = os.environ.get('ADMIN_EMAILS', '')
    return {e.strip().lower() for e in raw.split(',') if e.strip()}


def _allowed_domain():
    return os.environ.get('ALLOWED_EMAIL_DOMAIN', '').strip().lower()


def determine_role(email):
    """First-login role assignment. Emails listed in ADMIN_EMAILS env var get 'admin'."""
    if email.lower() in _admin_emails():
        return 'admin'
    return 'student'


@auth_bp.route('/login')
def login():
    """Render the login page. Redirect already-authenticated users."""
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    return render_template('login.html')


@auth_bp.route('/google')
def google_login():
    """Initiate Google OAuth flow after Turnstile verification."""
    import requests as _requests
    turnstile_token = request.args.get('cf-turnstile-response', '')
    secret = os.environ.get('TURNSTILE_SECRET_KEY', '')
    if secret and turnstile_token:
        resp = _requests.post('https://challenges.cloudflare.com/turnstile/v0/siteverify', data={
            'secret': secret,
            'response': turnstile_token,
        })
        if not resp.json().get('success'):
            flash('人機驗證失敗，請重試。', 'error')
            return redirect(url_for('auth.login'))

    callback_url = url_for('auth.callback', _external=True)
    return oauth.google.authorize_redirect(
        callback_url,
        access_type='offline',
    )


@auth_bp.route('/callback')
def callback():
    """Handle the OAuth callback from Google.

    Validates the email domain, determines the user role,
    creates or updates the user record, and redirects accordingly.
    """
    try:
        token = oauth.google.authorize_access_token()
    except Exception:
        flash('Google 登入失敗，請重試。', 'error')
        return redirect(url_for('auth.login'))

    user_info = token.get('userinfo')
    if user_info is None:
        user_info = oauth.google.userinfo()

    email = user_info.get('email', '')
    name = user_info.get('name', '')

    # Optional email-domain restriction (set ALLOWED_EMAIL_DOMAIN to enforce)
    allowed = _allowed_domain()
    if allowed and not email.lower().endswith(f'@{allowed}'):
        flash(f'Please sign in with an @{allowed} account.', 'error')
        return redirect(url_for('auth.login'))

    role = determine_role(email)

    # Create or update user
    user = User.query.filter_by(email=email).first()
    if user is None:
        user = User(
            email=email,
            name=name,
            role=role,
            created_at=now_tw(),
        )
        db.session.add(user)
    else:
        user.name = name
        # Don't overwrite role if manually set by admin

    # Save Google token for Calendar API access
    token_data = {
        'access_token': token.get('access_token'),
        'refresh_token': token.get('refresh_token'),
        'token_type': token.get('token_type'),
        'expires_at': token.get('expires_at'),
    }
    # Only update refresh_token if we got a new one
    if token_data.get('refresh_token'):
        user.google_token = json.dumps(token_data)
    elif token_data.get('access_token') and user.google_token:
        existing = json.loads(user.google_token)
        existing['access_token'] = token_data['access_token']
        existing['expires_at'] = token_data.get('expires_at')
        user.google_token = json.dumps(existing)

    user.last_login = now_tw()
    db.session.commit()

    login_user(user, remember=True)

    # Audit log: login
    audit = AuditLog(
        action='login',
        actor_id=user.id,
        note=f'{user.name} 登入',
        created_at=now_tw(),
    )
    db.session.add(audit)
    db.session.commit()

    return redirect(url_for('index'))


@auth_bp.route('/logout')
def logout():
    """Log out the current user and clear the session."""
    # Audit log: logout
    if current_user.is_authenticated:
        audit = AuditLog(
            action='logout',
            actor_id=current_user.id,
            note=f'{current_user.name} 登出',
            created_at=now_tw(),
        )
        db.session.add(audit)
        db.session.commit()

    logout_user()
    session.clear()
    resp = make_response(redirect(url_for('auth.login')))
    resp.delete_cookie('remember_token')
    resp.delete_cookie('session')
    return resp
