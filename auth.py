import hashlib
import json
import random
import re
import secrets
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request

import bcrypt
from flask import Blueprint, render_template, request, redirect, url_for, flash, session, current_app
from flask_login import login_user, logout_user, login_required, current_user, UserMixin
from database import get_db, ensure_user_default_pages
from custom_domains import user_has_custom_domain_entitlement
from i18n import t, get_lang
from mailer import is_mail_configured, send_password_reset_email

auth_bp = Blueprint('auth', __name__)

class User(UserMixin):
    def __init__(
        self, id, username, email, display_name, bio, website, twitter, instagram,
        is_admin, active, theme_preference='light', can_upload_image=0,
        threads=None, letterbird=None, is_premium=0, premium_since=None, custom_css=None,
        plan_tier='free', plan_billing='none', plan_expires_at=None,
        custom_domain=None, custom_domain_verified=0, custom_domain_token=None,
        custom_domain_cf_id=None, custom_domain_verified_at=None,
    ):
        self.id = id
        self.username = username
        self.email = email
        self.display_name = display_name
        self.bio = bio
        self.website = website
        self.twitter = twitter
        self.instagram = instagram
        self.threads = threads
        self.letterbird = letterbird
        self.is_admin = is_admin
        self.active = active
        self.theme_preference = theme_preference or 'light'
        self.custom_css = custom_css or ''
        self.is_premium = bool(is_premium or is_admin)
        self.premium_since = premium_since
        self.can_upload_image = bool(can_upload_image or is_premium or is_admin)
        self.plan_tier = (plan_tier or ('premium' if self.is_premium else 'free')).strip().lower()
        self.plan_billing = (plan_billing or ('lifetime' if self.is_premium else 'none')).strip().lower()
        self.plan_expires_at = plan_expires_at
        self.custom_domain = custom_domain or None
        self.custom_domain_verified = bool(custom_domain_verified)
        self.custom_domain_token = custom_domain_token or None
        self.custom_domain_cf_id = custom_domain_cf_id or None
        self.custom_domain_verified_at = custom_domain_verified_at

    def get_id(self):
        return str(self.id)

    @property
    def is_active(self):
        return bool(self.active)

    @property
    def is_platinum(self):
        return user_has_custom_domain_entitlement(self)

def _user_from_row(row):
    if row is None:
        return None
    keys = row.keys()
    can_upload = row['can_upload_image'] if 'can_upload_image' in keys else 0
    theme = row['theme_preference'] if 'theme_preference' in keys else 'light'
    threads = row['threads'] if 'threads' in keys else None
    letterbird = row['letterbird'] if 'letterbird' in keys else None
    is_premium = row['is_premium'] if 'is_premium' in keys else 0
    premium_since = row['premium_since'] if 'premium_since' in keys else None
    custom_css = row['custom_css'] if 'custom_css' in keys else None
    plan_tier = row['plan_tier'] if 'plan_tier' in keys else ('premium' if (is_premium or row['is_admin']) else 'free')
    plan_billing = row['plan_billing'] if 'plan_billing' in keys else ('lifetime' if (is_premium or row['is_admin']) else 'none')
    plan_expires_at = row['plan_expires_at'] if 'plan_expires_at' in keys else None
    custom_domain = row['custom_domain'] if 'custom_domain' in keys else None
    custom_domain_verified = row['custom_domain_verified'] if 'custom_domain_verified' in keys else 0
    custom_domain_token = row['custom_domain_token'] if 'custom_domain_token' in keys else None
    custom_domain_cf_id = row['custom_domain_cf_id'] if 'custom_domain_cf_id' in keys else None
    custom_domain_verified_at = row['custom_domain_verified_at'] if 'custom_domain_verified_at' in keys else None
    return User(
        row['id'], row['username'], row['email'],
        row['display_name'], row['bio'], row['website'],
        row['twitter'], row['instagram'], row['is_admin'],
        row['is_active'], theme,
        can_upload,
        threads,
        letterbird,
        is_premium,
        premium_since,
        custom_css,
        plan_tier,
        plan_billing,
        plan_expires_at,
        custom_domain,
        custom_domain_verified,
        custom_domain_token,
        custom_domain_cf_id,
        custom_domain_verified_at,
    )

def get_user_by_id(user_id):
    db = get_db()
    row = db.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    return _user_from_row(row)

def get_user_by_username(username):
    db = get_db()
    row = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
    return _user_from_row(row)

MODE_OPEN = 'open'
MODE_INVITE = 'invite_only'
MODE_CLOSED = 'closed'
MODE_VALID = (MODE_OPEN, MODE_INVITE, MODE_CLOSED)

USERNAME_RE = re.compile(r'^[a-z0-9][a-z0-9-]{1,28}[a-z0-9]$')
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')

# Username yang bentrok dengan rute/berkas aplikasi atau menyesatkan.
USERNAME_RESERVED = {
    'daftar', 'masuk', 'keluar', 'dashboard', 'like', 'static', 'admin',
    'administrator', 'qata', 'api', 'www', 'root', 'support', 'help',
    'robots', 'sitemap', 'favicon', 'login', 'logout', 'register',
    'tulisan', 'tentang', 'page', 'rss', 'sistem', 'system',
    'jelajahi', 'explore', 'discover',
    'mail', 'cdn', 'blog', 'app', 'dev', 'staging', 'test', 'smtp', 'ftp', 'fallback',
    'ns1', 'ns2', 'status', 'docs', 'doc', 'donasi', 'premium', 'pembayaran',
    'lupa-password', 'reset-password',
}

PASSWORD_MIN = 8
PASSWORD_MAX_BYTES = 72  # batas bcrypt

LIMIT_SUKSES_PER_JAM = 3
LIMIT_PERCOBAAN_PER_JAM = 15
MIN_DETIK_ISI_FORM = 2

# Rate limiting login (mencegah brute-force password)
MAX_LOGIN_GAGAL_USER = 5     # per 15 menit per username
MAX_LOGIN_GAGAL_IP = 20      # per 15 menit per IP

# Reset password mandiri
PASSWORD_RESET_TTL_MINUTES = 60
MAX_RESET_PER_IP_PER_HOUR = 10
MAX_RESET_PER_EMAIL_PER_HOUR = 3

def get_registration_mode(db):
    """Mode pendaftaran dari site_settings. Default invite_only (aman)."""
    row = db.execute(
        "SELECT value FROM site_settings WHERE key = 'registration_mode'"
    ).fetchone()
    mode = row['value'] if row else MODE_INVITE
    return mode if mode in MODE_VALID else MODE_INVITE

def _client_ip():
    cf_ip = (request.headers.get('CF-Connecting-IP') or '').strip()
    if cf_ip:
        return cf_ip
    return (request.remote_addr or '').strip()

def _ip_hash():
    return hashlib.sha256(_client_ip().encode()).hexdigest()

TURNSTILE_VERIFY_URL = 'https://challenges.cloudflare.com/turnstile/v0/siteverify'

def _turnstile_enabled():
    site_key = (current_app.config.get('TURNSTILE_SITE_KEY') or '').strip()
    secret_key = (current_app.config.get('TURNSTILE_SECRET_KEY') or '').strip()
    return bool(site_key and secret_key)

def verify_turnstile(token, expected_action):
    """Verifikasi token Cloudflare Turnstile di sisi server (fail-closed)."""
    if not _turnstile_enabled():
        return True

    if not isinstance(token, str) or not token or len(token) > 2048:
        return False

    secret_key = (current_app.config.get('TURNSTILE_SECRET_KEY') or '').strip()
    payload = {
        'secret': secret_key,
        'response': token,
    }
    client_ip = _client_ip()
    if client_ip:
        payload['remoteip'] = client_ip

    data = urllib.parse.urlencode(payload).encode('utf-8')
    req = urllib.request.Request(
        TURNSTILE_VERIFY_URL,
        data=data,
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        method='POST',
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status != 200:
                return False
            result = json.loads(resp.read().decode('utf-8'))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return False

    if not isinstance(result, dict) or result.get('success') is not True:
        return False

    if expected_action and result.get('action') != expected_action:
        return False

    hostnames_cfg = (current_app.config.get('TURNSTILE_HOSTNAMES') or '').strip()
    if hostnames_cfg:
        allowed = {h.strip().lower() for h in hostnames_cfg.split(',') if h.strip()}
        if (result.get('hostname') or '').strip().lower() not in allowed:
            return False

    return True

def _terlalu_banyak_percobaan(db, ip_hash):
    db.execute(
        "DELETE FROM register_attempts WHERE created_at < datetime('now', '-1 day')"
    )
    row = db.execute(
        '''SELECT COUNT(*) AS total, COALESCE(SUM(success), 0) AS ok
           FROM register_attempts
           WHERE ip_hash = ? AND created_at >= datetime('now', '-1 hour')''',
        (ip_hash,)
    ).fetchone()
    return row['ok'] >= LIMIT_SUKSES_PER_JAM or row['total'] >= LIMIT_PERCOBAAN_PER_JAM

def _terlalu_banyak_gagal_login(db, ip_hash, username):
    db.execute(
        "DELETE FROM login_attempts WHERE created_at < datetime('now', '-1 day')"
    )
    # Cek batas gagal per IP dalam 15 menit terakhir
    ip_fails = db.execute(
        '''SELECT COUNT(*) FROM login_attempts
           WHERE ip_hash = ? AND success = 0 AND created_at >= datetime('now', '-15 minutes')''',
        (ip_hash,)
    ).fetchone()[0]

    if ip_fails >= MAX_LOGIN_GAGAL_IP:
        return True

    # Cek batas gagal per username dalam 15 menit terakhir
    if username:
        user_fails = db.execute(
            '''SELECT COUNT(*) FROM login_attempts
               WHERE username = ? AND success = 0 AND created_at >= datetime('now', '-15 minutes')''',
            (username,)
        ).fetchone()[0]
        if user_fails >= MAX_LOGIN_GAGAL_USER:
            return True

    return False

def _terlalu_banyak_reset(db, ip_hash, email_hash):
    db.execute(
        "DELETE FROM password_reset_attempts WHERE created_at < datetime('now', '-1 day')"
    )
    ip_count = db.execute(
        '''SELECT COUNT(*) FROM password_reset_attempts
           WHERE ip_hash = ? AND created_at >= datetime('now', '-1 hour')''',
        (ip_hash,)
    ).fetchone()[0]
    if ip_count >= MAX_RESET_PER_IP_PER_HOUR:
        return True

    email_count = db.execute(
        '''SELECT COUNT(*) FROM password_reset_attempts
           WHERE email_hash = ? AND created_at >= datetime('now', '-1 hour')''',
        (email_hash,)
    ).fetchone()[0]
    return email_count >= MAX_RESET_PER_EMAIL_PER_HOUR

def _buat_tantangan():
    a, b = random.randint(2, 9), random.randint(2, 9)
    session['reg_answer'] = str(a + b)
    session['reg_ts'] = time.time()
    return f'{a} + {b}'

def _get_legal_urls(db):
    rows = db.execute(
        "SELECT key, value FROM site_settings WHERE key IN ('footer_terms_url', 'footer_privacy_url')"
    ).fetchall()
    urls = {row['key']: (row['value'] or '').strip() for row in rows}

    def _safe_url(val):
        if val and val.startswith(('http://', 'https://', '/')) and not val.startswith('//'):
            return val
        return ''

    return _safe_url(urls.get('footer_terms_url', '')), _safe_url(urls.get('footer_privacy_url', ''))

def _render_register(mode, form=None, tantangan=None):
    form = form or {}
    if mode == MODE_OPEN and tantangan is None:
        tantangan = _buat_tantangan()
    terms_url, privacy_url = _get_legal_urls(get_db())
    return render_template(
        'auth/daftar.html',
        mode=mode,
        tantangan=tantangan,
        username=form.get('username', ''),
        email=form.get('email', ''),
        agree_terms=(form.get('agree_terms') == '1'),
        terms_url=terms_url,
        privacy_url=privacy_url,
    )

@auth_bp.route('/daftar', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    db = get_db()
    mode = get_registration_mode(db)

    if mode == MODE_CLOSED:
        return render_template('auth/daftar.html', mode=mode)

    if request.method == 'GET':
        return _render_register(mode)

    # Honeypot: manusia tidak melihat kolom ini, bot biasanya mengisinya.
    # Pura-pura sukses agar bot tidak tahu ia ditolak.
    if request.form.get('website_url', '').strip():
        flash(t('auth.msg_register_ok'), 'sukses')
        return redirect(url_for('auth.login'))

    if not verify_turnstile(request.form.get('cf-turnstile-response', ''), 'register'):
        flash(t('auth.err_turnstile'), 'error')
        return _render_register(mode, request.form)

    ip_hash = _ip_hash()
    if _terlalu_banyak_percobaan(db, ip_hash):
        db.commit()
        flash(t('auth.err_too_many_reg'), 'error')
        return _render_register(mode, request.form)

    cur = db.execute(
        'INSERT INTO register_attempts (ip_hash, success) VALUES (?, 0)', (ip_hash,)
    )
    attempt_id = cur.lastrowid
    db.commit()

    username = request.form.get('username', '').strip().lower()
    email = request.form.get('email', '').strip().lower()
    password = request.form.get('password', '')
    invite_code = request.form.get('invite_code', '').strip()
    agree_terms = request.form.get('agree_terms') == '1'
    error = None

    expected = session.pop('reg_answer', None)
    rendered_at = session.pop('reg_ts', None)

    if mode == MODE_OPEN:
        jawaban = request.form.get('jawaban', '').strip()
        if expected is None or jawaban != expected:
            error = t('auth.err_security_answer')
        elif rendered_at is None or time.time() - rendered_at < MIN_DETIK_ISI_FORM:
            error = t('auth.err_form_too_fast')

    code_row = None
    if error is None and mode == MODE_INVITE:
        code_row = db.execute(
            'SELECT * FROM invite_codes WHERE code = ? AND used = 0',
            (invite_code,)
        ).fetchone()
        if not code_row:
            error = t('auth.err_invite_invalid')

    if error is None:
        if not username or not email or not password:
            error = t('auth.err_required_all')
        elif not agree_terms:
            error = t('auth.err_agree_terms')
        elif not USERNAME_RE.match(username):
            error = t('auth.err_username_format')
        elif username in USERNAME_RESERVED:
            error = t('auth.err_username_reserved')
        elif not EMAIL_RE.match(email):
            error = t('auth.err_email_format')
        elif len(password) < PASSWORD_MIN:
            error = t('auth.err_pw_min', min=PASSWORD_MIN)
        elif len(password.encode('utf-8')) > PASSWORD_MAX_BYTES:
            error = t('auth.err_pw_max')
        elif db.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone():
            error = t('auth.err_username_taken')
        elif db.execute('SELECT id FROM users WHERE email = ?', (email,)).fetchone():
            error = t('auth.err_email_taken')

    if error is None:
        hashed = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt())

        # Cek apakah ini user pertama — kalau iya, jadikan admin
        user_count = db.execute('SELECT COUNT(*) FROM users').fetchone()[0]
        is_admin = 1 if user_count == 0 else 0

        try:
            cur = db.execute(
                '''INSERT INTO users
                   (username, email, password, display_name, is_admin)
                   VALUES (?, ?, ?, ?, ?)''',
                (username, email, hashed.decode('utf-8'), username, is_admin)
            )
            ensure_user_default_pages(db, cur.lastrowid)
            if code_row:
                db.execute(
                    'UPDATE invite_codes SET used = 1 WHERE code = ?',
                    (invite_code,)
                )
            db.execute(
                'UPDATE register_attempts SET success = 1 WHERE id = ?',
                (attempt_id,)
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            error = t('auth.err_user_or_email_taken')
        else:
            flash(t('auth.msg_register_ok'), 'sukses')
            return redirect(url_for('auth.login'))

    flash(error, 'error')
    return _render_register(mode, request.form)

@auth_bp.route('/masuk', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        password = request.form.get('password', '')

        db = get_db()
        if not verify_turnstile(request.form.get('cf-turnstile-response', ''), 'login'):
            flash(t('auth.err_turnstile'), 'error')
            return render_template('auth/masuk.html', mode=get_registration_mode(db), username=username)

        ip_hash = _ip_hash()

        # Cek rate limit login
        if _terlalu_banyak_gagal_login(db, ip_hash, username):
            db.commit()
            flash(t('auth.err_too_many_login'), 'error')
            return render_template('auth/masuk.html', mode=get_registration_mode(db), username=username)

        row = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        error = None

        if row is None:
            error = t('auth.err_invalid_creds')
        elif not row['is_active']:
            error = t('auth.err_account_inactive')
        elif not bcrypt.checkpw(password.encode('utf-8'), row['password'].encode('utf-8')):
            error = t('auth.err_invalid_creds')

        if error is None:
            # Catat login sukses
            db.execute(
                'INSERT INTO login_attempts (ip_hash, username, success) VALUES (?, ?, 1)',
                (ip_hash, username)
            )
            db.commit()

            user = _user_from_row(row)
            session.clear()
            session.permanent = True
            login_user(user, remember=True)
            return redirect(url_for('dashboard.index'))

        # Catat login gagal
        db.execute(
            'INSERT INTO login_attempts (ip_hash, username, success) VALUES (?, ?, 0)',
            (ip_hash, username)
        )
        db.commit()

        flash(error, 'error')
        return render_template('auth/masuk.html', mode=get_registration_mode(db), username=username)

    return render_template('auth/masuk.html', mode=get_registration_mode(get_db()), username='')

@auth_bp.route('/keluar')
@login_required
def logout():
    session.clear()
    session.permanent = False
    logout_user()
    flash(t('auth.msg_logout_ok'), 'sukses')
    return redirect(url_for('auth.login'))


@auth_bp.route('/lupa-password', methods=['GET', 'POST'])
def forgot_password():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    mail_ready = is_mail_configured()
    if request.method == 'GET':
        return render_template('auth/lupa_password.html', email='', mail_configured=mail_ready)

    email = request.form.get('email', '').strip().lower()
    if not mail_ready:
        flash(t('auth.err_mail_not_configured'), 'error')
        return render_template('auth/lupa_password.html', email=email, mail_configured=False)

    if not verify_turnstile(request.form.get('cf-turnstile-response', ''), 'forgot_password'):
        flash(t('auth.err_turnstile'), 'error')
        return render_template('auth/lupa_password.html', email=email, mail_configured=mail_ready)

    if not EMAIL_RE.match(email):
        flash(t('auth.err_email_format'), 'error')
        return render_template('auth/lupa_password.html', email=email, mail_configured=mail_ready)

    db = get_db()
    ip_hash = _ip_hash()
    email_hash = hashlib.sha256(email.encode('utf-8')).hexdigest()

    if _terlalu_banyak_reset(db, ip_hash, email_hash):
        db.commit()
        flash(t('auth.err_too_many_reset'), 'error')
        return render_template('auth/lupa_password.html', email=email, mail_configured=mail_ready)

    db.execute(
        'INSERT INTO password_reset_attempts (ip_hash, email_hash) VALUES (?, ?)',
        (ip_hash, email_hash)
    )

    row = db.execute(
        'SELECT id, username, email FROM users WHERE LOWER(email) = ? AND is_active = 1',
        (email,)
    ).fetchone()

    if row:
        db.execute("DELETE FROM password_reset_tokens WHERE expires_at < datetime('now')")
        db.execute(
            'UPDATE password_reset_tokens SET used_at = CURRENT_TIMESTAMP WHERE user_id = ? AND used_at IS NULL',
            (row['id'],)
        )
        raw_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_token.encode('utf-8')).hexdigest()
        db.execute(
            f'''INSERT INTO password_reset_tokens (user_id, token_hash, expires_at)
                VALUES (?, ?, datetime('now', '+{PASSWORD_RESET_TTL_MINUTES} minutes'))''',
            (row['id'], token_hash)
        )
        db.commit()

        reset_url = url_for('auth.reset_password', token=raw_token, _external=True)
        ok, detail = send_password_reset_email(
            row['email'],
            row['username'],
            reset_url,
            lang=get_lang(),
            ttl_minutes=PASSWORD_RESET_TTL_MINUTES,
        )
        if not ok:
            current_app.logger.error('Gagal mengirim email reset password untuk user_id=%s: %s', row['id'], detail)
    else:
        db.commit()

    flash(t('auth.msg_reset_sent'), 'sukses')
    return redirect(url_for('auth.login'))


@auth_bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    token_hash = hashlib.sha256((token or '').encode('utf-8')).hexdigest()
    db = get_db()
    row = db.execute(
        '''SELECT prt.id AS token_id, prt.user_id, u.username
           FROM password_reset_tokens prt
           JOIN users u ON u.id = prt.user_id
           WHERE prt.token_hash = ?
             AND prt.used_at IS NULL
             AND prt.expires_at > datetime('now')
             AND u.is_active = 1''',
        (token_hash,)
    ).fetchone()

    if not row:
        return render_template('auth/reset_password.html', token_valid=False), 400

    if request.method == 'POST':
        password = request.form.get('password', '')
        password_confirm = request.form.get('password_confirm', '')
        error = None

        if not password or not password_confirm:
            error = t('auth.err_required_all')
        elif len(password) < PASSWORD_MIN:
            error = t('auth.err_pw_min', min=PASSWORD_MIN)
        elif len(password.encode('utf-8')) > PASSWORD_MAX_BYTES:
            error = t('auth.err_pw_max')
        elif password != password_confirm:
            error = t('auth.err_pw_mismatch')

        if error is None:
            hashed = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
            db.execute('UPDATE users SET password = ? WHERE id = ?', (hashed, row['user_id']))
            db.execute(
                'UPDATE password_reset_tokens SET used_at = CURRENT_TIMESTAMP WHERE user_id = ? AND used_at IS NULL',
                (row['user_id'],)
            )
            db.commit()
            flash(t('auth.msg_reset_ok'), 'sukses')
            return redirect(url_for('auth.login'))

        flash(error, 'error')

    return render_template('auth/reset_password.html', token_valid=True, username=row['username'])