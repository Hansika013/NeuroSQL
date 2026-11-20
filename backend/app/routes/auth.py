import re

from flask import (Blueprint, flash, jsonify, redirect, render_template,
                   request, url_for)
from flask_login import current_user, login_required, login_user, logout_user
from app import db, bcrypt
from app.models import User
from app.services.audit_service import log_action

auth_bp = Blueprint('auth', __name__)

EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$')
USERNAME_RE = re.compile(r'^[A-Za-z0-9_.-]{3,80}$')
MIN_PASSWORD_LENGTH = 8


def _payload():
    """Accept either a JSON body or a classic form post."""
    return request.get_json(silent=True) or request.form


def _wants_json():
    return request.is_json or request.accept_mimetypes.best == 'application/json'


def _fail(message, status=400, template=None):
    if _wants_json():
        return jsonify({'success': False, 'message': message}), status
    flash(message, 'error')
    return render_template(template), status


@auth_bp.route('/')
def index():
    # The landing page is public for everyone; signed-in visitors see an
    # "Open dashboard" button instead of sign-in / sign-up.
    return render_template('landing.html')


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.dashboard'))
    if request.method == 'POST':
        data = _payload()
        email = (data.get('email') or '').strip().lower()
        password = data.get('password') or ''
        if not email or not password:
            return _fail('Email and password are required', 400, 'auth/login.html')

        user = User.query.filter_by(email=email).first()
        if user and bcrypt.check_password_hash(user.password_hash, password):
            login_user(user, remember=True)
            log_action(user.id, 'LOGIN', f'User {user.username} logged in')
            if _wants_json():
                return jsonify({'success': True,
                                'redirect': url_for('dashboard.dashboard')})
            return redirect(url_for('dashboard.dashboard'))
        return _fail('Invalid email or password', 401, 'auth/login.html')
    return render_template('auth/login.html')


@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.dashboard'))
    if request.method == 'POST':
        data = _payload()
        username = (data.get('username') or '').strip()
        email = (data.get('email') or '').strip().lower()
        password = data.get('password') or ''

        # None of this was checked before: a blank username, a non-address in
        # the email field and a one-character password all created accounts.
        if not username or not email or not password:
            return _fail('Username, email and password are required', 400,
                         'auth/register.html')
        if not USERNAME_RE.match(username):
            return _fail('Username must be 3-80 characters, letters, digits, '
                         '. _ or - only', 400, 'auth/register.html')
        if not EMAIL_RE.match(email):
            return _fail('Please enter a valid email address', 400,
                         'auth/register.html')
        if len(password) < MIN_PASSWORD_LENGTH:
            return _fail(f'Password must be at least {MIN_PASSWORD_LENGTH} '
                         f'characters', 400, 'auth/register.html')
        if User.query.filter_by(email=email).first():
            return _fail('Email already registered', 400, 'auth/register.html')
        if User.query.filter_by(username=username).first():
            return _fail('Username already taken', 400, 'auth/register.html')

        hashed = bcrypt.generate_password_hash(password).decode('utf-8')
        user = User(username=username, email=email, password_hash=hashed)
        db.session.add(user)
        db.session.commit()
        log_action(user.id, 'REGISTER', f'New user {username} registered')

        # Give every new account a working demo connection so the first thing
        # they see isn't an empty "no connections" screen. Never let a hiccup
        # here block the actual sign-up.
        try:
            from app.services.sample_data import ensure_demo_connection
            ensure_demo_connection(user)
        except Exception:
            db.session.rollback()

        login_user(user)
        if _wants_json():
            return jsonify({'success': True,
                            'redirect': url_for('dashboard.dashboard')})
        return redirect(url_for('dashboard.dashboard'))
    return render_template('auth/register.html')


@auth_bp.route('/logout')
@login_required
def logout():
    log_action(current_user.id, 'LOGOUT', f'User {current_user.username} logged out')
    logout_user()
    return redirect(url_for('auth.index'))


@auth_bp.route('/api/me')
@login_required
def me():
    return jsonify({'id': current_user.id, 'username': current_user.username,
                    'email': current_user.email})
