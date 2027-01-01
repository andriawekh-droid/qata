import os
import io
import re
import hashlib
import secrets
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from urllib.parse import urlsplit
import bcrypt
import mistune
from PIL import Image, ImageOps
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, make_response, jsonify, current_app, send_from_directory, send_file, Response
from flask_login import login_required, current_user
from database import get_db, update_sitemap, ensure_user_default_pages, normalize_search_query, search_posts_fts
from analytics import (
    get_global_analytics,
    get_user_analytics,
    build_user_analytics_csv,
    build_global_analytics_csv,
)
from auth import get_registration_mode, MODE_VALID, PASSWORD_MIN, PASSWORD_MAX_BYTES
from custom_domains import (
    cf_is_configured,
    cf_create_custom_hostname,
    cf_get_custom_hostname,
    cf_delete_custom_hostname,
    check_dns_propagation,
    custom_domain_cache,
    is_plan_expired,
    user_has_custom_domain_entitlement,
    validate_custom_domain,
)
from plans import (
    PLAN_CATALOG,
    PLAN_ORDER,
    get_plan,
    get_plan_key,
    validate_discount_code,
    calculate_upgrade_quote,
    compute_new_expiry,
    days_until_expiry,
    normalize_discount_code,
)
from i18n import t, get_lang, WIB
from themes import (
    THEMES,
    VALID_THEMES,
    MAX_CUSTOM_CSS_BYTES,
    get_theme,
    resolve_theme,
    validate_custom_css,
    custom_css_hash,
)
from markdown_io import (
    MAX_IMPORT_UPLOAD_SIZE,
    parse_markdown_document,
    extract_markdown_sources,
    format_markdown_export,
    build_export_filename,
)

dashboard_bp = Blueprint('dashboard', __name__, url_prefix='/dashboard')

BATAS_UNDANGAN = 5
BATAS_PAGE = 3
MIN_PREMIUM_AMOUNT = 25000
MIN_PREMIUM_USD = 3
MAX_PROOF_SIZE = 8 * 1024 * 1024  # 8 MB batas bukti transfer

def _get_user_plan_row(db, user_id):
    return db.execute(
        '''SELECT id, username, is_premium, is_admin, can_upload_image,
                  plan_tier, plan_billing, plan_expires_at,
                  custom_domain, custom_domain_verified, custom_domain_token,
                  custom_domain_cf_id, custom_domain_verified_at
           FROM users WHERE id = ?''',
        (user_id,)
    ).fetchone()

def user_is_premium(db, user):
    if not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_admin', False):
        return True
    row = _get_user_plan_row(db, user.id)
    if not row:
        return False
    if row['is_admin']:
        return True
    billing = (row['plan_billing'] or 'none').strip().lower()
    if billing == 'annual' and is_plan_expired(row['plan_expires_at']):
        return False
    return bool(row['is_premium'] or (row['plan_tier'] or 'free') in ('premium', 'platinum'))

def user_can_upload_image(db, user):
    if not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_admin', False):
        return True
    row = _get_user_plan_row(db, user.id)
    if not row:
        return False
    if row['is_admin']:
        return True
    billing = (row['plan_billing'] or 'none').strip().lower()
    if billing == 'annual' and is_plan_expired(row['plan_expires_at']):
        return bool(row['can_upload_image'])
    return bool(row['can_upload_image'] or row['is_premium'] or (row['plan_tier'] or 'free') in ('premium', 'platinum'))

@dashboard_bp.context_processor
def inject_dashboard_context():
    if not getattr(current_user, 'is_authenticated', False):
        return {
            'can_upload_image': False,
            'is_premium_user': False,
            'is_platinum_user': False,
            'user_plan_tier': 'free',
            'user_plan_billing': 'none',
            'user_plan_expires_at': None,
            'renewal_days_left': None,
            'pending_payments_count': 0,
            'registration_mode': 'open',
        }
    db = get_db()
    row = _get_user_plan_row(db, current_user.id)
    is_admin = bool(row['is_admin']) if row else bool(getattr(current_user, 'is_admin', False))
    tier = (row['plan_tier'] if row and row['plan_tier'] else 'free').strip().lower()
    billing = (row['plan_billing'] if row and row['plan_billing'] else 'none').strip().lower()
    expires_at = row['plan_expires_at'] if row else None
    expired = (billing == 'annual' and is_plan_expired(expires_at))
    if expired and not is_admin:
        tier = 'free'
        billing = 'none'
    is_prem = is_admin or (not expired and bool((row['is_premium'] if row else 0) or tier in ('premium', 'platinum')))
    is_plat = user_has_custom_domain_entitlement(row) if row else is_admin
    can_upload = is_prem or bool(row['can_upload_image'] if row else 0)
    renewal_days = None
    if billing == 'annual' and expires_at and not is_admin:
        left = days_until_expiry(expires_at)
        if left is not None and 0 <= left <= 30:
            renewal_days = left
    pending_count = 0
    if is_admin:
        prow = db.execute("SELECT COUNT(*) FROM payments WHERE status = 'pending'").fetchone()
        pending_count = prow[0] if prow else 0
    return {
        'can_upload_image': can_upload,
        'is_premium_user': is_prem,
        'is_platinum_user': is_plat,
        'user_plan_tier': tier,
        'user_plan_billing': billing,
        'user_plan_expires_at': expires_at,
        'renewal_days_left': renewal_days,
        'pending_payments_count': pending_count,
        'registration_mode': get_registration_mode(db),
    }

def generate_slug(title):
    slug = title.lower()
    slug = re.sub(r'[^\w\s-]', '', slug)
    slug = re.sub(r'[\s_-]+', '-', slug)
    slug = slug.strip('-')
    return slug

def render_markdown(content):
    markdown = mistune.create_markdown(
        plugins=['strikethrough', 'table']
    )
    html = markdown(content)
    return re.sub(
        r'<table>(.*?)</table>',
        r'<div class="table-responsive" tabindex="0" role="region" aria-label="Tabel"><table>\1</table></div>',
        html,
        flags=re.DOTALL,
    )

def _html_has_image(html):
    return bool(html and re.search(r'<img\b', html, re.IGNORECASE))

def hitung_waktu_baca(content):
    jumlah_kata = len(content.split())
    menit = max(1, round(jumlah_kata / 200))
    return menit

@dashboard_bp.route('/')
@login_required
def index():
    db = get_db()
    
    # Pagination: 5 tulisan per halaman
    page = request.args.get('page', 1, type=int)
    if page < 1:
        page = 1
    per_page = 5
    q = normalize_search_query(request.args.get('q', ''))

    if q:
        posts, total_posts = search_posts_fts(
            db, q,
            user_id=current_user.id,
            published_only=False,
            exclude_docs=False,
            limit=per_page,
            offset=(page - 1) * per_page,
        )
        total_pages = max(1, (total_posts + per_page - 1) // per_page)
    else:
        total_row = db.execute(
            'SELECT COUNT(*) as total FROM posts WHERE user_id = ?',
            (current_user.id,)
        ).fetchone()
        total_posts = total_row['total'] if total_row else 0
        total_pages = max(1, (total_posts + per_page - 1) // per_page)
        offset = (page - 1) * per_page

        posts = db.execute(
            '''SELECT p.*,
               COUNT(DISTINCT pv.id) as view_count,
               COUNT(DISTINCT l.id) as like_count
               FROM posts p
               LEFT JOIN page_views pv ON p.id = pv.post_id
               LEFT JOIN likes l ON p.id = l.post_id
               WHERE p.user_id = ?
               GROUP BY p.id
               ORDER BY COALESCE(p.published_at, p.created_at) DESC
               LIMIT ? OFFSET ?''',
            (current_user.id, per_page, offset)
        ).fetchall()

    return render_template(
        'dashboard/index.html',
        posts=posts,
        page=page,
        total_pages=total_pages,
        total_posts=total_posts,
        q=q,
    )

@dashboard_bp.route('/tulisan/baru', methods=['GET', 'POST'])
@login_required
def new_post():
    if request.method == 'POST':
        title = request.form['title'].strip()
        content = request.form['content'].strip()
        status = request.form.get('status', 'draft')
        error = None

        if not title:
            error = t('editor.err_title_empty')
        elif not content:
            error = t('editor.err_content_empty')

        if error is None:
            db = get_db()
            content_html = render_markdown(content)
            if not user_can_upload_image(db, current_user) and _html_has_image(content_html):
                error = t('editor.err_image_premium')
            else:
                slug = generate_slug(title)

                existing = db.execute(
                    'SELECT id FROM posts WHERE user_id = ? AND slug = ?',
                    (current_user.id, slug)
                ).fetchone()
                if existing:
                    slug = slug + '-' + str(int(__import__('time').time()))

                reading_time = hitung_waktu_baca(content)
                if status == 'published':
                    cursor = db.execute(
                        '''INSERT INTO posts (user_id, title, slug, content, content_html, reading_time, status, published_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)''',
                        (current_user.id, title, slug, content, content_html, reading_time, status)
                    )
                else:
                    cursor = db.execute(
                        '''INSERT INTO posts (user_id, title, slug, content, content_html, reading_time, status)
                        VALUES (?, ?, ?, ?, ?, ?, ?)''',
                        (current_user.id, title, slug, content, content_html, reading_time, status)
                    )
                new_post_id = cursor.lastrowid
                db.commit()
                update_sitemap()
                if status == 'draft':
                    flash(t('editor.msg_draft_saved'), 'sukses')
                    return redirect(url_for('dashboard.edit_post', post_id=new_post_id))
                else:
                    flash(t('editor.msg_published'), 'sukses')
                    return redirect(url_for('dashboard.index'))

        flash(error, 'error')

    return render_template('dashboard/editor.html', post=None)

@dashboard_bp.route('/tulisan/edit/<int:post_id>', methods=['GET', 'POST'])
@login_required
def edit_post(post_id):
    db = get_db()
    post = db.execute(
        'SELECT * FROM posts WHERE id = ? AND user_id = ?',
        (post_id, current_user.id)
    ).fetchone()

    if post is None:
        flash(t('editor.err_not_found'), 'error')
        return redirect(url_for('dashboard.index'))

    if request.method == 'POST':
        title = request.form['title'].strip()
        content = request.form['content'].strip()
        status = request.form.get('status', 'draft')
        error = None

        if not title:
            error = t('editor.err_title_empty')
        elif not content:
            error = t('editor.err_content_empty')

        if error is None:
            content_html = render_markdown(content)
            if not user_can_upload_image(db, current_user) and _html_has_image(content_html):
                error = t('editor.err_image_premium')
            else:
                reading_time = hitung_waktu_baca(content)
                db.execute(
                    '''UPDATE posts
                       SET title = ?, content = ?, content_html = ?, reading_time = ?, status = ?,
                           published_at = CASE WHEN ? = 'published' AND published_at IS NULL THEN CURRENT_TIMESTAMP ELSE published_at END,
                           updated_at = CURRENT_TIMESTAMP
                       WHERE id = ? AND user_id = ?''',
                    (title, content, content_html, reading_time, status, status, post_id, current_user.id)
                )
                db.commit()
                update_sitemap()
                if status == 'draft':
                    flash(t('editor.msg_draft_saved'), 'sukses')
                    return redirect(url_for('dashboard.edit_post', post_id=post_id))
                else:
                    flash(t('editor.msg_updated'), 'sukses')
                    return redirect(url_for('dashboard.index'))

        flash(error, 'error')

    return render_template('dashboard/editor.html', post=post)

@dashboard_bp.route('/tulisan/preview', methods=['POST'])
@login_required
def preview_post():
    raw_title = request.form.get('title', '').strip()
    content = request.form.get('content', '')
    if not content.strip():
        return render_template('dashboard/preview_empty.html', title=raw_title), 400

    title = raw_title or t('editor.untitled')
    content_html = render_markdown(content)
    reading_time = hitung_waktu_baca(content)

    db = get_db()
    if not user_can_upload_image(db, current_user) and _html_has_image(content_html):
        return render_template(
            'dashboard/preview_empty.html',
            title=raw_title,
            heading=t('editor.err_image_premium_heading'),
            desc=t('editor.err_image_premium'),
        ), 403
    user = db.execute('SELECT * FROM users WHERE id = ?', (current_user.id,)).fetchone()
    custom_pages = db.execute(
        'SELECT * FROM pages WHERE user_id = ? AND type = ?',
        (current_user.id, 'custom')
    ).fetchall()

    now_str = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    dummy_post = {
        'id': 0,
        'slug': 'preview',
        'title': title,
        'content_html': content_html,
        'reading_time': reading_time,
        'published_at': now_str,
        'created_at': now_str,
        'like_count': 0
    }

    preview_css = (user['custom_css'] if 'custom_css' in user.keys() else '') or ''
    preview_css_url = None
    if preview_css.strip():
        blog_url_fn = current_app.jinja_env.globals['blog_url']
        preview_css_url = f"{blog_url_fn(user, '/custom.css')}?v={custom_css_hash(preview_css)}"

    return render_template(
        'public/post.html',
        user=user,
        post=dummy_post,
        sudah_like=False,
        custom_pages=custom_pages,
        other_posts=[],
        meta_description='',
        page_theme=resolve_theme(user['theme_preference']),
        custom_css_url=preview_css_url,
        is_preview=True
    )

@dashboard_bp.route('/tulisan/hapus/<int:post_id>', methods=['POST'])
@login_required
def delete_post(post_id):
    db = get_db()
    post = db.execute(
        'SELECT * FROM posts WHERE id = ? AND user_id = ?',
        (post_id, current_user.id)
    ).fetchone()

    if post is None:
        flash(t('editor.err_not_found'), 'error')
        return redirect(url_for('dashboard.index'))

    db.execute('DELETE FROM likes WHERE post_id = ?', (post_id,))
    db.execute('DELETE FROM page_views WHERE post_id = ?', (post_id,))
    db.execute('UPDATE analytics_daily_pages SET post_id = NULL WHERE post_id = ?', (post_id,))
    db.execute('UPDATE analytics_user_daily_pages SET post_id = NULL WHERE post_id = ?', (post_id,))
    db.execute('DELETE FROM posts WHERE id = ?', (post_id,))
    db.commit()
    update_sitemap()
    flash(t('editor.msg_deleted'), 'sukses')
    return redirect(url_for('dashboard.index'))

def _clean_handle(value, base_domains=()):
    if not value:
        return ''
    val = value.strip()
    for prefix in ('https://', 'http://', '//', 'www.'):
        if val.startswith(prefix):
            val = val[len(prefix):]
    for domain in base_domains:
        if val.startswith(domain):
            val = val[len(domain):].lstrip('/')
    val = val.lstrip('@').strip().strip('/')
    return val.split('?')[0].split('#')[0].strip('/')

@dashboard_bp.route('/profil', methods=['GET', 'POST'])
@login_required
def profile():
    if request.method == 'POST':
        display_name = request.form['display_name'].strip()
        website = request.form['website'].strip()
        twitter = _clean_handle(request.form.get('twitter', ''), ('twitter.com', 'x.com'))
        instagram = _clean_handle(request.form.get('instagram', ''), ('instagram.com',))
        threads = _clean_handle(request.form.get('threads', ''), ('threads.net',))
        letterbird = _clean_handle(request.form.get('letterbird', ''), ('letterbird.co',))
        theme_preference = request.form.get('theme_preference', 'light').strip()
        error = None

        if not display_name:
            error = t('profile.err_display_empty')
        elif website:
            parsed_site = urlsplit(website)
            if parsed_site.scheme.lower() not in ('http', 'https') or not parsed_site.netloc:
                error = t('profile.err_website_invalid')
        if error is None and theme_preference not in VALID_THEMES:
            error = t('profile.err_theme_invalid')

        if error is None:
            db = get_db()
            db.execute(
                '''UPDATE users
                   SET display_name = ?, website = ?, twitter = ?, instagram = ?, threads = ?, letterbird = ?, theme_preference = ?
                   WHERE id = ?''',
                (display_name, website, twitter, instagram, threads, letterbird, theme_preference, current_user.id)
            )
            db.commit()
            flash(t('profile.msg_updated'), 'sukses')
            return redirect(url_for('dashboard.profile'))

        flash(error, 'error')

    return render_template('dashboard/profil.html', themes=THEMES)

@dashboard_bp.route('/password', methods=['GET', 'POST'])
@login_required
def change_password():
    if request.method == 'POST':
        current_password = request.form.get('current_password', '')
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')

        db = get_db()
        row = db.execute('SELECT password FROM users WHERE id = ?', (current_user.id,)).fetchone()
        error = None

        if not current_password or not new_password or not confirm_password:
            error = t('auth.err_required_all')
        elif not bcrypt.checkpw(current_password.encode('utf-8'), row['password'].encode('utf-8')):
            error = t('pw.err_wrong_current')
        elif new_password != confirm_password:
            error = t('pw.err_mismatch')
        elif len(new_password) < PASSWORD_MIN:
            error = t('auth.err_pw_min', min=PASSWORD_MIN)
        elif len(new_password.encode('utf-8')) > PASSWORD_MAX_BYTES:
            error = t('auth.err_pw_max')
        elif current_password == new_password:
            error = t('pw.err_same')

        if error is None:
            hashed = bcrypt.hashpw(new_password.encode('utf-8'), bcrypt.gensalt())
            db.execute('UPDATE users SET password = ? WHERE id = ?', (hashed.decode('utf-8'), current_user.id))
            db.commit()
            flash(t('pw.msg_updated'), 'sukses')
            return redirect(url_for('dashboard.profile'))

        flash(error, 'error')

    return render_template('dashboard/password.html')

ALLOWED_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
MAX_UPLOAD_SIZE = 10 * 1024 * 1024  # 10 MB limit per file (pengaman server)
MAX_IMAGE_WIDTH = 1200             # Lebar proporsional maksimal artikel

@dashboard_bp.route('/upload-gambar', methods=['POST'])
@login_required
def upload_image():
    db = get_db()
    if not user_can_upload_image(db, current_user):
        return jsonify({'error': t('upload.err_forbidden')}), 403

    if 'image' not in request.files:
        return jsonify({'error': t('upload.err_no_file')}), 400

    file = request.files['image']
    if not file or not file.filename:
        return jsonify({'error': t('upload.err_empty_file')}), 400

    # Cek ekstensi
    _, ext = os.path.splitext(file.filename.lower())
    if ext not in ALLOWED_EXTENSIONS:
        return jsonify({'error': t('upload.err_ext')}), 400

    # Baca byte ke memory buffer untuk validasi dan kompresi
    file_bytes = file.read()
    if len(file_bytes) > MAX_UPLOAD_SIZE:
        return jsonify({'error': t('upload.err_size')}), 400

    try:
        # Buka gambar menggunakan Pillow
        img = Image.open(io.BytesIO(file_bytes))
        # Tangani orientasi rotasi otomatis kamera HP (EXIF orientation)
        img = ImageOps.exif_transpose(img)

        # Ubah RGBA/P ke RGB jika perlu (untuk gambar transparan/alpha tetap aman disimpan webp)
        if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
            img_format = 'WEBP'
        else:
            img = img.convert('RGB')
            img_format = 'WEBP'

        # Resize jika lebar lebih dari MAX_IMAGE_WIDTH (1200px)
        width, height = img.size
        if width > MAX_IMAGE_WIDTH:
            new_height = round((MAX_IMAGE_WIDTH / width) * height)
            img = img.resize((MAX_IMAGE_WIDTH, new_height), Image.Resampling.LANCZOS)

        # Siapkan folder upload user: static/uploads/<username>/
        upload_folder = os.path.join(current_app.root_path, 'static', 'uploads', current_user.username)
        os.makedirs(upload_folder, exist_ok=True)

        # Buat nama file unik: YYYYMMDD-xxxxxx.webp
        t_prefix = datetime.now(WIB).strftime('%Y%m%d')
        random_suffix = secrets.token_hex(4)
        filename = f"{t_prefix}-{random_suffix}.webp"
        save_path = os.path.join(upload_folder, filename)

        # Simpan dalam format WebP terkompresi (kualitas 82 sangat jernih dan ukuran < 100 KB)
        img.save(save_path, 'WEBP', quality=82, method=4)

        # Siapkan URL hasil upload
        image_url = url_for('static', filename=f'uploads/{current_user.username}/{filename}', _external=True)
        markdown_snippet = f"![Ilustrasi]({image_url})"

        return jsonify({
            'success': True,
            'url': image_url,
            'markdown': markdown_snippet
        })

    except Exception as e:
        return jsonify({'error': t('upload.err_process')}), 400

@dashboard_bp.route('/kode-undangan')
@login_required
def invite_codes():
    db = get_db()
    codes = db.execute(
        'SELECT * FROM invite_codes WHERE created_by = ? ORDER BY created_at DESC',
        (current_user.id,)
    ).fetchall()

    total_codes = len(codes)
    bisa_buat = current_user.is_admin or total_codes < BATAS_UNDANGAN

    return render_template('dashboard/undangan.html',
                           codes=codes,
                           total_codes=total_codes,
                           batas=BATAS_UNDANGAN,
                           bisa_buat=bisa_buat)

@dashboard_bp.route('/kode-undangan/buat', methods=['POST'])
@login_required
def create_invite_code():
    db = get_db()

    if not current_user.is_admin:
        total_codes = db.execute(
            'SELECT COUNT(*) FROM invite_codes WHERE created_by = ?',
            (current_user.id,)
        ).fetchone()[0]

        if total_codes >= BATAS_UNDANGAN:
            flash(t('invites.err_limit', limit=BATAS_UNDANGAN), 'error')
            return redirect(url_for('dashboard.invite_codes'))

    import secrets
    code = secrets.token_urlsafe(8)
    db.execute(
        'INSERT INTO invite_codes (code, created_by) VALUES (?, ?)',
        (code, current_user.id)
    )
    db.commit()
    flash(t('invites.msg_created', code=code), 'sukses')
    return redirect(url_for('dashboard.invite_codes'))

# Page routes
@dashboard_bp.route('/pages')
@login_required
def pages():
    db = get_db()
    ensure_user_default_pages(db, current_user.id)
    db.commit()
    user_pages = db.execute(
        'SELECT * FROM pages WHERE user_id = ? ORDER BY type',
        (current_user.id,)
    ).fetchall()

    total_custom = sum(1 for p in user_pages if p['type'] == 'custom')
    bisa_buat = total_custom < 1

    return render_template('dashboard/pages.html',
                           pages=user_pages,
                           bisa_buat=bisa_buat)

@dashboard_bp.route('/pages/edit/<int:page_id>', methods=['GET', 'POST'])
@login_required
def edit_page(page_id):
    db = get_db()
    page = db.execute(
        'SELECT * FROM pages WHERE id = ? AND user_id = ?',
        (page_id, current_user.id)
    ).fetchone()

    if page is None:
        flash(t('pages.err_not_found'), 'error')
        return redirect(url_for('dashboard.pages'))

    if request.method == 'POST':
        title = request.form['title'].strip()
        content = request.form['content'].strip()
        error = None

        if not title:
            error = t('editor.err_title_empty')
        elif not content and page['type'] == 'custom':
            error = t('pages.err_content_empty')

        if error is None:
            content_html = render_markdown(content) if content else ''
            if not user_can_upload_image(db, current_user) and _html_has_image(content_html):
                error = t('editor.err_image_premium')
            else:
                db.execute(
                    '''UPDATE pages
                       SET title = ?, content = ?, content_html = ?,
                           updated_at = CURRENT_TIMESTAMP
                       WHERE id = ? AND user_id = ?''',
                    (title, content, content_html, page_id, current_user.id)
                )
                db.commit()
                update_sitemap()
                flash(t('pages.msg_updated'), 'sukses')
                return redirect(url_for('dashboard.pages'))

        flash(error, 'error')

    return render_template('dashboard/editor_page.html', page=page)

@dashboard_bp.route('/pages/baru', methods=['GET', 'POST'])
@login_required
def new_page():
    db = get_db()
    total_custom = db.execute(
        'SELECT COUNT(*) FROM pages WHERE user_id = ? AND type = "custom"',
        (current_user.id,)
    ).fetchone()[0]

    if total_custom >= 1:
        flash(t('pages.err_max_custom'), 'error')
        return redirect(url_for('dashboard.pages'))

    if request.method == 'POST':
        title = request.form['title'].strip()
        content = request.form['content'].strip()
        error = None

        if not title:
            error = t('editor.err_title_empty')
        elif not content:
            error = t('pages.err_content_empty')

        if error is None:
            content_html = render_markdown(content)
            if not user_can_upload_image(db, current_user) and _html_has_image(content_html):
                error = t('editor.err_image_premium')
            else:
                slug = generate_slug(title)

                existing = db.execute(
                    'SELECT id FROM pages WHERE user_id = ? AND slug = ?',
                    (current_user.id, slug)
                ).fetchone()
                if existing:
                    slug = slug + '-' + str(int(__import__('time').time()))

                db.execute(
                    '''INSERT INTO pages (user_id, type, slug, title, content, content_html)
                       VALUES (?, 'custom', ?, ?, ?, ?)''',
                    (current_user.id, slug, title, content, content_html)
                )
                db.commit()
                update_sitemap()
                flash(t('pages.msg_created'), 'sukses')
                return redirect(url_for('dashboard.pages'))

        flash(error, 'error')

    return render_template('dashboard/editor_page.html', page=None)

@dashboard_bp.route('/pages/hapus/<int:page_id>', methods=['POST'])
@login_required
def delete_page(page_id):
    db = get_db()
    page = db.execute(
        'SELECT * FROM pages WHERE id = ? AND user_id = ?',
        (page_id, current_user.id)
    ).fetchone()

    if page is None:
        flash('Halaman tidak ditemukan.', 'error')
        return redirect(url_for('dashboard.pages'))

    if page['type'] in ('landing', 'tentang'):
        flash('Halaman ini tidak dapat dihapus.', 'error')
        return redirect(url_for('dashboard.pages'))

    db.execute('DELETE FROM pages WHERE id = ?', (page_id,))
    db.commit()
    update_sitemap()
    flash(t('pages.msg_deleted'), 'sukses')
    return redirect(url_for('dashboard.pages'))

# Admin routes
@dashboard_bp.route('/admin')
@login_required
def admin_index():
    if not current_user.is_admin:
        abort(403)

    db = get_db()
    users = db.execute(
        '''SELECT u.*,
           COUNT(DISTINCT p.id) as post_count
           FROM users u
           LEFT JOIN posts p ON u.id = p.user_id
           GROUP BY u.id
           ORDER BY u.created_at DESC'''
    ).fetchall()

    return render_template('dashboard/admin.html', users=users,
                           registration_mode=get_registration_mode(db))

@dashboard_bp.route('/admin/registrasi', methods=['POST'])
@login_required
def admin_registration_mode():
    if not current_user.is_admin:
        abort(403)

    mode = request.form.get('registration_mode', '').strip()
    if mode not in MODE_VALID:
        flash(t('admin.err_reg_mode'), 'error')
        return redirect(url_for('dashboard.admin_index'))

    db = get_db()
    db.execute(
        '''INSERT INTO site_settings (key, value)
           VALUES ('registration_mode', ?)
           ON CONFLICT(key) DO UPDATE SET value = ?, updated_at = CURRENT_TIMESTAMP''',
        (mode, mode)
    )
    db.commit()
    flash(t('admin.msg_reg_updated'), 'sukses')
    return redirect(url_for('dashboard.admin_index'))

@dashboard_bp.route('/admin/toggle-upload-gambar/<int:user_id>', methods=['POST'])
@login_required
def admin_toggle_upload_image(user_id):
    if not current_user.is_admin:
        abort(403)

    db = get_db()
    target = db.execute('SELECT id, username, can_upload_image, is_admin FROM users WHERE id = ?', (user_id,)).fetchone()
    if not target:
        flash(t('admin.err_user_not_found'), 'error')
        return redirect(url_for('dashboard.admin_index'))

    if target['is_admin']:
        flash(t('admin.err_admin_upload_locked'), 'error')
        return redirect(url_for('dashboard.admin_index'))

    new_val = 0 if target['can_upload_image'] else 1
    db.execute('UPDATE users SET can_upload_image = ? WHERE id = ?', (new_val, user_id))
    db.commit()

    state = t('admin.state_enabled') if new_val else t('admin.state_disabled')
    flash(t('admin.msg_upload_toggled', username=target['username'], state=state), 'sukses')
    return redirect(url_for('dashboard.admin_index'))

@dashboard_bp.route('/admin/toggle-premium/<int:user_id>', methods=['POST'])
@login_required
def admin_toggle_premium(user_id):
    if not current_user.is_admin:
        abort(403)

    db = get_db()
    target = db.execute('SELECT id, username, is_premium, is_admin FROM users WHERE id = ?', (user_id,)).fetchone()
    if not target:
        flash(t('admin.err_user_not_found'), 'error')
        return redirect(url_for('dashboard.admin_index'))

    if target['is_admin']:
        flash(t('admin.err_admin_premium_locked'), 'error')
        return redirect(url_for('dashboard.admin_index'))

    new_val = 0 if target['is_premium'] else 1
    if new_val:
        db.execute(
            '''UPDATE users
               SET is_premium = 1, can_upload_image = 1,
                   plan_tier = CASE WHEN plan_tier = 'platinum' THEN 'platinum' ELSE 'premium' END,
                   plan_billing = CASE WHEN plan_billing IN ('annual', 'lifetime') THEN plan_billing ELSE 'lifetime' END,
                   premium_since = COALESCE(premium_since, CURRENT_TIMESTAMP)
               WHERE id = ?''',
            (user_id,)
        )
    else:
        db.execute(
            '''UPDATE users
               SET is_premium = 0, plan_tier = 'free', plan_billing = 'none', plan_expires_at = NULL
               WHERE id = ?''',
            (user_id,)
        )
    db.commit()
    custom_domain_cache.invalidate()
    update_sitemap()

    state = t('admin.state_enabled') if new_val else t('admin.state_disabled')
    flash(t('admin.msg_premium_toggled', username=target['username'], state=state), 'sukses')
    return redirect(url_for('dashboard.admin_index'))

@dashboard_bp.route('/admin/set-plan/<int:user_id>', methods=['POST'])
@login_required
def admin_set_plan(user_id):
    if not current_user.is_admin:
        abort(403)

    db = get_db()
    target = db.execute('SELECT id, username, is_admin, custom_domain FROM users WHERE id = ?', (user_id,)).fetchone()
    if not target:
        flash(t('admin.err_user_not_found'), 'error')
        return redirect(url_for('dashboard.admin_index'))
    if target['is_admin']:
        flash(t('admin.err_admin_premium_locked'), 'error')
        return redirect(url_for('dashboard.admin_index'))

    plan_key = request.form.get('plan_key', '').strip().lower()
    if plan_key == 'free':
        db.execute(
            '''UPDATE users
               SET is_premium = 0, plan_tier = 'free', plan_billing = 'none',
                   plan_expires_at = NULL, plan_reminder_stage = 0
               WHERE id = ?''',
            (user_id,)
        )
    else:
        plan = get_plan(plan_key)
        if not plan:
            flash(t('payment.err_invalid_plan'), 'error')
            return redirect(url_for('dashboard.admin_index'))
        new_expires = compute_new_expiry(None, 'free', 'none', plan['tier'], plan['billing'])
        db.execute(
            '''UPDATE users
               SET is_premium = 1, can_upload_image = 1,
                   plan_tier = ?, plan_billing = ?, plan_expires_at = ?,
                   plan_reminder_stage = 0,
                   premium_since = COALESCE(premium_since, CURRENT_TIMESTAMP)
               WHERE id = ?''',
            (plan['tier'], plan['billing'], new_expires, user_id)
        )
    db.commit()
    custom_domain_cache.invalidate(target['custom_domain'])
    update_sitemap()
    flash(f"Paket @{target['username']} diperbarui menjadi {plan_key}.", 'sukses')
    return redirect(url_for('dashboard.admin_index'))

@dashboard_bp.route('/admin/reset-password/<int:user_id>', methods=['GET', 'POST'])
@login_required
def admin_reset_password(user_id):
    if not current_user.is_admin:
        abort(403)

    db = get_db()
    target = db.execute(
        'SELECT id, username, display_name FROM users WHERE id = ?', (user_id,)
    ).fetchone()

    if target is None:
        flash(t('admin.err_user_not_found'), 'error')
        return redirect(url_for('dashboard.admin_index'))

    if request.method == 'POST':
        password = request.form.get('password', '')
        generated = not password.strip()
        error = None

        if generated:
            password = secrets.token_urlsafe(9)
        elif len(password) < PASSWORD_MIN:
            error = t('auth.err_pw_min', min=PASSWORD_MIN)
        elif len(password.encode('utf-8')) > PASSWORD_MAX_BYTES:
            error = t('auth.err_pw_max')

        if error is None:
            hashed = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt())
            db.execute(
                'UPDATE users SET password = ? WHERE id = ?',
                (hashed.decode('utf-8'), user_id)
            )
            db.commit()
            # Tampilkan sekali di respons ini saja; tidak disimpan di sesi/flash.
            resp = make_response(render_template(
                'dashboard/reset_password.html',
                target=target, new_password=password
            ))
            resp.headers['Cache-Control'] = 'no-store'
            return resp

        flash(error, 'error')

    return render_template('dashboard/reset_password.html',
                           target=target, new_password=None)

@dashboard_bp.route('/admin/hapus-user/<int:user_id>', methods=['POST'])
@login_required
def admin_delete_user(user_id):
    if not current_user.is_admin:
        abort(403)

    if user_id == current_user.id:
        flash(t('admin.err_delete_self'), 'error')
        return redirect(url_for('dashboard.admin_index'))

    db = get_db()
    user = db.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()

    if user is None:
        flash(t('admin.err_user_not_found'), 'error')
        return redirect(url_for('dashboard.admin_index'))

    post_ids = db.execute(
        'SELECT id FROM posts WHERE user_id = ?', (user_id,)
    ).fetchall()

    for post in post_ids:
        db.execute('DELETE FROM likes WHERE post_id = ?', (post['id'],))
        db.execute('DELETE FROM page_views WHERE post_id = ?', (post['id'],))
        db.execute('UPDATE analytics_daily_pages SET post_id = NULL WHERE post_id = ?', (post['id'],))

    db.execute('DELETE FROM analytics_user_daily_pages WHERE user_id = ?', (user_id,))
    db.execute('DELETE FROM analytics_user_daily_referrers WHERE user_id = ?', (user_id,))
    db.execute('DELETE FROM analytics_user_daily_countries WHERE user_id = ?', (user_id,))
    db.execute('DELETE FROM analytics_user_daily_devices WHERE user_id = ?', (user_id,))

    db.execute('DELETE FROM posts WHERE user_id = ?', (user_id,))
    db.execute('DELETE FROM pages WHERE user_id = ?', (user_id,))
    db.execute('DELETE FROM invite_codes WHERE created_by = ?', (user_id,))

    # Hapus berkas bukti pembayaran user jika ada
    proof_rows = db.execute('SELECT proof_file FROM payments WHERE user_id = ?', (user_id,)).fetchall()
    proof_folder = os.path.join(current_app.instance_path, 'payment_proofs')
    for pr in proof_rows:
        fpath = os.path.join(proof_folder, pr['proof_file'])
        if os.path.exists(fpath):
            try:
                os.remove(fpath)
            except OSError:
                pass
    db.execute('DELETE FROM payments WHERE user_id = ?', (user_id,))

    if user['custom_domain_cf_id'] and cf_is_configured(current_app.config):
        cf_delete_custom_hostname(
            user['custom_domain_cf_id'],
            current_app.config.get('CF_ZONE_ID'),
            current_app.config.get('CF_API_TOKEN'),
        )
    custom_domain_cache.invalidate(user['custom_domain'])
    db.execute('DELETE FROM users WHERE id = ?', (user_id,))
    db.commit()

    flash(t('admin.msg_user_deleted', username=user['username']), 'sukses')
    return redirect(url_for('dashboard.admin_index'))

@dashboard_bp.route('/admin/landing', methods=['GET', 'POST'])
@login_required
def admin_landing():
    if not current_user.is_admin:
        abort(403)

    db = get_db()

    if request.method == 'POST':
        footer_fields = (
            'footer_terms_url',
            'footer_privacy_url',
            'footer_docs_url',
            'footer_roadmap_url',
        )
        footer_values = []
        for fkey in footer_fields:
            fval = request.form.get(fkey, '').strip()
            if fval:
                if fval.startswith('//'):
                    flash(t('admin_landing.err_footer_url'), 'error')
                    return redirect(url_for('dashboard.admin_landing'))
                if not fval.startswith('/'):
                    parsed_f = urlsplit(fval)
                    if parsed_f.scheme.lower() not in ('http', 'https') or not parsed_f.netloc:
                        flash(t('admin_landing.err_footer_url'), 'error')
                        return redirect(url_for('dashboard.admin_landing'))
            footer_values.append((fkey, fval))

        settings = [
            ('landing_brand_sub', request.form.get('landing_brand_sub', '').strip()),
            ('landing_title', request.form.get('landing_title', '').strip()),
            ('landing_desc', request.form.get('landing_desc', '').strip()),
            ('landing_features', request.form.get('landing_features', '').strip()),
            ('landing_cta', request.form.get('landing_cta', '').strip()),
            ('landing_brand_sub_en', request.form.get('landing_brand_sub_en', '').strip()),
            ('landing_title_en', request.form.get('landing_title_en', '').strip()),
            ('landing_desc_en', request.form.get('landing_desc_en', '').strip()),
            ('landing_features_en', request.form.get('landing_features_en', '').strip()),
            ('landing_cta_en', request.form.get('landing_cta_en', '').strip()),
        ] + footer_values

        for key, value in settings:
            db.execute(
                '''INSERT INTO site_settings (key, value)
                   VALUES (?, ?)
                   ON CONFLICT(key) DO UPDATE SET value = ?, updated_at = CURRENT_TIMESTAMP''',
                (key, value, value)
            )
        db.commit()
        flash(t('admin_landing.msg_updated'), 'sukses')
        return redirect(url_for('dashboard.admin_landing'))

    settings = {}
    rows = db.execute('SELECT key, value FROM site_settings').fetchall()
    for row in rows:
        settings[row['key']] = row['value']

    return render_template('dashboard/admin_landing.html', settings=settings)

def _safe_remove(path):
    """Hapus file sementara jika masih ada."""
    if path:
        try:
            os.remove(path)
        except OSError:
            pass

def _dir_size_bytes(path):
    """Hitung total ukuran file di dalam direktori."""
    if not path or not os.path.isdir(path):
        return 0
    total = 0
    for root, _, files in os.walk(path):
        for fname in files:
            fpath = os.path.join(root, fname)
            try:
                total += os.path.getsize(fpath)
            except OSError:
                pass
    return total

def _format_bytes(num_bytes):
    """Format ukuran byte menjadi B, KB, MB, atau GB."""
    size = float(max(0, num_bytes))
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024 or unit == 'GB':
            if unit in ('B', 'KB'):
                return f'{round(size)} {unit}'
            return f'{size:.1f} {unit}'
        size /= 1024.0

def _create_sqlite_backup_file(db_path):
    """Buat salinan konsisten SQLite ke file sementara memakai Online Backup API."""
    tmp = tempfile.NamedTemporaryFile(prefix='qata_backup_', suffix='.db', delete=False)
    tmp_path = tmp.name
    tmp.close()
    src = None
    dst = None
    try:
        src = sqlite3.connect(db_path)
        dst = sqlite3.connect(tmp_path)
        src.backup(dst)
    except Exception:
        if dst:
            dst.close()
        if src:
            src.close()
        _safe_remove(tmp_path)
        raise
    else:
        dst.close()
        src.close()
    return tmp_path

@dashboard_bp.route('/sistem')
@login_required
def sistem():
    if not current_user.is_admin:
        abort(403)

    import psutil

    cpu = psutil.cpu_percent(interval=1)
    ram = psutil.virtual_memory()
    disk = psutil.disk_usage('/')
    swap = psutil.swap_memory()

    boot_time = datetime.fromtimestamp(psutil.boot_time(), tz=WIB)
    uptime = datetime.now(WIB) - boot_time
    uptime_str = t(
        'sys.uptime_fmt',
        days=uptime.days,
        hours=uptime.seconds // 3600,
        mins=(uptime.seconds % 3600) // 60,
    )

    db = get_db()
    total_users = db.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    total_posts = db.execute('SELECT COUNT(*) FROM posts WHERE status = "published"').fetchone()[0]
    total_views = db.execute('SELECT COUNT(*) FROM page_views').fetchone()[0]
    total_likes = db.execute('SELECT COUNT(*) FROM likes').fetchone()[0]
    total_drafts = db.execute('SELECT COUNT(*) FROM posts WHERE status = "draft"').fetchone()[0]

    db_path = current_app.config.get('DATABASE', '')
    db_bytes = os.path.getsize(db_path) if db_path and os.path.isfile(db_path) else 0
    uploads_dir = os.path.join(current_app.root_path, 'static', 'uploads')
    proofs_dir = os.path.join(current_app.instance_path, 'payment_proofs')
    media_bytes = _dir_size_bytes(uploads_dir) + _dir_size_bytes(proofs_dir)

    stats = {
        'cpu': cpu,
        'ram_used': round(ram.used / 1024 / 1024),
        'ram_total': round(ram.total / 1024 / 1024),
        'ram_percent': ram.percent,
        'disk_used': round(disk.used / 1024 / 1024 / 1024, 1),
        'disk_total': round(disk.total / 1024 / 1024 / 1024, 1),
        'disk_percent': disk.percent,
        'swap_used': round(swap.used / 1024 / 1024),
        'swap_total': round(swap.total / 1024 / 1024),
        'swap_percent': swap.percent,
        'uptime': uptime_str,
        'total_users': total_users,
        'total_posts': total_posts,
        'total_drafts': total_drafts,
        'total_views': total_views,
        'total_likes': total_likes,
        'db_size': _format_bytes(db_bytes),
        'media_size': _format_bytes(media_bytes),
    }

    range_key = request.args.get('range', '30d').strip().lower()
    analytics = get_global_analytics(db, range_key=range_key, lang=get_lang())

    return render_template(
        'dashboard/sistem.html',
        stats=stats,
        analytics=analytics,
        backup_history=_list_backup_history(),
    )


@dashboard_bp.route('/statistik')
@login_required
def user_stats():
    db = get_db()
    is_premium_user = bool(current_user.is_premium or current_user.is_admin)
    range_key = request.args.get('range', '30d').strip().lower()
    analytics = get_user_analytics(
        db,
        current_user.id,
        range_key=range_key,
        lang=get_lang(),
        include_details=is_premium_user,
    )
    return render_template(
        'dashboard/statistik.html',
        analytics=analytics,
        is_premium_user=is_premium_user,
    )


@dashboard_bp.route('/statistik/ekspor-csv')
@login_required
def user_stats_export_csv():
    if not (current_user.is_premium or current_user.is_admin):
        abort(403)

    db = get_db()
    range_key = request.args.get('range', '30d').strip().lower()
    lang = get_lang()
    analytics = get_user_analytics(
        db,
        current_user.id,
        range_key=range_key,
        lang=lang,
        include_details=True,
    )
    csv_body = build_user_analytics_csv(analytics, current_user.username, lang=lang)
    today = datetime.now(WIB).strftime('%Y-%m-%d')
    filename = f"qata-statistik-{current_user.username}-{analytics['range']}-{today}.csv"

    resp = Response(csv_body, mimetype='text/csv; charset=utf-8')
    resp.headers['Content-Disposition'] = f'attachment; filename="{filename}"'
    return _apply_no_store_headers(resp)


@dashboard_bp.route('/sistem/ekspor-csv')
@login_required
def admin_stats_export_csv():
    if not current_user.is_admin:
        abort(403)

    db = get_db()
    range_key = request.args.get('range', '30d').strip().lower()
    lang = get_lang()
    stats_summary = {
        'total_users': db.execute('SELECT COUNT(*) FROM users').fetchone()[0],
        'total_posts': db.execute('SELECT COUNT(*) FROM posts WHERE status = "published"').fetchone()[0],
        'total_drafts': db.execute('SELECT COUNT(*) FROM posts WHERE status = "draft"').fetchone()[0],
        'total_views': db.execute('SELECT COUNT(*) FROM page_views').fetchone()[0],
        'total_likes': db.execute('SELECT COUNT(*) FROM likes').fetchone()[0],
    }
    analytics = get_global_analytics(db, range_key=range_key, lang=lang)
    csv_body = build_global_analytics_csv(analytics, stats_summary, lang=lang)
    today = datetime.now(WIB).strftime('%Y-%m-%d')
    filename = f"qata-statistik-global-{analytics['range']}-{today}.csv"

    resp = Response(csv_body, mimetype='text/csv; charset=utf-8')
    resp.headers['Content-Disposition'] = f'attachment; filename="{filename}"'
    return _apply_no_store_headers(resp)

BACKUP_HISTORY_RE = re.compile(r'^qata_\d{8}_\d{6}\.db$')
BACKUP_HISTORY_LIMIT = 10

def _get_backup_dir():
    return current_app.config.get('BACKUP_DIR') or os.environ.get('QATA_BACKUP_DIR', '/root/qata_backups')

def _list_backup_history(limit=BACKUP_HISTORY_LIMIT):
    """Ambil daftar maksimal `limit` file backup otomatis terbaru dari disk."""
    backup_dir = _get_backup_dir()
    if not backup_dir or not os.path.isdir(backup_dir):
        return []
    try:
        entries = os.listdir(backup_dir)
    except OSError:
        return []

    matched = sorted((f for f in entries if BACKUP_HISTORY_RE.match(f)), reverse=True)
    items = []
    for fname in matched[:limit]:
        fpath = os.path.join(backup_dir, fname)
        try:
            st = os.stat(fpath)
        except OSError:
            continue
        if not os.path.isfile(fpath):
            continue
        items.append({
            'name': fname,
            'size': _format_bytes(st.st_size),
            'mtime': datetime.fromtimestamp(st.st_mtime, tz=WIB).strftime('%Y-%m-%d %H:%M:%S'),
        })
    return items

def _apply_no_store_headers(response):
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
    response.headers['Pragma'] = 'no-cache'
    return response

@dashboard_bp.route('/sistem/backup/db', methods=['POST'])
@login_required
def backup_database():
    if not current_user.is_admin:
        abort(403)

    db_path = current_app.config['DATABASE']
    tmp_path = _create_sqlite_backup_file(db_path)
    ts = datetime.now(WIB).strftime('%Y%m%d_%H%M%S')
    resp = send_file(
        tmp_path,
        as_attachment=True,
        download_name=f'qata_db_{ts}.db',
        mimetype='application/x-sqlite3',
    )
    resp.call_on_close(lambda: _safe_remove(tmp_path))
    return _apply_no_store_headers(resp)

@dashboard_bp.route('/sistem/backup/lengkap', methods=['POST'])
@login_required
def backup_full():
    if not current_user.is_admin:
        abort(403)

    db_path = current_app.config['DATABASE']
    tmp_db_path = _create_sqlite_backup_file(db_path)
    tmp_zip = tempfile.NamedTemporaryFile(prefix='qata_full_', suffix='.zip', delete=False)
    tmp_zip_path = tmp_zip.name
    tmp_zip.close()

    try:
        with zipfile.ZipFile(tmp_zip_path, 'w') as zf:
            # Kompres database saja; gambar dan bukti pembayaran disimpan tanpa kompresi ulang (hemat CPU)
            zf.write(tmp_db_path, arcname='qata.db', compress_type=zipfile.ZIP_DEFLATED)

            media_dirs = (
                (os.path.join(current_app.root_path, 'static', 'uploads'), 'static/uploads'),
                (os.path.join(current_app.instance_path, 'payment_proofs'), 'instance/payment_proofs'),
            )
            for base_dir, arc_prefix in media_dirs:
                if not os.path.isdir(base_dir):
                    continue
                for root, _, files in os.walk(base_dir):
                    for fname in files:
                        full_path = os.path.join(root, fname)
                        rel_path = os.path.relpath(full_path, base_dir).replace(os.sep, '/')
                        zf.write(full_path, arcname=f'{arc_prefix}/{rel_path}', compress_type=zipfile.ZIP_STORED)
    except Exception:
        _safe_remove(tmp_zip_path)
        raise
    finally:
        _safe_remove(tmp_db_path)

    ts = datetime.now(WIB).strftime('%Y%m%d_%H%M%S')
    resp = send_file(
        tmp_zip_path,
        as_attachment=True,
        download_name=f'qata_full_{ts}.zip',
        mimetype='application/zip',
    )
    resp.call_on_close(lambda: _safe_remove(tmp_zip_path))
    return _apply_no_store_headers(resp)

@dashboard_bp.route('/sistem/backup/riwayat', methods=['POST'])
@dashboard_bp.route('/sistem/backup/riwayat/<filename>', methods=['POST'])
@login_required
def download_backup_history(filename=None):
    if not current_user.is_admin:
        abort(403)
    if filename is None:
        filename = request.form.get('filename', '').strip()
    if not BACKUP_HISTORY_RE.match(filename):
        abort(400)

    backup_dir = _get_backup_dir()
    target_path = os.path.join(backup_dir, filename)
    if not os.path.isfile(target_path):
        abort(404)

    resp = send_from_directory(
        backup_dir,
        filename,
        as_attachment=True,
        download_name=filename,
        mimetype='application/x-sqlite3',
    )
    return _apply_no_store_headers(resp)

@dashboard_bp.route('/donasi/cek-diskon', methods=['POST'])
@login_required
def donasi_check_discount():
    db = get_db()
    payload = request.get_json(silent=True) or request.form
    plan_key = str(payload.get('plan_key', '') or '').strip().lower()
    method = str(payload.get('method', 'qris') or 'qris').strip().lower()
    raw_code = str(payload.get('discount_code', '') or '').strip()

    currency = 'USD' if method == 'paypal' else 'IDR'
    plan = get_plan(plan_key)
    if not plan:
        return jsonify({'ok': False, 'error': t('payment.err_invalid_type')}), 400

    discount_row, err_key = validate_discount_code(db, raw_code, plan_key, currency=currency)
    user_row = _get_user_plan_row(db, current_user.id)
    quote = calculate_upgrade_quote(user_row, plan_key, currency=currency, discount_row=discount_row)

    return jsonify({
        'ok': err_key is None,
        'error': t(err_key) if err_key else None,
        'quote': quote,
    })

@dashboard_bp.route('/donasi', methods=['GET', 'POST'])
@login_required
def donasi():
    db = get_db()
    user_row = _get_user_plan_row(db, current_user.id)
    is_prem = user_is_premium(db, current_user)
    default_method = 'paypal' if get_lang() == 'en' else 'qris'

    if request.method == 'POST':
        pay_type = request.form.get('type', 'donation').strip().lower()
        plan_key = request.form.get('plan_key', '').strip().lower()
        raw_discount_code = request.form.get('discount_code', '').strip()

        if pay_type not in ('donation', 'premium', 'plan'):
            flash(t('payment.err_invalid_type'), 'error')
            return redirect(url_for('dashboard.donasi'))

        pay_method = request.form.get('method', default_method).strip().lower()
        if pay_method not in ('qris', 'paypal'):
            flash(t('payment.err_invalid_method'), 'error')
            return redirect(url_for('dashboard.donasi'))

        currency = 'USD' if pay_method == 'paypal' else 'IDR'
        raw_amount_input = request.form.get('amount', '').strip()

        error = None
        amount = 0
        plan_tier = None
        plan_billing = None
        discount_code_id = None
        discount_amount = 0
        prorata_credit = 0

        if pay_type == 'plan' or (pay_type == 'premium' and plan_key):
            plan = get_plan(plan_key)
            if not plan:
                error = t('payment.err_invalid_plan')
            else:
                pay_type = 'plan'
                discount_row, disc_err = validate_discount_code(db, raw_discount_code, plan_key, currency=currency)
                if disc_err:
                    error = t(disc_err)
                else:
                    quote = calculate_upgrade_quote(user_row, plan_key, currency=currency, discount_row=discount_row)
                    plan_tier = quote['tier']
                    plan_billing = quote['billing']
                    discount_code_id = discount_row['id'] if discount_row else None
                    discount_amount = quote['discount_amount']
                    prorata_credit = quote['prorata_credit']
                    expected_min = quote['final_price']

                    if pay_method == 'paypal':
                        cleaned_usd = raw_amount_input.replace('$', '').replace(' ', '').replace(',', '.')
                        try:
                            val = round(float(cleaned_usd), 2) if cleaned_usd else 0.0
                        except ValueError:
                            val = 0.0
                        if expected_min > 0 and val < expected_min:
                            error = t('payment.err_min_plan', amount=f'${expected_min}')
                        amount = int(val) if val.is_integer() else val
                    else:
                        raw_digits = re.sub(r'[^\d]', '', raw_amount_input)
                        try:
                            amount = int(raw_digits) if raw_digits else 0
                        except ValueError:
                            amount = 0
                        if expected_min > 0 and amount < expected_min:
                            error = t('payment.err_min_plan', amount=f'Rp {expected_min:,}'.replace(',', '.'))
        elif pay_method == 'paypal':
            cleaned_usd = raw_amount_input.replace('$', '').replace(' ', '').replace(',', '.')
            try:
                val = round(float(cleaned_usd), 2) if cleaned_usd else 0.0
            except ValueError:
                val = 0.0
            if val <= 0:
                error = t('payment.err_amount_zero')
            elif pay_type == 'premium' and val < MIN_PREMIUM_USD:
                error = t('payment.err_min_premium_usd', min=MIN_PREMIUM_USD)
            amount = int(val) if val.is_integer() else val
        else:
            raw_digits = re.sub(r'[^\d]', '', raw_amount_input)
            try:
                amount = int(raw_digits) if raw_digits else 0
            except ValueError:
                amount = 0
            if amount <= 0:
                error = t('payment.err_amount_zero')
            elif pay_type == 'premium' and amount < MIN_PREMIUM_AMOUNT:
                error = t('payment.err_min_premium_idr')

        sender_name = request.form.get('sender_name', '').strip()
        note = request.form.get('note', '').strip()
        proof_file = request.files.get('proof')

        if error is None:
            if len(sender_name) < 2 or len(sender_name) > 80:
                error = t('payment.err_sender_len')
            elif len(note) > 300:
                error = t('payment.err_note_len')
            elif not proof_file or proof_file.filename == '':
                error = t('payment.err_proof_required')

        if error is None:
            file_bytes = proof_file.read()
            if not file_bytes:
                error = t('payment.err_proof_empty')
            elif len(file_bytes) > MAX_PROOF_SIZE:
                error = t('payment.err_proof_size')

        if error is None:
            try:
                img = Image.open(io.BytesIO(file_bytes))
                img.verify()
                img = Image.open(io.BytesIO(file_bytes))
                img = ImageOps.exif_transpose(img)
                if img.width > 1280 or img.height > 1280:
                    img.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
                if img.mode != 'RGB':
                    if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
                        bg = Image.new('RGB', img.size, (255, 255, 255))
                        rgba = img.convert('RGBA')
                        bg.paste(rgba, mask=rgba.split()[3])
                        img = bg
                    else:
                        img = img.convert('RGB')

                proof_folder = os.path.join(current_app.instance_path, 'payment_proofs')
                os.makedirs(proof_folder, exist_ok=True)
                t_prefix = datetime.now(WIB).strftime('%Y%m%d%H%M%S')
                rand_hex = secrets.token_hex(4)
                filename = f'proof-{current_user.id}-{t_prefix}-{rand_hex}.webp'
                save_path = os.path.join(proof_folder, filename)
                img.save(save_path, 'WEBP', quality=80, method=4)

                db.execute(
                    '''INSERT INTO payments
                       (user_id, type, method, currency, amount,
                        plan_tier, plan_billing, discount_code_id, discount_amount, prorata_credit,
                        sender_name, note, proof_file, status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')''',
                    (
                        current_user.id, pay_type, pay_method, currency, amount,
                        plan_tier, plan_billing, discount_code_id, discount_amount, prorata_credit,
                        sender_name, note or None, filename,
                    )
                )
                db.commit()
                flash(t('payment.msg_submitted'), 'sukses')
                return redirect(url_for('dashboard.donasi'))
            except Exception as e:
                current_app.logger.error(f"Error processing payment proof: {e}")
                error = t('payment.err_proof_invalid')

        flash(error, 'error')

    payments = db.execute(
        '''SELECT p.*, dc.code AS discount_code
           FROM payments p
           LEFT JOIN discount_codes dc ON p.discount_code_id = dc.id
           WHERE p.user_id = ?
           ORDER BY p.created_at DESC
           LIMIT 20''',
        (current_user.id,)
    ).fetchall()

    plans_list = []
    for pk in PLAN_ORDER:
        p = PLAN_CATALOG[pk]
        q_idr = calculate_upgrade_quote(user_row, pk, currency='IDR')
        q_usd = calculate_upgrade_quote(user_row, pk, currency='USD')
        plans_list.append({
            **p,
            'quote_idr': q_idr,
            'quote_usd': q_usd,
        })

    return render_template(
        'dashboard/donasi.html',
        payments=payments,
        plans=plans_list,
        min_premium=MIN_PREMIUM_AMOUNT,
        min_premium_usd=MIN_PREMIUM_USD,
        default_method=default_method,
        is_premium=is_prem,
        selected_plan_key=request.args.get('plan', 'platinum_annual' if is_prem else 'premium_annual').strip().lower(),
        custom_domain_target=current_app.config.get('CUSTOM_DOMAIN_TARGET', 'fallback.qata.blog'),
    )

@dashboard_bp.route('/bukti-pembayaran/<int:payment_id>')
@login_required
def view_payment_proof(payment_id):
    db = get_db()
    payment = db.execute(
        'SELECT id, user_id, proof_file FROM payments WHERE id = ?',
        (payment_id,)
    ).fetchone()
    if payment is None:
        abort(404)
    if not current_user.is_admin and payment['user_id'] != current_user.id:
        abort(403)

    proof_folder = os.path.join(current_app.instance_path, 'payment_proofs')
    return send_from_directory(proof_folder, payment['proof_file'])

@dashboard_bp.route('/admin/pembayaran')
@login_required
def admin_payments():
    if not current_user.is_admin:
        abort(403)

    status_filter = request.args.get('status', 'pending').strip().lower()
    if status_filter not in ('pending', 'verified', 'rejected', 'all'):
        status_filter = 'pending'

    db = get_db()
    counts_rows = db.execute(
        'SELECT status, COUNT(*) as total FROM payments GROUP BY status'
    ).fetchall()
    counts = {'pending': 0, 'verified': 0, 'rejected': 0}
    for cr in counts_rows:
        if cr['status'] in counts:
            counts[cr['status']] = cr['total']
    counts['all'] = sum(counts.values())

    sum_rows = db.execute(
        '''SELECT CASE WHEN type = 'plan' THEN 'premium' ELSE type END as grp,
                  COALESCE(currency, 'IDR') as currency,
                  COALESCE(SUM(amount), 0) as total
           FROM payments
           WHERE status = 'verified'
           GROUP BY grp, COALESCE(currency, 'IDR')'''
    ).fetchall()
    sums = {'donation_idr': 0, 'donation_usd': 0, 'premium_idr': 0, 'premium_usd': 0}
    for sr in sum_rows:
        key = f"{sr['grp']}_{(sr['currency'] or 'IDR').lower()}"
        if key in sums:
            sums[key] = sr['total']

    base_query = '''SELECT p.*, u.username, u.display_name, u.email, u.is_premium,
                           dc.code AS discount_code
                    FROM payments p
                    JOIN users u ON p.user_id = u.id
                    LEFT JOIN discount_codes dc ON p.discount_code_id = dc.id'''
    if status_filter == 'all':
        rows = db.execute(base_query + ' ORDER BY p.created_at DESC').fetchall()
    else:
        rows = db.execute(
            base_query + ' WHERE p.status = ? ORDER BY p.created_at DESC',
            (status_filter,)
        ).fetchall()

    return render_template(
        'dashboard/admin_pembayaran.html',
        payments=rows,
        status_filter=status_filter,
        counts=counts,
        sums=sums,
    )

@dashboard_bp.route('/admin/pembayaran/<int:payment_id>/review', methods=['POST'])
@login_required
def admin_review_payment(payment_id):
    if not current_user.is_admin:
        abort(403)

    decision = request.form.get('decision', '').strip()
    admin_note = request.form.get('admin_note', '').strip()
    current_filter = request.form.get('current_filter', 'pending').strip()
    if current_filter not in ('pending', 'verified', 'rejected', 'all'):
        current_filter = 'pending'

    if decision not in ('verified', 'rejected', 'pending'):
        flash(t('admin_pay.err_decision'), 'error')
        return redirect(url_for('dashboard.admin_payments', status=current_filter))

    if len(admin_note) > 300:
        flash(t('admin_pay.err_note_len'), 'error')
        return redirect(url_for('dashboard.admin_payments', status=current_filter))

    db = get_db()
    payment = db.execute(
        '''SELECT p.*, u.username, u.plan_tier AS cur_tier, u.plan_billing AS cur_billing,
                  u.plan_expires_at AS cur_expires_at
           FROM payments p
           JOIN users u ON p.user_id = u.id
           WHERE p.id = ?''',
        (payment_id,)
    ).fetchone()
    if payment is None:
        flash(t('admin_pay.err_not_found'), 'error')
        return redirect(url_for('dashboard.admin_payments', status=current_filter))

    if decision == 'verified':
        prev_status = payment['status']
        db.execute(
            '''UPDATE payments
               SET status = 'verified', admin_note = ?, verified_at = CURRENT_TIMESTAMP
               WHERE id = ?''',
            (admin_note or None, payment_id)
        )
        if payment['type'] in ('premium', 'plan'):
            target_tier = (payment['plan_tier'] or 'premium').strip().lower()
            target_billing = (payment['plan_billing'] or 'lifetime').strip().lower()
            new_expires = compute_new_expiry(
                payment['cur_expires_at'],
                payment['cur_tier'],
                payment['cur_billing'],
                target_tier,
                target_billing,
            )
            db.execute(
                '''UPDATE users
                   SET is_premium = 1, can_upload_image = 1,
                       plan_tier = ?, plan_billing = ?, plan_expires_at = ?,
                       plan_reminder_stage = 0,
                       premium_since = COALESCE(premium_since, CURRENT_TIMESTAMP)
                   WHERE id = ?''',
                (target_tier, target_billing, new_expires, payment['user_id'])
            )
            if payment['discount_code_id'] and prev_status != 'verified':
                db.execute(
                    'UPDATE discount_codes SET used_count = used_count + 1 WHERE id = ?',
                    (payment['discount_code_id'],)
                )
            db.commit()
            custom_domain_cache.invalidate()
            update_sitemap()
            flash(t('admin_pay.msg_premium_ok', username=payment['username']), 'sukses')
            return redirect(url_for('dashboard.admin_payments', status=current_filter))
        db.commit()
        flash(t('admin_pay.msg_donation_ok', username=payment['username']), 'sukses')
    else:
        db.execute(
            '''UPDATE payments
               SET status = ?, admin_note = ?, verified_at = NULL
               WHERE id = ?''',
            (decision, admin_note or None, payment_id)
        )
        db.commit()
        msg_key = 'admin_pay.msg_rejected' if decision == 'rejected' else 'admin_pay.msg_reopened'
        flash(t(msg_key, username=payment['username']), 'sukses')

    return redirect(url_for('dashboard.admin_payments', status=current_filter))


# ─── Custom Domain (Pengguna Platinum) ─────────────────────────────────────────

def _extract_cf_ssl_info(cf_data):
    if not isinstance(cf_data, dict):
        return {'status': 'unknown', 'ssl_status': 'unknown', 'txt_name': None, 'txt_value': None}
    ssl = cf_data.get('ssl') or {}
    txt_name = None
    txt_value = None
    val_records = ssl.get('validation_records') or []
    if val_records and isinstance(val_records[0], dict):
        txt_name = val_records[0].get('txt_name')
        txt_value = val_records[0].get('txt_value')
    if not txt_name:
        ownership = cf_data.get('ownership_verification') or {}
        if ownership.get('type') == 'txt':
            txt_name = ownership.get('name')
            txt_value = ownership.get('value')
    return {
        'status': cf_data.get('status') or 'pending',
        'ssl_status': ssl.get('status') or 'pending_validation',
        'txt_name': txt_name,
        'txt_value': txt_value,
    }


@dashboard_bp.route('/domain', methods=['GET', 'POST'])
@login_required
def custom_domain():
    db = get_db()
    user_row = _get_user_plan_row(db, current_user.id)
    entitled = user_has_custom_domain_entitlement(user_row)
    target_cname = current_app.config.get('CUSTOM_DOMAIN_TARGET', 'fallback.qata.blog')
    cf_ready = cf_is_configured(current_app.config)

    if request.method == 'POST':
        if not entitled:
            flash(t('domain.err_platinum_required'), 'error')
            return redirect(url_for('dashboard.custom_domain'))

        raw_domain = request.form.get('custom_domain', '').strip()
        base_domain = current_app.config.get('BASE_DOMAIN', 'qata.blog')
        domain, err_code = validate_custom_domain(raw_domain, base_domain=base_domain)
        if err_code:
            flash(t(f'domain.err_{err_code}'), 'error')
            return redirect(url_for('dashboard.custom_domain'))

        existing = db.execute(
            'SELECT id FROM users WHERE custom_domain = ? AND id != ?',
            (domain, current_user.id)
        ).fetchone()
        if existing:
            flash(t('domain.err_taken'), 'error')
            return redirect(url_for('dashboard.custom_domain'))

        old_cf_id = user_row['custom_domain_cf_id'] if user_row else None
        old_domain = user_row['custom_domain'] if user_row else None
        if old_domain and old_domain != domain and old_cf_id and cf_ready:
            cf_delete_custom_hostname(
                old_cf_id,
                current_app.config.get('CF_ZONE_ID'),
                current_app.config.get('CF_API_TOKEN'),
            )

        cf_id = None
        token = None
        if cf_ready:
            cf_res = cf_create_custom_hostname(
                domain,
                current_app.config.get('CF_ZONE_ID'),
                current_app.config.get('CF_API_TOKEN'),
            )
            if not cf_res['ok']:
                flash(t('domain.err_cf_api', msg=cf_res['error'] or 'error'), 'error')
                return redirect(url_for('dashboard.custom_domain'))
            info = _extract_cf_ssl_info(cf_res['data'])
            cf_id = (cf_res['data'] or {}).get('id')
            if info['txt_name'] and info['txt_value']:
                token = f"{info['txt_name']}|{info['txt_value']}"

        db.execute(
            '''UPDATE users
               SET custom_domain = ?, custom_domain_verified = 0,
                   custom_domain_token = ?, custom_domain_cf_id = ?,
                   custom_domain_verified_at = NULL
               WHERE id = ?''',
            (domain, token, cf_id, current_user.id)
        )
        db.commit()
        if old_domain:
            custom_domain_cache.invalidate(old_domain)
        custom_domain_cache.invalidate(domain)
        flash(t('domain.msg_saved', domain=domain), 'sukses')
        return redirect(url_for('dashboard.custom_domain'))

    txt_name = None
    txt_value = None
    if user_row and user_row['custom_domain_token'] and '|' in user_row['custom_domain_token']:
        txt_name, txt_value = user_row['custom_domain_token'].split('|', 1)

    return render_template(
        'dashboard/domain.html',
        entitled=entitled,
        domain_user=user_row,
        target_cname=target_cname,
        txt_name=txt_name,
        txt_value=txt_value,
        cf_ready=cf_ready,
        check_result=None,
        cf_status=None,
    )


@dashboard_bp.route('/domain/cek', methods=['POST'])
@login_required
def custom_domain_check():
    db = get_db()
    user_row = _get_user_plan_row(db, current_user.id)
    entitled = user_has_custom_domain_entitlement(user_row)
    if not entitled:
        flash(t('domain.err_platinum_required'), 'error')
        return redirect(url_for('dashboard.custom_domain'))

    domain = (user_row['custom_domain'] or '').strip().lower() if user_row else ''
    if not domain:
        flash(t('domain.err_empty'), 'error')
        return redirect(url_for('dashboard.custom_domain'))

    target_cname = current_app.config.get('CUSTOM_DOMAIN_TARGET', 'fallback.qata.blog')
    txt_name = None
    txt_value = None
    if user_row['custom_domain_token'] and '|' in user_row['custom_domain_token']:
        txt_name, txt_value = user_row['custom_domain_token'].split('|', 1)

    check_result = check_dns_propagation(
        domain, target=target_cname, txt_name=txt_name, txt_value=txt_value
    )
    cf_ready = cf_is_configured(current_app.config)
    cf_status = None
    verified_now = False

    if cf_ready and user_row['custom_domain_cf_id']:
        cf_res = cf_get_custom_hostname(
            user_row['custom_domain_cf_id'],
            current_app.config.get('CF_ZONE_ID'),
            current_app.config.get('CF_API_TOKEN'),
        )
        if cf_res['ok']:
            info = _extract_cf_ssl_info(cf_res['data'])
            cf_status = info
            if info['txt_name'] and info['txt_value'] and not user_row['custom_domain_token']:
                txt_name, txt_value = info['txt_name'], info['txt_value']
                db.execute(
                    'UPDATE users SET custom_domain_token = ? WHERE id = ?',
                    (f'{txt_name}|{txt_value}', current_user.id),
                )
                db.commit()
            if info['status'] == 'active' and info['ssl_status'] == 'active':
                verified_now = True
    elif check_result['dns_ok'] and check_result['txt_ok']:
        verified_now = True

    if verified_now and not user_row['custom_domain_verified']:
        db.execute(
            '''UPDATE users
               SET custom_domain_verified = 1, custom_domain_verified_at = CURRENT_TIMESTAMP
               WHERE id = ?''',
            (current_user.id,),
        )
        db.commit()
        custom_domain_cache.invalidate(domain)
        update_sitemap()
        user_row = _get_user_plan_row(db, current_user.id)
        flash(t('domain.msg_verified', domain=domain), 'sukses')
    elif verified_now:
        flash(t('domain.msg_already_active', domain=domain), 'sukses')
    else:
        flash(t('domain.msg_still_pending'), 'error')

    return render_template(
        'dashboard/domain.html',
        entitled=entitled,
        domain_user=user_row,
        target_cname=target_cname,
        txt_name=txt_name,
        txt_value=txt_value,
        cf_ready=cf_ready,
        check_result=check_result,
        cf_status=cf_status,
    )


@dashboard_bp.route('/domain/hapus', methods=['POST'])
@login_required
def custom_domain_delete():
    db = get_db()
    user_row = _get_user_plan_row(db, current_user.id)
    if not user_row or not user_row['custom_domain']:
        return redirect(url_for('dashboard.custom_domain'))

    old_domain = user_row['custom_domain']
    old_cf_id = user_row['custom_domain_cf_id']
    if old_cf_id and cf_is_configured(current_app.config):
        cf_delete_custom_hostname(
            old_cf_id,
            current_app.config.get('CF_ZONE_ID'),
            current_app.config.get('CF_API_TOKEN'),
        )

    db.execute(
        '''UPDATE users
           SET custom_domain = NULL, custom_domain_verified = 0,
               custom_domain_token = NULL, custom_domain_cf_id = NULL,
               custom_domain_verified_at = NULL
           WHERE id = ?''',
        (current_user.id,),
    )
    db.commit()
    custom_domain_cache.invalidate(old_domain)
    update_sitemap()
    flash(t('domain.msg_deleted', domain=old_domain), 'sukses')
    return redirect(url_for('dashboard.custom_domain'))


# ─── Admin: Manajemen Custom Domain & Kode Diskon ──────────────────────────────

@dashboard_bp.route('/admin/domain')
@login_required
def admin_domains():
    if not current_user.is_admin:
        abort(403)
    db = get_db()
    rows = db.execute(
        '''SELECT id, username, display_name, email, plan_tier, plan_billing, plan_expires_at,
                  custom_domain, custom_domain_verified, custom_domain_cf_id, custom_domain_verified_at
           FROM users
           WHERE custom_domain IS NOT NULL AND custom_domain != ''
           ORDER BY custom_domain_verified DESC, username ASC'''
    ).fetchall()
    return render_template('dashboard/admin_domain.html', domains=rows)


@dashboard_bp.route('/admin/domain/<int:user_id>/verifikasi', methods=['POST'])
@login_required
def admin_domain_verify(user_id):
    if not current_user.is_admin:
        abort(403)
    db = get_db()
    row = db.execute('SELECT id, username, custom_domain FROM users WHERE id = ?', (user_id,)).fetchone()
    if not row or not row['custom_domain']:
        flash(t('admin.err_user_not_found'), 'error')
        return redirect(url_for('dashboard.admin_domains'))

    db.execute(
        '''UPDATE users
           SET custom_domain_verified = 1, custom_domain_verified_at = CURRENT_TIMESTAMP
           WHERE id = ?''',
        (user_id,),
    )
    db.commit()
    custom_domain_cache.invalidate(row['custom_domain'])
    update_sitemap()
    flash(t('admin_dom.msg_verified', domain=row['custom_domain']), 'sukses')
    return redirect(url_for('dashboard.admin_domains'))


@dashboard_bp.route('/admin/domain/<int:user_id>/hapus', methods=['POST'])
@login_required
def admin_domain_delete(user_id):
    if not current_user.is_admin:
        abort(403)
    db = get_db()
    row = db.execute(
        'SELECT id, username, custom_domain, custom_domain_cf_id FROM users WHERE id = ?',
        (user_id,),
    ).fetchone()
    if not row or not row['custom_domain']:
        flash(t('admin.err_user_not_found'), 'error')
        return redirect(url_for('dashboard.admin_domains'))

    old_domain = row['custom_domain']
    if row['custom_domain_cf_id'] and cf_is_configured(current_app.config):
        cf_delete_custom_hostname(
            row['custom_domain_cf_id'],
            current_app.config.get('CF_ZONE_ID'),
            current_app.config.get('CF_API_TOKEN'),
        )
    db.execute(
        '''UPDATE users
           SET custom_domain = NULL, custom_domain_verified = 0,
               custom_domain_token = NULL, custom_domain_cf_id = NULL,
               custom_domain_verified_at = NULL
           WHERE id = ?''',
        (user_id,),
    )
    db.commit()
    custom_domain_cache.invalidate(old_domain)
    update_sitemap()
    flash(t('admin_dom.msg_deleted', domain=old_domain, username=row['username']), 'sukses')
    return redirect(url_for('dashboard.admin_domains'))


@dashboard_bp.route('/admin/diskon', methods=['GET', 'POST'])
@login_required
def admin_discounts():
    if not current_user.is_admin:
        abort(403)
    db = get_db()

    if request.method == 'POST':
        code = normalize_discount_code(request.form.get('code', ''))
        discount_type = request.form.get('discount_type', 'percent').strip().lower()
        raw_value = request.form.get('discount_value', '').strip().replace(',', '.')
        applicable_list = [p.strip() for p in request.form.getlist('applicable_plans') if p.strip() in PLAN_CATALOG]
        applicable_plans = ','.join(applicable_list) if applicable_list else None
        raw_max_uses = request.form.get('max_uses', '').strip()
        expires_at = request.form.get('expires_at', '').strip() or None

        error = None
        if not code or not re.match(r'^[A-Z0-9_-]{3,32}$', code):
            error = t('admin_disc.err_code')
        elif discount_type not in ('percent', 'fixed_idr', 'fixed_usd'):
            error = t('admin_disc.err_type')

        discount_value = 0
        if error is None:
            try:
                discount_value = float(raw_value)
            except ValueError:
                discount_value = 0
            if discount_value <= 0:
                error = t('admin_disc.err_value')
            elif discount_type == 'percent' and discount_value > 100:
                error = t('admin_disc.err_percent_max')

        max_uses = None
        if error is None and raw_max_uses:
            try:
                max_uses = int(raw_max_uses)
                if max_uses < 1:
                    error = t('admin_disc.err_max_uses')
            except ValueError:
                error = t('admin_disc.err_max_uses')

        if error is None:
            try:
                db.execute(
                    '''INSERT INTO discount_codes
                       (code, discount_type, discount_value, applicable_plans, max_uses, expires_at, is_active)
                       VALUES (?, ?, ?, ?, ?, ?, 1)''',
                    (code, discount_type, discount_value, applicable_plans, max_uses, expires_at),
                )
                db.commit()
                flash(t('admin_disc.msg_created', code=code), 'sukses')
                return redirect(url_for('dashboard.admin_discounts'))
            except sqlite3.IntegrityError:
                error = t('admin_disc.err_duplicate')

        flash(error, 'error')

    codes = db.execute('SELECT * FROM discount_codes ORDER BY created_at DESC').fetchall()
    return render_template('dashboard/admin_diskon.html', codes=codes, plan_order=PLAN_ORDER)


@dashboard_bp.route('/admin/diskon/<int:code_id>/toggle', methods=['POST'])
@login_required
def admin_discount_toggle(code_id):
    if not current_user.is_admin:
        abort(403)
    db = get_db()
    row = db.execute('SELECT id, code, is_active FROM discount_codes WHERE id = ?', (code_id,)).fetchone()
    if row:
        new_val = 0 if row['is_active'] else 1
        db.execute('UPDATE discount_codes SET is_active = ? WHERE id = ?', (new_val, code_id))
        db.commit()
        flash(t('admin_disc.msg_toggled', code=row['code']), 'sukses')
    return redirect(url_for('dashboard.admin_discounts'))


@dashboard_bp.route('/admin/diskon/<int:code_id>/hapus', methods=['POST'])
@login_required
def admin_discount_delete(code_id):
    if not current_user.is_admin:
        abort(403)
    db = get_db()
    row = db.execute('SELECT id, code FROM discount_codes WHERE id = ?', (code_id,)).fetchone()
    if row:
        db.execute('DELETE FROM discount_codes WHERE id = ?', (code_id,))
        db.commit()
        flash(t('admin_disc.msg_deleted', code=row['code']), 'sukses')
    return redirect(url_for('dashboard.admin_discounts'))


THEMES_PER_PAGE = 4


def _paginate_themes(raw_page):
    total_pages = max(1, (len(THEMES) + THEMES_PER_PAGE - 1) // THEMES_PER_PAGE)
    if raw_page is None or raw_page < 1:
        page = 1
    elif raw_page > total_pages:
        page = total_pages
    else:
        page = raw_page
    start = (page - 1) * THEMES_PER_PAGE
    end = start + THEMES_PER_PAGE
    return THEMES[start:end], page, total_pages


@dashboard_bp.route('/tema')
@login_required
def themes():
    active_theme = resolve_theme(getattr(current_user, 'theme_preference', 'light'))
    custom_css = getattr(current_user, 'custom_css', '') or ''
    paginated_themes, page, total_pages = _paginate_themes(
        request.args.get('page', 1, type=int)
    )
    return render_template(
        'dashboard/tema.html',
        themes=paginated_themes,
        page=page,
        total_pages=total_pages,
        active_theme=active_theme,
        custom_css=custom_css,
        max_css_kb=MAX_CUSTOM_CSS_BYTES // 1024,
    )


@dashboard_bp.route('/tema/css', methods=['POST'])
@login_required
def save_custom_css():
    raw_css = request.form.get('custom_css', '')
    cleaned_css, err_key = validate_custom_css(raw_css)
    if err_key:
        active_theme = resolve_theme(getattr(current_user, 'theme_preference', 'light'))
        paginated_themes, page, total_pages = _paginate_themes(
            request.form.get('page', 1, type=int)
        )
        flash(t(err_key, max_kb=MAX_CUSTOM_CSS_BYTES // 1024), 'error')
        return render_template(
            'dashboard/tema.html',
            themes=paginated_themes,
            page=page,
            total_pages=total_pages,
            active_theme=active_theme,
            custom_css=raw_css,
            max_css_kb=MAX_CUSTOM_CSS_BYTES // 1024,
        ), 400

    db = get_db()
    db.execute(
        'UPDATE users SET custom_css = ? WHERE id = ?',
        (cleaned_css or None, current_user.id)
    )
    db.commit()
    flash(t('themes.msg_css_saved' if cleaned_css else 'themes.msg_css_cleared'), 'sukses')
    return redirect(url_for('dashboard.themes'))


@dashboard_bp.route('/tema/css/reset', methods=['POST'])
@login_required
def reset_custom_css():
    db = get_db()
    db.execute('UPDATE users SET custom_css = NULL WHERE id = ?', (current_user.id,))
    db.commit()
    flash(t('themes.msg_css_cleared'), 'sukses')
    return redirect(url_for('dashboard.themes'))


@dashboard_bp.route('/tema/reset', methods=['POST'])
@login_required
def reset_theme():
    db = get_db()
    db.execute(
        "UPDATE users SET theme_preference = 'light', custom_css = NULL WHERE id = ?",
        (current_user.id,)
    )
    db.commit()
    flash(t('themes.msg_reset_default'), 'sukses')
    return redirect(url_for('dashboard.themes'))


@dashboard_bp.route('/tema/terapkan', methods=['POST'])
@login_required
def apply_theme():
    selected = request.form.get('theme', '').strip()
    page = request.form.get('page', 1, type=int)
    redirect_url = (
        url_for('dashboard.themes', page=page)
        if page and page > 1
        else url_for('dashboard.themes')
    )
    if selected not in VALID_THEMES:
        flash(t('profile.err_theme_invalid'), 'error')
        return redirect(redirect_url)

    db = get_db()
    db.execute(
        'UPDATE users SET theme_preference = ? WHERE id = ?',
        (selected, current_user.id)
    )
    db.commit()
    theme_info = get_theme(selected)
    flash(t('themes.msg_applied', name=t(theme_info['name_key'])), 'sukses')
    return redirect(redirect_url)


@dashboard_bp.route('/tema/preview/<theme_id>')
@login_required
def preview_theme(theme_id):
    if theme_id not in VALID_THEMES:
        abort(404)

    db = get_db()
    user = db.execute('SELECT * FROM users WHERE id = ?', (current_user.id,)).fetchone()
    if user is None:
        abort(404)

    recent_posts = db.execute(
        '''SELECT p.*, COUNT(DISTINCT l.id) as like_count
           FROM posts p
           LEFT JOIN likes l ON p.id = l.post_id
           WHERE p.user_id = ? AND p.status = 'published'
           GROUP BY p.id
           ORDER BY COALESCE(p.published_at, p.created_at) DESC
           LIMIT 3''',
        (user['id'],)
    ).fetchall()

    landing_page = db.execute(
        'SELECT * FROM pages WHERE user_id = ? AND type = ?',
        (user['id'], 'landing')
    ).fetchone()

    custom_pages = db.execute(
        'SELECT * FROM pages WHERE user_id = ? AND type = ?',
        (user['id'], 'custom')
    ).fetchall()

    return render_template(
        'public/blog.html',
        user=user,
        recent_posts=recent_posts,
        landing_page=landing_page,
        custom_pages=custom_pages,
        meta_description='',
        page_theme=theme_id,
        is_theme_preview=True,
        preview_theme_info=get_theme(theme_id),
    )


def _unique_slug_for_user(existing_slugs, raw_slug, title):
    base = generate_slug(raw_slug) if raw_slug else generate_slug(title)
    if not base:
        base = f'post-{secrets.token_hex(4)}'
    slug = base
    counter = 2
    while slug in existing_slugs:
        slug = f'{base}-{counter}'
        counter += 1
    existing_slugs.add(slug)
    return slug


@dashboard_bp.route('/impor-ekspor')
@login_required
def import_export():
    db = get_db()
    row = db.execute(
        '''SELECT COUNT(*) as total,
                  SUM(CASE WHEN status = 'published' THEN 1 ELSE 0 END) as published_count,
                  SUM(CASE WHEN status = 'draft' THEN 1 ELSE 0 END) as draft_count
           FROM posts WHERE user_id = ?''',
        (current_user.id,)
    ).fetchone()
    total_posts = (row['total'] or 0) if row else 0
    published_count = (row['published_count'] or 0) if row else 0
    draft_count = (row['draft_count'] or 0) if row else 0

    return render_template(
        'dashboard/impor_ekspor.html',
        total_posts=total_posts,
        published_count=published_count,
        draft_count=draft_count,
    )


@dashboard_bp.route('/impor-ekspor/impor', methods=['POST'])
@login_required
def import_markdown():
    uploaded = request.files.get('file')
    import_status = request.form.get('import_status', 'draft')
    if import_status not in ('draft', 'published'):
        import_status = 'draft'

    if not uploaded or not uploaded.filename:
        flash(t('io.err_no_file'), 'error')
        return redirect(url_for('dashboard.import_export'))

    file_bytes = uploaded.read(MAX_IMPORT_UPLOAD_SIZE + 1)
    if len(file_bytes) > MAX_IMPORT_UPLOAD_SIZE:
        flash(t('io.err_too_large'), 'error')
        return redirect(url_for('dashboard.import_export'))

    error_key_map = {
        'unsupported_ext': 'io.err_unsupported',
        'invalid_zip': 'io.err_invalid_zip',
        'too_large': 'io.err_too_large',
        'too_many_files': 'io.err_too_many_files',
    }
    try:
        sources = extract_markdown_sources(uploaded.filename, file_bytes)
    except ValueError as exc:
        flash(t(error_key_map.get(str(exc), 'io.err_unsupported')), 'error')
        return redirect(url_for('dashboard.import_export'))

    if not sources:
        flash(t('io.err_no_md_found'), 'error')
        return redirect(url_for('dashboard.import_export'))

    db = get_db()
    can_image = user_can_upload_image(db, current_user)
    existing_slugs = {
        r['slug']
        for r in db.execute('SELECT slug FROM posts WHERE user_id = ?', (current_user.id,)).fetchall()
    }

    imported_count = 0
    skipped_empty = 0
    skipped_image = 0

    for fname, raw_text in sources:
        doc = parse_markdown_document(raw_text, fallback_filename=fname)
        if not doc['title'] or not doc['content']:
            skipped_empty += 1
            continue

        content_html = render_markdown(doc['content'])
        if not can_image and _html_has_image(content_html):
            skipped_image += 1
            continue

        slug = _unique_slug_for_user(existing_slugs, doc['slug'], doc['title'])
        reading_time = hitung_waktu_baca(doc['content'])

        if import_status == 'published':
            if doc['date']:
                db.execute(
                    '''INSERT INTO posts (user_id, title, slug, content, content_html, reading_time, status, published_at, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, 'published', ?, ?)''',
                    (current_user.id, doc['title'], slug, doc['content'], content_html, reading_time, doc['date'], doc['date'])
                )
            else:
                db.execute(
                    '''INSERT INTO posts (user_id, title, slug, content, content_html, reading_time, status, published_at)
                       VALUES (?, ?, ?, ?, ?, ?, 'published', CURRENT_TIMESTAMP)''',
                    (current_user.id, doc['title'], slug, doc['content'], content_html, reading_time)
                )
        else:
            if doc['date']:
                db.execute(
                    '''INSERT INTO posts (user_id, title, slug, content, content_html, reading_time, status, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, 'draft', ?)''',
                    (current_user.id, doc['title'], slug, doc['content'], content_html, reading_time, doc['date'])
                )
            else:
                db.execute(
                    '''INSERT INTO posts (user_id, title, slug, content, content_html, reading_time, status)
                       VALUES (?, ?, ?, ?, ?, ?, 'draft')''',
                    (current_user.id, doc['title'], slug, doc['content'], content_html, reading_time)
                )

        imported_count += 1

    if imported_count > 0:
        db.commit()
        if import_status == 'published':
            update_sitemap()

        parts = [t('io.msg_imported', count=imported_count)]
        if skipped_empty > 0:
            parts.append(t('io.msg_skipped_empty', count=skipped_empty))
        if skipped_image > 0:
            parts.append(t('io.msg_skipped_image', count=skipped_image))
        flash(' '.join(parts), 'sukses')
        return redirect(url_for('dashboard.index'))

    if skipped_image > 0 and skipped_empty == 0:
        flash(t('io.err_all_skipped_image'), 'error')
    else:
        flash(t('io.err_nothing_imported'), 'error')
    return redirect(url_for('dashboard.import_export'))


@dashboard_bp.route('/impor-ekspor/ekspor', methods=['POST'])
@login_required
def export_markdown():
    db = get_db()
    posts = db.execute(
        '''SELECT id, title, slug, content, status, published_at, created_at
           FROM posts
           WHERE user_id = ?
           ORDER BY COALESCE(published_at, created_at) DESC, id DESC''',
        (current_user.id,)
    ).fetchall()

    if not posts:
        flash(t('io.err_export_empty'), 'error')
        return redirect(url_for('dashboard.import_export'))

    tmp_zip = tempfile.NamedTemporaryFile(prefix='qata_export_', suffix='.zip', delete=False)
    tmp_zip_path = tmp_zip.name
    tmp_zip.close()

    try:
        used_names = set()
        with zipfile.ZipFile(tmp_zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            for post in posts:
                fname = build_export_filename(post, used_names)
                md_text = format_markdown_export(post)
                zf.writestr(fname, md_text.encode('utf-8'))
    except Exception:
        _safe_remove(tmp_zip_path)
        raise

    ts = datetime.now(WIB).strftime('%Y%m%d_%H%M%S')
    resp = send_file(
        tmp_zip_path,
        as_attachment=True,
        download_name=f'qata_{current_user.username}_{ts}.zip',
        mimetype='application/zip',
    )
    resp.call_on_close(lambda: _safe_remove(tmp_zip_path))
    return _apply_no_store_headers(resp)
