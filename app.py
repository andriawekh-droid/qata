import os
import secrets
import sqlite3
from datetime import timedelta
from urllib.parse import urlsplit
from flask import Flask, send_from_directory, g, request, url_for, redirect, flash
from flask_login import LoginManager, current_user
from werkzeug.middleware.proxy_fix import ProxyFix
from themes import CUSTOM_THEME_CSS
from custom_domains import custom_domain_cache, user_active_custom_domain
from i18n import (
    SUPPORTED_LANGS,
    LANG_COOKIE,
    detect_lang,
    get_lang,
    t,
    format_date_localized,
    format_relative_time_localized,
    format_money,
)

BASE_DOMAIN = os.environ.get('QATA_BASE_DOMAIN', 'qata.blog').strip().lower()
SUBDOMAIN_ENABLED = os.environ.get('QATA_SUBDOMAIN_ENABLED', '0').strip().lower() in ('1', 'true', 'yes', 'on')
CUSTOM_DOMAIN_ENABLED = os.environ.get('QATA_CUSTOM_DOMAIN_ENABLED', '0').strip().lower() in ('1', 'true', 'yes', 'on')
CUSTOM_DOMAIN_TARGET = os.environ.get('QATA_CUSTOM_DOMAIN_TARGET', f'fallback.{BASE_DOMAIN}').strip().lower()

class SubdomainRouterMiddleware:
    """Memetakan permintaan <username>.<base_domain> & custom domain ke rute /<username>/..."""

    PASSTHROUGH_PREFIXES = ('/static/', '/like/', '/.well-known/', '/lang/')
    PASSTHROUGH_PATHS = ('/favicon.ico', '/robots.txt')
    MAIN_DOMAIN_EXACT = (
        '/masuk', '/daftar', '/keluar',
        '/lupa-password',
        '/jelajahi', '/explore', '/discover',
        '/jelajahi/acak', '/discover/random',
    )

    def __init__(self, wsgi_app, base_domain, app_ref=None):
        self.wsgi_app = wsgi_app
        self.base_domain = base_domain
        self.app_ref = app_ref

    def _redirect(self, start_response, location, status='302 Found'):
        start_response(status, [
            ('Location', location),
            ('Content-Length', '0'),
            ('Cache-Control', 'no-store') if status.startswith('302') else ('Cache-Control', 'public, max-age=300'),
        ])
        return [b'']

    def _not_found(self, start_response):
        body = b'Not Found'
        start_response('404 Not Found', [
            ('Content-Type', 'text/plain; charset=utf-8'),
            ('Content-Length', str(len(body))),
            ('Cache-Control', 'no-store'),
        ])
        return [body]

    def _route_blog_host(self, environ, start_response, base_domain, target_user, canonical_host, is_custom_domain=False):
        path = environ.get('PATH_INFO', '/') or '/'
        qs = environ.get('QUERY_STRING', '')
        qs_suffix = ('?' + qs) if qs else ''

        if path in self.PASSTHROUGH_PATHS or path.startswith(self.PASSTHROUGH_PREFIXES):
            if is_custom_domain:
                environ['HTTP_X_QATA_CUSTOM_DOMAIN_USER'] = target_user
                environ['HTTP_X_QATA_CUSTOM_DOMAIN_HOST'] = canonical_host
            return self.wsgi_app(environ, start_response)

        if (
            path == '/dashboard'
            or path.startswith('/dashboard/')
            or path == '/reset-password'
            or path.startswith('/reset-password/')
            or path in self.MAIN_DOMAIN_EXACT
        ):
            return self._redirect(
                start_response,
                f'https://{base_domain}{path}{qs_suffix}',
                status='302 Found',
            )

        if path == f'/{target_user}' or path.startswith(f'/{target_user}/'):
            stripped = path[len(target_user) + 1:] or '/'
            return self._redirect(
                start_response,
                f'https://{canonical_host}{stripped}{qs_suffix}',
                status='301 Moved Permanently',
            )

        environ['PATH_INFO'] = f'/{target_user}' if path == '/' else f'/{target_user}{path}'
        if is_custom_domain:
            environ['HTTP_X_QATA_CUSTOM_DOMAIN_USER'] = target_user
            environ['HTTP_X_QATA_CUSTOM_DOMAIN_HOST'] = canonical_host
        else:
            environ['HTTP_X_QATA_SUBDOMAIN_USER'] = target_user
        return self.wsgi_app(environ, start_response)

    def __call__(self, environ, start_response):
        host = (environ.get('HTTP_HOST') or '').split(':')[0].strip().lower()
        base_domain = (
            self.app_ref.config.get('BASE_DOMAIN', self.base_domain)
            if self.app_ref is not None else self.base_domain
        )
        base_domain = (base_domain or self.base_domain).strip().lower()

        if (
            not host
            or host == base_domain
            or host in ('localhost', '127.0.0.1', '::1')
            or host.endswith('.localhost')
        ):
            return self.wsgi_app(environ, start_response)

        suffix = '.' + base_domain
        if host.endswith(suffix) and len(host) > len(suffix):
            sub = host[:-len(suffix)]
            if sub and '.' not in sub:
                if sub == 'www':
                    path = environ.get('PATH_INFO', '/') or '/'
                    qs = environ.get('QUERY_STRING', '')
                    qs_suffix = ('?' + qs) if qs else ''
                    return self._redirect(
                        start_response,
                        f'https://{base_domain}{path}{qs_suffix}',
                        status='301 Moved Permanently',
                    )
                return self._route_blog_host(
                    environ, start_response, base_domain, sub, f'{sub}.{base_domain}',
                    is_custom_domain=False,
                )
            return self.wsgi_app(environ, start_response)

        # Host di luar base_domain -> cek Custom Domain jika diaktifkan
        cd_enabled = (
            bool(self.app_ref.config.get('CUSTOM_DOMAIN_ENABLED', False))
            if self.app_ref is not None else False
        )
        if not cd_enabled:
            return self.wsgi_app(environ, start_response)

        db_path = self.app_ref.config.get('DATABASE') if self.app_ref is not None else None
        username = custom_domain_cache.get(host, db_path)
        if not username:
            return self._not_found(start_response)

        return self._route_blog_host(
            environ, start_response, base_domain, username, host,
            is_custom_domain=True,
        )

app = Flask(__name__, instance_relative_config=True)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.wsgi_app = SubdomainRouterMiddleware(app.wsgi_app, BASE_DOMAIN, app_ref=app)

_secret_key = os.environ.get('SECRET_KEY')
if not _secret_key:
    raise RuntimeError('Environment variable SECRET_KEY belum diset. Aplikasi tidak dijalankan.')

app.config.from_mapping(
    SECRET_KEY=_secret_key,
    DATABASE=app.instance_path + '/qata.db',
    BASE_DOMAIN=BASE_DOMAIN,
    SUBDOMAIN_ENABLED=SUBDOMAIN_ENABLED,
    CUSTOM_DOMAIN_ENABLED=CUSTOM_DOMAIN_ENABLED,
    CUSTOM_DOMAIN_TARGET=CUSTOM_DOMAIN_TARGET,
    CF_ZONE_ID=os.environ.get('CF_ZONE_ID', '').strip(),
    CF_API_TOKEN=os.environ.get('CF_API_TOKEN', '').strip(),
    SESSION_COOKIE_NAME='qata_session',
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    REMEMBER_COOKIE_NAME='qata_remember',
    REMEMBER_COOKIE_HTTPONLY=True,
    REMEMBER_COOKIE_SAMESITE='Lax',
    REMEMBER_COOKIE_DURATION=timedelta(days=30),
    REMEMBER_COOKIE_REFRESH_EACH_REQUEST=True,
    TURNSTILE_SITE_KEY=os.environ.get('TURNSTILE_SITE_KEY', '').strip(),
    TURNSTILE_SECRET_KEY=os.environ.get('TURNSTILE_SECRET_KEY', '').strip(),
    TURNSTILE_HOSTNAMES=os.environ.get('TURNSTILE_HOSTNAMES', '').strip(),
    RESEND_API_KEY=os.environ.get('RESEND_API_KEY', '').strip(),
    QATA_MAIL_FROM=os.environ.get('QATA_MAIL_FROM', f'Qata <noreply@{BASE_DOMAIN}>').strip(),
    QATA_MAIL_REPLY_TO=os.environ.get('QATA_MAIL_REPLY_TO', '').strip(),
)

if SUBDOMAIN_ENABLED and '.' in BASE_DOMAIN:
    app.config['SESSION_COOKIE_DOMAIN'] = '.' + BASE_DOMAIN
    app.config['REMEMBER_COOKIE_DOMAIN'] = '.' + BASE_DOMAIN
    app.config['SESSION_COOKIE_SECURE'] = True
    app.config['REMEMBER_COOKIE_SECURE'] = True

@app.before_request
def set_request_context():
    g.csp_nonce = secrets.token_urlsafe(16)
    g.subdomain_user = request.environ.get('HTTP_X_QATA_SUBDOMAIN_USER')
    g.custom_domain_user = request.environ.get('HTTP_X_QATA_CUSTOM_DOMAIN_USER')
    g.custom_domain_host = request.environ.get('HTTP_X_QATA_CUSTOM_DOMAIN_HOST')
    g.lang = detect_lang(request)

@app.after_request
def set_security_headers(response):
    response.vary.add('Accept-Language')
    response.vary.add('Cookie')
    response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-XSS-Protection', '1; mode=block')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    response.headers.setdefault(
        'Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
    if getattr(g, 'custom_domain_host', None):
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000')
    else:
        response.headers.setdefault(
            'Strict-Transport-Security', 'max-age=31536000; includeSubDomains')

    nonce = getattr(g, 'csp_nonce', None)
    if not nonce:
        nonce = secrets.token_urlsafe(16)
        g.csp_nonce = nonce

    response.headers['Content-Security-Policy'] = (
        "default-src 'self'; "
        f"script-src 'self' 'nonce-{nonce}' https:; "
        f"style-src 'self' 'nonce-{nonce}' https:; "
        "img-src 'self' data: https:; "
        "font-src 'self' data: https:; "
        "frame-src 'self' https://challenges.cloudflare.com; "
        "connect-src 'self' https://challenges.cloudflare.com; "
        "frame-ancestors 'self'; base-uri 'self'; form-action 'self'; object-src 'none'"
    )

    if request.endpoint in ('auth.login', 'auth.register', 'auth.forgot_password', 'auth.reset_password'):
        response.headers['Cache-Control'] = 'no-store'
    if request.endpoint == 'auth.reset_password':
        response.headers['Referrer-Policy'] = 'no-referrer'

    if 'session' in request.cookies:
        response.delete_cookie('session')
        if SUBDOMAIN_ENABLED and '.' in BASE_DOMAIN:
            response.delete_cookie('session', domain='.' + BASE_DOMAIN)
    if 'remember_token' in request.cookies:
        response.delete_cookie('remember_token')
        if SUBDOMAIN_ENABLED and '.' in BASE_DOMAIN:
            response.delete_cookie('remember_token', domain='.' + BASE_DOMAIN)

    return response

@app.route('/.well-known/security.txt')
def security_txt():
    return send_from_directory(
        os.path.join(app.root_path, 'static', 'well-known'),
        'security.txt', mimetype='text/plain')

@app.route('/robots.txt')
def robots_txt():
    return send_from_directory(
        os.path.join(app.root_path, 'static'),
        'robots.txt', mimetype='text/plain')

@app.route('/sitemap.xml')
def sitemap_xml():
    return send_from_directory(
        os.path.join(app.root_path, 'static'),
        'sitemap.xml', mimetype='application/xml')

@app.route('/lang/<lang_code>')
def set_language(lang_code):
    lang = lang_code.strip().lower()
    if lang not in SUPPORTED_LANGS:
        lang = 'id'

    raw_next = (request.args.get('next') or request.referrer or '/').strip()
    target = '/'
    if raw_next.startswith('/') and not raw_next.startswith('//'):
        target = raw_next
    elif raw_next:
        parsed = urlsplit(raw_next)
        host = (parsed.hostname or '').lower()
        cd_host = getattr(g, 'custom_domain_host', None)
        if parsed.scheme in ('http', 'https') and (
            host == BASE_DOMAIN
            or host.endswith('.' + BASE_DOMAIN)
            or (cd_host and host == cd_host)
            or host in ('localhost', '127.0.0.1')
            or host.endswith('.localhost')
        ):
            target = raw_next

    resp = redirect(target)
    cookie_kwargs = dict(max_age=31536000, samesite='Lax', httponly=True)
    req_host = (request.host or '').split(':')[0].strip().lower()
    if '.' in BASE_DOMAIN and (req_host == BASE_DOMAIN or req_host.endswith('.' + BASE_DOMAIN)):
        cookie_kwargs['domain'] = '.' + BASE_DOMAIN
    resp.set_cookie(LANG_COOKIE, lang, **cookie_kwargs)
    return resp

@app.template_filter('tanggal')
def format_tanggal(value):
    return format_date_localized(value)

@app.template_filter('waktu_relatif')
def format_waktu_relatif(value):
    return format_relative_time_localized(value)

@app.template_filter('rupiah')
def format_rupiah(value):
    return format_money(value, 'IDR')

@app.template_filter('money')
def format_money_filter(value, currency='IDR'):
    return format_money(value, currency)

def switch_lang_url(lang_code):
    try:
        next_path = request.full_path.rstrip('?') or '/'
    except RuntimeError:
        next_path = '/'
    return url_for('set_language', lang_code=lang_code, next=next_path)

def main_url(endpoint, **values):
    """Bangun URL menuju domain utama (berguna saat user mengakses subdomain atau custom domain)."""
    rel = url_for(endpoint, **values)
    if (getattr(g, 'subdomain_user', None) or getattr(g, 'custom_domain_host', None)) and rel.startswith('/'):
        base_domain = app.config.get('BASE_DOMAIN', BASE_DOMAIN)
        return f"https://{base_domain}{rel}"
    return rel

def blog_url(user_or_username, subpath='', is_premium=None, external=False, custom_domain=None):
    """Bangun URL blog pengguna (otomatis memakai custom domain / subdomain jika aktif)."""
    if isinstance(user_or_username, str):
        uname = user_or_username
        prem = bool(is_premium)
        active_cd = (custom_domain or '').strip().lower() or None
    else:
        uname = user_or_username['username'] if isinstance(user_or_username, (dict, sqlite3.Row)) else user_or_username.username
        if is_premium is not None:
            prem = bool(is_premium)
        elif isinstance(user_or_username, (dict, sqlite3.Row)):
            keys = user_or_username.keys()
            prem = bool((user_or_username['is_premium'] if 'is_premium' in keys else 0) or (user_or_username['is_admin'] if 'is_admin' in keys else 0))
        else:
            prem = bool(getattr(user_or_username, 'is_premium', False) or getattr(user_or_username, 'is_admin', False))
        active_cd = (custom_domain or '').strip().lower() or user_active_custom_domain(user_or_username)

    if subpath and not subpath.startswith('/'):
        subpath = '/' + subpath

    base_domain = app.config.get('BASE_DOMAIN', BASE_DOMAIN)
    sub_enabled = bool(app.config.get('SUBDOMAIN_ENABLED', SUBDOMAIN_ENABLED))
    cd_enabled = bool(app.config.get('CUSTOM_DOMAIN_ENABLED', False))
    sub_user = getattr(g, 'subdomain_user', None)
    cd_user = getattr(g, 'custom_domain_user', None)
    cd_host = getattr(g, 'custom_domain_host', None)

    if cd_enabled and active_cd:
        if cd_host == active_cd and not external:
            return subpath or '/'
        return f"https://{active_cd}{subpath or '/'}"

    if cd_user == uname and cd_host:
        if external:
            return f"https://{cd_host}{subpath or '/'}"
        return subpath or '/'

    if sub_enabled and prem:
        if sub_user == uname and not external:
            return subpath or '/'
        return f"https://{uname}.{base_domain}{subpath or '/'}"

    if sub_user == uname:
        if external:
            return f"https://{uname}.{base_domain}{subpath or '/'}"
        return subpath or '/'

    rel = f"/{uname}{subpath}"
    if external:
        try:
            return f"{request.url_root.rstrip('/')}{rel}"
        except RuntimeError:
            return f"https://{base_domain}{rel}"
    return rel

app.jinja_env.globals['blog_url'] = blog_url

@app.context_processor
def inject_page_theme():
    # Landing page, explore, auth, dan dashboard selalu memakai tema standar light.
    # Halaman publik blog (public.py) dan pratinjau tema override page_theme dengan
    # tema milik pemilik blog.
    theme = 'light'
    nonce = getattr(g, 'csp_nonce', None)
    if not nonce:
        nonce = secrets.token_urlsafe(16)
        g.csp_nonce = nonce
    ts_site_key = app.config.get('TURNSTILE_SITE_KEY', '').strip()
    ts_secret_key = app.config.get('TURNSTILE_SECRET_KEY', '').strip()
    return dict(
        page_theme=theme,
        custom_theme_css=CUSTOM_THEME_CSS,
        custom_css_url=None,
        csp_nonce=nonce,
        main_url=main_url,
        blog_url=blog_url,
        base_domain=app.config.get('BASE_DOMAIN', BASE_DOMAIN),
        subdomain_enabled=bool(app.config.get('SUBDOMAIN_ENABLED', SUBDOMAIN_ENABLED)),
        custom_domain_enabled=bool(app.config.get('CUSTOM_DOMAIN_ENABLED', False)),
        turnstile_site_key=ts_site_key if (ts_site_key and ts_secret_key) else '',
        mail_enabled=bool(app.config.get('RESEND_API_KEY', '').strip()),
        t=t,
        current_lang=get_lang(),
        switch_lang_url=switch_lang_url,
        format_money=format_money,
    )

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'auth.login'

@login_manager.unauthorized_handler
def unauthorized():
    flash(t('auth.login_required'), 'error')
    return redirect(url_for('auth.login'))

from auth import auth_bp, get_user_by_id
from dashboard import dashboard_bp
from public import public_bp

@login_manager.user_loader
def load_user(user_id):
    return get_user_by_id(int(user_id))

app.register_blueprint(auth_bp)
app.register_blueprint(dashboard_bp)
app.register_blueprint(public_bp)

from database import init_db, update_sitemap
with app.app_context():
    init_db()
    update_sitemap(app)

if __name__ == '__main__':
    app.run(debug=True)
