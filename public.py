import hashlib
import re
import mistune
from flask import Blueprint, render_template, request, abort, jsonify, Response, redirect, url_for, flash, current_app, g
from database import get_db, normalize_search_query, search_posts_fts, format_search_snippet
from analytics import record_page_hit, should_ignore_hit
from i18n import t, get_lang
from themes import resolve_theme, custom_css_hash


def _custom_css_url(user):
    """Bangun URL endpoint custom CSS ber-hash jika user memilikinya."""
    keys = user.keys()
    css = (user['custom_css'] if 'custom_css' in keys else '') or ''
    if not css.strip():
        return None
    blog_url_fn = current_app.jinja_env.globals['blog_url']
    return f"{blog_url_fn(user, '/custom.css')}?v={custom_css_hash(css)}"

def render_markdown(content):
    markdown = mistune.create_markdown(plugins=['strikethrough', 'table'])
    html = markdown(content)
    return re.sub(
        r'<table>(.*?)</table>',
        r'<div class="table-responsive" tabindex="0" role="region" aria-label="Tabel"><table>\1</table></div>',
        html,
        flags=re.DOTALL,
    )

def extract_excerpt(text, max_len=140):
    if not text:
        return ''
    # Hapus blok kode, inline code, dan gambar markdown
    text = re.sub(r'```[\s\S]*?```', '', text)
    text = re.sub(r'`[^`]*`', '', text)
    text = re.sub(r'!\[.*?\]\(.*?\)', '', text)
    # Ganti tautan markdown dengan teks jangkar
    text = re.sub(r'\[(.*?)\]\(.*?\)', r'\1', text)
    # Hapus penanda judul, blockquote, bullet list
    text = re.sub(r'^[#>\-*\d+\.]+\s+', '', text, flags=re.MULTILINE)
    # Hapus karakter pemformatan
    text = re.sub(r'[*_~=]', '', text)
    # Hapus tag HTML jika ada
    text = re.sub(r'<[^>]+>', '', text)
    # Rapikan spasi
    text = ' '.join(text.split())
    if len(text) > max_len:
        return text[:max_len].rsplit(' ', 1)[0] + '...'
    return text

def extract_first_image(text):
    if not text:
        return None
    m = re.search(r'!\[[^\]]*\]\((https?://[^\s)]+|/[^\s)]+)\)', text)
    if m:
        return m.group(1)
    return None

public_bp = Blueprint('public', __name__)

def hash_ip(ip):
    return hashlib.sha256(ip.encode()).hexdigest()

def get_site_setting(db, key, default=''):
    row = db.execute(
        'SELECT value FROM site_settings WHERE key = ?', (key,)
    ).fetchone()
    return row['value'] if row else default

def _check_subdomain_redirect(user, subpath=''):
    """Arahkan URL antara custom domain, subdomain, & path utama sesuai status paket."""
    from custom_domains import user_active_custom_domain

    keys = user.keys()
    is_prem = bool((user['is_premium'] if 'is_premium' in keys else 0) or (user['is_admin'] if 'is_admin' in keys else 0))
    base_domain = current_app.config.get('BASE_DOMAIN', 'qata.blog')
    subdomain_enabled = current_app.config.get('SUBDOMAIN_ENABLED', False)
    custom_domain_enabled = current_app.config.get('CUSTOM_DOMAIN_ENABLED', False)
    sub_user = getattr(g, 'subdomain_user', None)
    cd_host = getattr(g, 'custom_domain_host', None)

    if subpath and not subpath.startswith('/'):
        subpath = '/' + subpath

    active_cd = user_active_custom_domain(user) if custom_domain_enabled else None

    if cd_host:
        if not active_cd:
            if subdomain_enabled and is_prem:
                return redirect(f"https://{user['username']}.{base_domain}{subpath or '/'}", code=302)
            return redirect(f"https://{base_domain}/{user['username']}{subpath}", code=302)
        if cd_host != active_cd:
            return redirect(f"https://{active_cd}{subpath or '/'}", code=301)
        return None

    if active_cd:
        req_host = (request.host or '').split(':')[0].lower()
        if sub_user or req_host == base_domain:
            return redirect(f"https://{active_cd}{subpath or '/'}", code=301)

    if sub_user:
        if not is_prem:
            return redirect(f"https://{base_domain}/{user['username']}{subpath}", code=302)
        if sub_user != user['username']:
            return redirect(f"https://{user['username']}.{base_domain}{subpath or '/'}", code=301)
    elif subdomain_enabled and is_prem:
        req_host = (request.host or '').split(':')[0].lower()
        if req_host == base_domain:
            return redirect(f"https://{user['username']}.{base_domain}{subpath or '/'}", code=301)
    return None

@public_bp.route('/')
def index():
    db = get_db()

    # 3 tulisan terbaru dari semua user (kecuali akun dokumentasi 'docs')
    recent_posts = db.execute(
        '''SELECT p.*, u.username, u.display_name, u.is_premium, u.is_admin,
           u.plan_tier, u.plan_expires_at, u.custom_domain, u.custom_domain_verified,
           COUNT(DISTINCT l.id) as like_count
           FROM posts p
           JOIN users u ON p.user_id = u.id
           LEFT JOIN likes l ON p.id = l.post_id
           WHERE p.status = 'published' AND u.is_active = 1 AND u.username != 'docs'
           GROUP BY p.id
           ORDER BY COALESCE(p.published_at, p.created_at) DESC
           LIMIT 3'''
    ).fetchall()

    lang = get_lang()
    def get_localized_setting(key):
        if lang == 'en':
            val_en = get_site_setting(db, f'{key}_en')
            if val_en:
                return val_en
        return get_site_setting(db, key)

    raw_desc = get_localized_setting('landing_desc')
    settings = {
        'landing_title': get_localized_setting('landing_title'),
        'landing_desc': render_markdown(raw_desc),
        'landing_features': render_markdown(get_localized_setting('landing_features')),
        'landing_cta': get_localized_setting('landing_cta'),
        'landing_brand_sub': get_localized_setting('landing_brand_sub'),
    }
    meta_description = extract_excerpt(raw_desc, max_len=155) or t('landing.meta_default')

    footer_link_specs = (
        ('footer_terms_url', t('footer.terms')),
        ('footer_privacy_url', t('footer.privacy')),
        ('footer_docs_url', t('footer.docs')),
        ('footer_roadmap_url', t('footer.roadmap')),
    )
    footer_links = []
    for key, label in footer_link_specs:
        url_val = get_site_setting(db, key).strip()
        if url_val and (url_val.startswith(('http://', 'https://', '/')) and not url_val.startswith('//')):
            footer_links.append({'url': url_val, 'label': label})

    record_page_hit(db, '/', 'home')

    return render_template('public/index.html',
                           recent_posts=recent_posts,
                           settings=settings,
                           footer_links=footer_links,
                           meta_description=meta_description)

@public_bp.route('/jelajahi')
@public_bp.route('/discover')
@public_bp.route('/explore')
def explore():
    db = get_db()
    current_filter = request.args.get('filter', 'acak').lower()
    if current_filter not in ('acak', 'terbaru', 'populer'):
        current_filter = 'acak'

    page = request.args.get('page', 1, type=int)
    if page < 1:
        page = 1
    per_page = 15

    q = normalize_search_query(request.args.get('q', ''))
    total_results = None

    if q:
        posts, total_items = search_posts_fts(
            db, q,
            published_only=True,
            exclude_docs=True,
            limit=per_page,
            offset=(page - 1) * per_page,
        )
        total_results = total_items
        total_pages = max(1, (total_items + per_page - 1) // per_page)
    else:
        base_from = '''
            FROM posts p
            JOIN users u ON p.user_id = u.id
            LEFT JOIN likes l ON p.id = l.post_id
            WHERE p.status = 'published' AND u.is_active = 1 AND u.username != 'docs'
            GROUP BY p.id
        '''

        total_pages = 1
        if current_filter == 'acak':
            # Postingan acak dari para penulis di Qata
            posts = db.execute(
                f'''SELECT p.*, u.username, u.display_name, u.is_premium, u.is_admin,
                          u.plan_tier, u.plan_expires_at, u.custom_domain, u.custom_domain_verified,
                          COUNT(DISTINCT l.id) as like_count
                   {base_from}
                   ORDER BY RANDOM()
                   LIMIT 20'''
            ).fetchall()
        elif current_filter == 'terbaru':
            count_row = db.execute(
                f'''SELECT COUNT(*) as total FROM (
                    SELECT p.id {base_from}
                )'''
            ).fetchone()
            total_items = count_row['total'] if count_row else 0
            total_pages = max(1, (total_items + per_page - 1) // per_page)
            offset = (page - 1) * per_page

            posts = db.execute(
                f'''SELECT p.*, u.username, u.display_name, u.is_premium, u.is_admin,
                          u.plan_tier, u.plan_expires_at, u.custom_domain, u.custom_domain_verified,
                          COUNT(DISTINCT l.id) as like_count
                   {base_from}
                   ORDER BY COALESCE(p.published_at, p.created_at) DESC
                   LIMIT ? OFFSET ?''',
                (per_page, offset)
            ).fetchall()
        else:  # populer
            count_row = db.execute(
                f'''SELECT COUNT(*) as total FROM (
                    SELECT p.id {base_from}
                )'''
            ).fetchone()
            total_items = count_row['total'] if count_row else 0
            total_pages = max(1, (total_items + per_page - 1) // per_page)
            offset = (page - 1) * per_page

            posts = db.execute(
                f'''SELECT p.*, u.username, u.display_name, u.is_premium, u.is_admin,
                          u.plan_tier, u.plan_expires_at, u.custom_domain, u.custom_domain_verified,
                          COUNT(DISTINCT l.id) as like_count
                   {base_from}
                   ORDER BY like_count DESC, COALESCE(p.published_at, p.created_at) DESC
                   LIMIT ? OFFSET ?''',
                (per_page, offset)
            ).fetchall()

    posts_data = []
    for p in posts:
        item = dict(p)
        keys = p.keys()
        if q and 'match_snippet' in keys and p['match_snippet'] and '[[H]]' in p['match_snippet']:
            item['snippet_html'] = format_search_snippet(p['match_snippet'])
            item['excerpt'] = ''
        else:
            item['snippet_html'] = None
            item['excerpt'] = extract_excerpt(p['content'] if 'content' in keys else '')
        posts_data.append(item)

    record_page_hit(db, '/jelajahi', 'explore')

    return render_template(
        'public/explore.html',
        posts=posts_data,
        current_filter=current_filter,
        page=page,
        total_pages=total_pages,
        q=q,
        total_results=total_results,
        meta_description=t('explore.meta_desc')
    )

@public_bp.route('/jelajahi/acak')
@public_bp.route('/discover/random')
def random_post():
    db = get_db()
    row = db.execute(
        '''SELECT p.slug, u.username
           FROM posts p
           JOIN users u ON p.user_id = u.id
           WHERE p.status = 'published' AND u.is_active = 1 AND u.username != 'docs'
           ORDER BY RANDOM()
           LIMIT 1'''
    ).fetchone()

    if row:
        return redirect(url_for('public.post_detail', username=row['username'], slug=row['slug']))
    flash(t('explore.no_published'), 'info')
    return redirect(url_for('public.explore'))

@public_bp.route('/<username>')
def user_blog(username):
    db = get_db()
    user = db.execute(
        'SELECT * FROM users WHERE username = ? AND is_active = 1',
        (username,)
    ).fetchone()

    if user is None:
        abort(404)

    redir = _check_subdomain_redirect(user, '')
    if redir:
        return redir

    # 3 tulisan terbaru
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

    # Ambil page landing user kalau ada
    landing_page = db.execute(
        'SELECT * FROM pages WHERE user_id = ? AND type = ?',
        (user['id'], 'landing')
    ).fetchone()

    # Ambil page custom
    custom_pages = db.execute(
        'SELECT * FROM pages WHERE user_id = ? AND type = ?',
        (user['id'], 'custom')
    ).fetchall()

    raw_bio = (landing_page['content'] if landing_page else '') or user['bio'] or ''
    meta_description = extract_excerpt(raw_bio, max_len=155) or t('blog.meta_default', name=(user['display_name'] or user['username']))

    record_page_hit(db, f"/{user['username']}", 'blog', user_id=user['id'])

    return render_template('public/blog.html',
                           user=user,
                           recent_posts=recent_posts,
                           landing_page=landing_page,
                           custom_pages=custom_pages,
                           meta_description=meta_description,
                           page_theme=resolve_theme(user['theme_preference']),
                           custom_css_url=_custom_css_url(user))

@public_bp.route('/<username>/tulisan')
def user_archive(username):
    db = get_db()
    user = db.execute(
        'SELECT * FROM users WHERE username = ? AND is_active = 1',
        (username,)
    ).fetchone()

    if user is None:
        abort(404)

    redir = _check_subdomain_redirect(user, '/tulisan')
    if redir:
        return redir

    q = normalize_search_query(request.args.get('q', ''))
    page = request.args.get('page', 1, type=int)
    if page is None or page < 1:
        page = 1
    per_page = 20

    archive = {}
    search_results = None
    total_results = 0
    total_pages = 1

    if q:
        search_rows, total_results = search_posts_fts(
            db, q,
            user_id=user['id'],
            published_only=True,
            exclude_docs=False,
            limit=per_page,
            offset=(page - 1) * per_page,
        )
        total_pages = max(1, (total_results + per_page - 1) // per_page)
        if total_results > 0 and page > total_pages:
            page = total_pages
            search_rows, total_results = search_posts_fts(
                db, q,
                user_id=user['id'],
                published_only=True,
                exclude_docs=False,
                limit=per_page,
                offset=(page - 1) * per_page,
            )
        search_results = []
        for post in search_rows:
            item = dict(post)
            keys = post.keys()
            if 'match_snippet' in keys and post['match_snippet'] and '[[H]]' in post['match_snippet']:
                item['snippet_html'] = format_search_snippet(post['match_snippet'])
                item['excerpt'] = ''
            else:
                item['snippet_html'] = None
                item['excerpt'] = extract_excerpt(post['content'] if 'content' in keys else '')
            search_results.append(item)
    else:
        total_items = db.execute(
            "SELECT COUNT(*) FROM posts WHERE user_id = ? AND status = 'published'",
            (user['id'],)
        ).fetchone()[0]
        total_pages = max(1, (total_items + per_page - 1) // per_page)
        if page > total_pages:
            page = total_pages
        offset = (page - 1) * per_page

        posts = db.execute(
            '''SELECT p.*, COUNT(DISTINCT l.id) as like_count
               FROM posts p
               LEFT JOIN likes l ON p.id = l.post_id
               WHERE p.user_id = ? AND p.status = 'published'
               GROUP BY p.id
               ORDER BY COALESCE(p.published_at, p.created_at) DESC
               LIMIT ? OFFSET ?''',
            (user['id'], per_page, offset)
        ).fetchall()

        # Kelompokkan per tahun
        for post in posts:
            year = str(post['published_at'] or post['created_at'])[:4]
            if year not in archive:
                archive[year] = []
            archive[year].append(post)

        # Urutkan tahun terbaru di atas
        archive = dict(sorted(archive.items(), reverse=True))

    custom_pages = db.execute(
        'SELECT * FROM pages WHERE user_id = ? AND type = ?',
        (user['id'], 'custom')
    ).fetchall()

    meta_description = t('archive.meta_desc', name=(user['display_name'] or user['username']))

    record_page_hit(db, f"/{user['username']}/tulisan", 'archive', user_id=user['id'])

    return render_template('public/archive.html',
                           user=user,
                           archive=archive,
                           q=q,
                           page=page,
                           total_pages=total_pages,
                           search_results=search_results,
                           total_results=total_results,
                           custom_pages=custom_pages,
                           meta_description=meta_description,
                           page_theme=resolve_theme(user['theme_preference']),
                           custom_css_url=_custom_css_url(user))

@public_bp.route('/<username>/tentang')
def user_about(username):
    db = get_db()
    user = db.execute(
        'SELECT * FROM users WHERE username = ? AND is_active = 1',
        (username,)
    ).fetchone()

    if user is None:
        abort(404)

    redir = _check_subdomain_redirect(user, '/tentang')
    if redir:
        return redir

    # Ambil page tentang dari tabel pages
    page = db.execute(
        'SELECT * FROM pages WHERE user_id = ? AND type = ?',
        (user['id'], 'tentang')
    ).fetchone()

    # Ambil page custom untuk navigasi
    custom_pages = db.execute(
        'SELECT * FROM pages WHERE user_id = ? AND type = ?',
        (user['id'], 'custom')
    ).fetchall()

    raw_about = (page['content'] if page else '') or user['bio'] or ''
    meta_description = extract_excerpt(raw_about, max_len=155) or t('about.meta_desc', name=(user['display_name'] or user['username']))

    record_page_hit(db, f"/{user['username']}/tentang", 'about', user_id=user['id'])

    return render_template('public/tentang.html',
                           user=user,
                           page=page,
                           custom_pages=custom_pages,
                           meta_description=meta_description,
                           page_theme=resolve_theme(user['theme_preference']),
                           custom_css_url=_custom_css_url(user))

@public_bp.route('/<username>/page/<slug>')
def user_page(username, slug):
    db = get_db()
    user = db.execute(
        'SELECT * FROM users WHERE username = ? AND is_active = 1',
        (username,)
    ).fetchone()

    if user is None:
        abort(404)

    redir = _check_subdomain_redirect(user, f'/page/{slug}')
    if redir:
        return redir

    page = db.execute(
        'SELECT * FROM pages WHERE user_id = ? AND slug = ? AND type = ?',
        (user['id'], slug, 'custom')
    ).fetchone()

    if page is None:
        abort(404)

    # Ambil page custom lain untuk navigasi
    custom_pages = db.execute(
        'SELECT * FROM pages WHERE user_id = ? AND type = ?',
        (user['id'], 'custom')
    ).fetchall()

    meta_description = extract_excerpt(page['content'], max_len=155) or f"{page['title']} — {user['display_name'] or user['username']}"

    record_page_hit(db, f"/{user['username']}/page/{page['slug']}", 'page', user_id=user['id'])

    return render_template('public/page.html',
                           user=user,
                           page=page,
                           custom_pages=custom_pages,
                           meta_description=meta_description,
                           page_theme=resolve_theme(user['theme_preference']),
                           custom_css_url=_custom_css_url(user))

@public_bp.route('/<username>/custom.css')
def user_custom_css(username):
    db = get_db()
    user = db.execute(
        'SELECT username, custom_css, is_active FROM users WHERE username = ? AND is_active = 1',
        (username,)
    ).fetchone()
    if user is None:
        abort(404)

    css = (user['custom_css'] or '').strip()
    resp = Response(css, mimetype='text/css; charset=utf-8')
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    if not css:
        resp.headers['Cache-Control'] = 'no-store'
    elif request.args.get('v') == custom_css_hash(css):
        resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
    else:
        resp.headers['Cache-Control'] = 'public, max-age=300'
    return resp

@public_bp.route('/<username>/<slug>')
def post_detail(username, slug):
    db = get_db()
    user = db.execute(
        'SELECT * FROM users WHERE username = ? AND is_active = 1',
        (username,)
    ).fetchone()

    if user is None:
        abort(404)

    redir = _check_subdomain_redirect(user, f'/{slug}')
    if redir:
        return redir

    post = db.execute(
        '''SELECT p.*, COUNT(DISTINCT l.id) as like_count
           FROM posts p
           LEFT JOIN likes l ON p.id = l.post_id
           WHERE p.user_id = ? AND p.slug = ? AND p.status = 'published'
           GROUP BY p.id''',
        (user['id'], slug)
    ).fetchone()

    if post is None:
        abort(404)

    # Catat kunjungan (abaikan bot, prefetch, dan user yang sedang login)
    if not should_ignore_hit(request):
        db.execute('INSERT INTO page_views (post_id) VALUES (?)', (post['id'],))
        record_page_hit(db, f"/{user['username']}/{post['slug']}", 'post', post_id=post['id'], user_id=user['id'], commit=False)
        db.commit()

    # Cek apakah IP ini sudah like
    ip_hash = hash_ip(request.remote_addr)
    sudah_like = db.execute(
        'SELECT id FROM likes WHERE post_id = ? AND ip_hash = ?',
        (post['id'], ip_hash)
    ).fetchone() is not None

    # Ambil page custom untuk navigasi
    custom_pages = db.execute(
        'SELECT * FROM pages WHERE user_id = ? AND type = ?',
        (user['id'], 'custom')
    ).fetchall()

    # Ambil hingga 3 tulisan lain dari penulis ini untuk internal linking
    other_posts = db.execute(
        '''SELECT p.title, p.slug, p.created_at, p.published_at, p.reading_time,
                  COUNT(DISTINCT l.id) as like_count
           FROM posts p
           LEFT JOIN likes l ON p.id = l.post_id
           WHERE p.user_id = ? AND p.id != ? AND p.status = 'published'
           GROUP BY p.id
           ORDER BY COALESCE(p.published_at, p.created_at) DESC
           LIMIT 3''',
        (user['id'], post['id'])
    ).fetchall()

    meta_description = extract_excerpt(post['content'], max_len=155) or t('post.meta_default', title=post['title'], name=(user['display_name'] or user['username']))
    post_image = extract_first_image(post['content'])
    if post_image and post_image.startswith('/'):
        post_image = request.url_root.rstrip('/') + post_image

    return render_template('public/post.html',
                           user=user,
                           post=post,
                           sudah_like=sudah_like,
                           custom_pages=custom_pages,
                           other_posts=other_posts,
                           meta_description=meta_description,
                           post_image=post_image,
                           page_theme=resolve_theme(user['theme_preference']),
                           custom_css_url=_custom_css_url(user))

@public_bp.route('/like/<int:post_id>', methods=['POST'])
def like_post(post_id):
    db = get_db()
    post = db.execute(
        'SELECT * FROM posts WHERE id = ? AND status = "published"',
        (post_id,)
    ).fetchone()

    if post is None:
        return jsonify({'error': t('post.not_found')}), 404

    ip_hash = hash_ip(request.remote_addr)
    sudah_like = db.execute(
        'SELECT id FROM likes WHERE post_id = ? AND ip_hash = ?',
        (post_id, ip_hash)
    ).fetchone()

    if sudah_like:
        db.execute(
            'DELETE FROM likes WHERE post_id = ? AND ip_hash = ?',
            (post_id, ip_hash)
        )
        db.commit()
        liked = False
    else:
        db.execute(
            'INSERT INTO likes (post_id, ip_hash) VALUES (?, ?)',
            (post_id, ip_hash)
        )
        db.commit()
        liked = True

    total = db.execute(
        'SELECT COUNT(*) FROM likes WHERE post_id = ?',
        (post_id,)
    ).fetchone()[0]

    return jsonify({'liked': liked, 'total': total})

@public_bp.route('/<username>/rss')
def user_rss(username):
    db = get_db()
    user = db.execute(
        'SELECT * FROM users WHERE username = ? AND is_active = 1',
        (username,)
    ).fetchone()

    if user is None:
        abort(404)

    redir = _check_subdomain_redirect(user, '/rss')
    if redir:
        return redir

    posts = db.execute(
        '''SELECT * FROM posts
           WHERE user_id = ? AND status = 'published'
           ORDER BY COALESCE(published_at, created_at) DESC
           LIMIT 20''',
        (user['id'],)
    ).fetchall()

    from custom_domains import user_active_custom_domain
    base_domain = current_app.config.get('BASE_DOMAIN', 'qata.blog')
    subdomain_enabled = current_app.config.get('SUBDOMAIN_ENABLED', False)
    custom_domain_enabled = current_app.config.get('CUSTOM_DOMAIN_ENABLED', False)
    is_prem = bool((user['is_premium'] if 'is_premium' in user.keys() else 0) or user['is_admin'])
    active_cd = user_active_custom_domain(user) if custom_domain_enabled else None
    if active_cd:
        blog_url_root = f"https://{active_cd}"
        blog_url = f"{blog_url_root}/"
    elif (subdomain_enabled or getattr(g, 'subdomain_user', None) == username) and is_prem:
        blog_url_root = f"https://{username}.{base_domain}"
        blog_url = f"{blog_url_root}/"
    else:
        blog_url_root = f"https://{base_domain}/{username}"
        blog_url = blog_url_root

    items = ''
    for post in posts:
        post_url = f"{blog_url_root}/{post['slug']}"
        title = str(post['title']).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        desc = str(post['content_html'] or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        pub_date = str(post['published_at'] or post['created_at'])[:19]

        items += f'''
        <item>
            <title>{title}</title>
            <link>{post_url}</link>
            <guid>{post_url}</guid>
            <description>{desc}</description>
            <pubDate>{pub_date}</pubDate>
        </item>'''

    landing_page = db.execute(
        'SELECT content FROM pages WHERE user_id = ? AND type = ?',
        (user['id'], 'landing')
    ).fetchone()
    raw_desc = (landing_page['content'] if landing_page else '') or user['bio'] or ''
    channel_desc = extract_excerpt(raw_desc, max_len=200)

    display_name = str(user['display_name'] or username).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    bio = channel_desc.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

    rss = f'''<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
    <channel>
        <title>{display_name}</title>
        <link>{blog_url}</link>
        <description>{bio}</description>
        <language>id</language>
        {items}
    </channel>
</rss>'''

    return Response(rss, mimetype='application/rss+xml')

@public_bp.app_errorhandler(404)
def not_found(e):
    return render_template('public/404.html'), 404

@public_bp.app_errorhandler(403)
def forbidden(e):
    return render_template('public/404.html'), 403
