import html
import re
import sqlite3
from flask import current_app, g
from markupsafe import Markup

MAX_SEARCH_QUERY_LEN = 80
MAX_SEARCH_TERMS = 8

def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(
            current_app.config['DATABASE']
        )
        g.db.text_factory = lambda b: b.decode('utf-8', errors='replace')
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA journal_mode=WAL")
    return g.db

def close_db(e=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()

def init_db():
    db = get_db()
    fts_existed = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='posts_fts'"
    ).fetchone() is not None
    db.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            display_name TEXT,
            bio TEXT,
            website TEXT,
            twitter TEXT,
            instagram TEXT,
            threads TEXT,
            letterbird TEXT,
            is_admin INTEGER DEFAULT 0,
            is_active INTEGER DEFAULT 1,
            can_upload_image INTEGER NOT NULL DEFAULT 0,
            is_premium INTEGER NOT NULL DEFAULT 0,
            premium_since TIMESTAMP,
            plan_tier TEXT NOT NULL DEFAULT 'free',
            plan_billing TEXT NOT NULL DEFAULT 'none',
            plan_expires_at TEXT,
            plan_reminder_stage INTEGER NOT NULL DEFAULT 0,
            custom_domain TEXT,
            custom_domain_verified INTEGER NOT NULL DEFAULT 0,
            custom_domain_token TEXT,
            custom_domain_cf_id TEXT,
            custom_domain_verified_at TEXT,
            theme_preference TEXT NOT NULL DEFAULT 'light',
            custom_css TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS invite_codes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_by INTEGER NOT NULL,
            code TEXT UNIQUE NOT NULL,
            used INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (created_by) REFERENCES users (id)
        );

        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            slug TEXT NOT NULL,
            content TEXT NOT NULL,
            content_html TEXT,
            reading_time INTEGER DEFAULT 1,
            status TEXT DEFAULT 'draft',
            published_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id),
            UNIQUE(user_id, slug)
        );

        CREATE TABLE IF NOT EXISTS page_views (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id INTEGER NOT NULL,
            viewed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (post_id) REFERENCES posts (id)
        );

        CREATE TABLE IF NOT EXISTS likes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id INTEGER NOT NULL,
            ip_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (post_id) REFERENCES posts (id),
            UNIQUE(post_id, ip_hash)
        );

        CREATE TABLE IF NOT EXISTS pages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            type TEXT NOT NULL,
            slug TEXT,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            content_html TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id),
            UNIQUE(user_id, type),
            UNIQUE(user_id, slug)
        );

        CREATE TABLE IF NOT EXISTS site_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key TEXT UNIQUE NOT NULL,
            value TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS register_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ip_hash TEXT NOT NULL,
            success INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_register_attempts_ip
            ON register_attempts (ip_hash, created_at);

        CREATE TABLE IF NOT EXISTS login_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ip_hash TEXT NOT NULL,
            username TEXT,
            success INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_login_attempts_ip
            ON login_attempts (ip_hash, created_at);

        CREATE INDEX IF NOT EXISTS idx_login_attempts_user
            ON login_attempts (username, created_at);

        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            type TEXT NOT NULL,
            method TEXT NOT NULL DEFAULT 'qris',
            currency TEXT NOT NULL DEFAULT 'IDR',
            amount NUMERIC NOT NULL,
            plan_tier TEXT,
            plan_billing TEXT,
            discount_code_id INTEGER,
            discount_amount NUMERIC NOT NULL DEFAULT 0,
            prorata_credit NUMERIC NOT NULL DEFAULT 0,
            sender_name TEXT NOT NULL,
            note TEXT,
            proof_file TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            admin_note TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            verified_at TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS discount_codes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT UNIQUE NOT NULL,
            discount_type TEXT NOT NULL,
            discount_value NUMERIC NOT NULL,
            applicable_plans TEXT,
            max_uses INTEGER,
            used_count INTEGER NOT NULL DEFAULT 0,
            expires_at TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_payments_user
            ON payments (user_id, created_at);

        CREATE INDEX IF NOT EXISTS idx_payments_status
            ON payments (status, created_at);

        CREATE TABLE IF NOT EXISTS analytics_daily_pages (
            day TEXT NOT NULL,
            path TEXT NOT NULL,
            page_type TEXT NOT NULL,
            post_id INTEGER,
            views INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (day, path)
        );

        CREATE INDEX IF NOT EXISTS idx_analytics_pages_day
            ON analytics_daily_pages (day);

        CREATE INDEX IF NOT EXISTS idx_analytics_pages_post
            ON analytics_daily_pages (post_id);

        CREATE TABLE IF NOT EXISTS analytics_daily_referrers (
            day TEXT NOT NULL,
            referrer TEXT NOT NULL,
            views INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (day, referrer)
        );

        CREATE TABLE IF NOT EXISTS analytics_daily_countries (
            day TEXT NOT NULL,
            country TEXT NOT NULL,
            views INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (day, country)
        );

        CREATE TABLE IF NOT EXISTS analytics_daily_devices (
            day TEXT NOT NULL,
            device TEXT NOT NULL,
            views INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (day, device)
        );

        CREATE TABLE IF NOT EXISTS analytics_user_daily_pages (
            user_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            path TEXT NOT NULL,
            page_type TEXT NOT NULL,
            post_id INTEGER,
            views INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, day, path)
        );

        CREATE INDEX IF NOT EXISTS idx_analytics_user_pages_user_day
            ON analytics_user_daily_pages (user_id, day);

        CREATE INDEX IF NOT EXISTS idx_analytics_user_pages_post
            ON analytics_user_daily_pages (post_id);

        CREATE TABLE IF NOT EXISTS analytics_user_daily_referrers (
            user_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            referrer TEXT NOT NULL,
            views INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, day, referrer)
        );

        CREATE INDEX IF NOT EXISTS idx_analytics_user_refs_user_day
            ON analytics_user_daily_referrers (user_id, day);

        CREATE TABLE IF NOT EXISTS analytics_user_daily_countries (
            user_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            country TEXT NOT NULL,
            views INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, day, country)
        );

        CREATE INDEX IF NOT EXISTS idx_analytics_user_countries_user_day
            ON analytics_user_daily_countries (user_id, day);

        CREATE TABLE IF NOT EXISTS analytics_user_daily_devices (
            user_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            device TEXT NOT NULL,
            views INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, day, device)
        );

        CREATE INDEX IF NOT EXISTS idx_analytics_user_devices_user_day
            ON analytics_user_daily_devices (user_id, day);

        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            token_hash TEXT UNIQUE NOT NULL,
            expires_at TIMESTAMP NOT NULL,
            used_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_pw_reset_tokens_user
            ON password_reset_tokens (user_id, created_at);

        CREATE INDEX IF NOT EXISTS idx_pw_reset_tokens_expires
            ON password_reset_tokens (expires_at);

        CREATE TABLE IF NOT EXISTS password_reset_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ip_hash TEXT NOT NULL,
            email_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_pw_reset_attempts_ip
            ON password_reset_attempts (ip_hash, created_at);

        CREATE INDEX IF NOT EXISTS idx_pw_reset_attempts_email
            ON password_reset_attempts (email_hash, created_at);

        CREATE VIRTUAL TABLE IF NOT EXISTS posts_fts USING fts5(
            title,
            content,
            content='posts',
            content_rowid='id',
            tokenize='unicode61 remove_diacritics 2'
        );

        CREATE TRIGGER IF NOT EXISTS posts_ai AFTER INSERT ON posts BEGIN
            INSERT INTO posts_fts(rowid, title, content)
            VALUES (new.id, new.title, new.content);
        END;

        CREATE TRIGGER IF NOT EXISTS posts_ad AFTER DELETE ON posts BEGIN
            INSERT INTO posts_fts(posts_fts, rowid, title, content)
            VALUES('delete', old.id, old.title, old.content);
        END;

        CREATE TRIGGER IF NOT EXISTS posts_au AFTER UPDATE OF title, content ON posts BEGIN
            INSERT INTO posts_fts(posts_fts, rowid, title, content)
            VALUES('delete', old.id, old.title, old.content);
            INSERT INTO posts_fts(rowid, title, content)
            VALUES (new.id, new.title, new.content);
        END;
    ''')
    db.commit()

    should_rebuild = not fts_existed
    if not should_rebuild:
        has_posts = db.execute("SELECT 1 FROM posts LIMIT 1").fetchone() is not None
        has_fts_docs = db.execute("SELECT 1 FROM posts_fts_docsize LIMIT 1").fetchone() is not None
        if has_posts and not has_fts_docs:
            should_rebuild = True
    if should_rebuild:
        db.execute("INSERT INTO posts_fts(posts_fts) VALUES('rebuild')")
        db.commit()

    # Migrasi kolom tambahan pada users jika belum ada
    user_cols = [c['name'] for c in db.execute("PRAGMA table_info(users)").fetchall()]
    if 'can_upload_image' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN can_upload_image INTEGER NOT NULL DEFAULT 0")
        db.execute("UPDATE users SET can_upload_image = 1 WHERE is_admin = 1")
        db.commit()
    if 'is_premium' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN is_premium INTEGER NOT NULL DEFAULT 0")
        db.execute("UPDATE users SET is_premium = 1 WHERE is_admin = 1")
        db.commit()
    if 'premium_since' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN premium_since TIMESTAMP")
        db.commit()
    if 'threads' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN threads TEXT")
        db.commit()
    if 'letterbird' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN letterbird TEXT")
        db.commit()
    if 'custom_css' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN custom_css TEXT")
        db.commit()
    if 'plan_tier' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN plan_tier TEXT NOT NULL DEFAULT 'free'")
        db.commit()
    if 'plan_billing' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN plan_billing TEXT NOT NULL DEFAULT 'none'")
        db.commit()
    if 'plan_expires_at' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN plan_expires_at TEXT")
        db.commit()
    if 'plan_reminder_stage' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN plan_reminder_stage INTEGER NOT NULL DEFAULT 0")
        db.commit()
    if 'custom_domain' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN custom_domain TEXT")
        db.commit()
    if 'custom_domain_verified' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN custom_domain_verified INTEGER NOT NULL DEFAULT 0")
        db.commit()
    if 'custom_domain_token' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN custom_domain_token TEXT")
        db.commit()
    if 'custom_domain_cf_id' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN custom_domain_cf_id TEXT")
        db.commit()
    if 'custom_domain_verified_at' not in user_cols:
        db.execute("ALTER TABLE users ADD COLUMN custom_domain_verified_at TEXT")
        db.commit()

    db.execute(
        '''CREATE UNIQUE INDEX IF NOT EXISTS idx_users_custom_domain
           ON users(custom_domain) WHERE custom_domain IS NOT NULL'''
    )
    # Migrasi idempoten pengguna Premium lama & Admin ke skema Premium Sekali Bayar (Lifetime)
    db.execute(
        '''UPDATE users
           SET plan_tier = 'premium', plan_billing = 'lifetime', plan_expires_at = NULL
           WHERE (is_premium = 1 OR is_admin = 1)
             AND (plan_tier IS NULL OR plan_tier = 'free')'''
    )
    db.commit()

    # Migrasi kolom tambahan pada payments jika belum ada
    payment_cols = [c['name'] for c in db.execute("PRAGMA table_info(payments)").fetchall()]
    if 'method' not in payment_cols:
        db.execute("ALTER TABLE payments ADD COLUMN method TEXT NOT NULL DEFAULT 'qris'")
        db.commit()
    if 'currency' not in payment_cols:
        db.execute("ALTER TABLE payments ADD COLUMN currency TEXT NOT NULL DEFAULT 'IDR'")
        db.commit()
    if 'plan_tier' not in payment_cols:
        db.execute("ALTER TABLE payments ADD COLUMN plan_tier TEXT")
        db.commit()
    if 'plan_billing' not in payment_cols:
        db.execute("ALTER TABLE payments ADD COLUMN plan_billing TEXT")
        db.commit()
    if 'discount_code_id' not in payment_cols:
        db.execute("ALTER TABLE payments ADD COLUMN discount_code_id INTEGER")
        db.commit()
    if 'discount_amount' not in payment_cols:
        db.execute("ALTER TABLE payments ADD COLUMN discount_amount NUMERIC NOT NULL DEFAULT 0")
        db.commit()
    if 'prorata_credit' not in payment_cols:
        db.execute("ALTER TABLE payments ADD COLUMN prorata_credit NUMERIC NOT NULL DEFAULT 0")
        db.commit()

    # Migrasi kolom published_at pada posts jika belum ada
    post_cols = [c['name'] for c in db.execute("PRAGMA table_info(posts)").fetchall()]
    if 'published_at' not in post_cols:
        db.execute("ALTER TABLE posts ADD COLUMN published_at TIMESTAMP")
        db.execute(
            "UPDATE posts SET published_at = created_at WHERE status = 'published' AND published_at IS NULL"
        )
        db.commit()

    # Isi default site_settings (ID & EN) bila belum ada tanpa menimpa pengaturan existing
    default_settings = [
        ('landing_title', 'Tempat tenang untuk menulis dan dibaca.'),
        ('landing_desc', 'Tanpa pelacak. Tanpa iklan. Tanpa tema yang membingungkan. Hanya halaman kosong, kursor, dan pembaca di seberang sana.'),
        ('landing_features', '- Tampil rapi di perangkat apa pun\n- Halaman ringan, cepat dimuat\n- Tanpa pelacak, iklan, atau skrip\n- Daftar dalam hitungan detik\n- Tulis dengan Markdown sederhana\n- Dibuat agar tetap awet'),
        ('landing_cta', 'Mulai menulis →'),
        ('landing_brand_sub', 'Platform blog yang sederhana, ringan, dan mengutamakan tulisan.'),
        ('landing_title_en', 'A quiet place to write and be read.'),
        ('landing_desc_en', 'No trackers. No ads. No distracting themes. Just a blank page, a cursor, and a reader on the other side.'),
        ('landing_features_en', '- Looks clean on any device\n- Lightweight pages that load fast\n- No trackers, ads, or bloated scripts\n- Sign up in seconds\n- Write in simple Markdown\n- Built to last'),
        ('landing_cta_en', 'Start writing →'),
        ('landing_brand_sub_en', 'A simple, lightweight blogging platform that puts writing first.'),
    ]
    for key, value in default_settings:
        db.execute(
            'INSERT OR IGNORE INTO site_settings (key, value) VALUES (?, ?)',
            (key, value)
        )

    existing_users = db.execute('SELECT id FROM users').fetchall()
    for u in existing_users:
        ensure_user_default_pages(db, u['id'])

    db.commit()

    backfill_done = db.execute(
        "SELECT value FROM site_settings WHERE key = 'analytics_user_backfill_done'"
    ).fetchone()
    if not backfill_done:
        backfill_user_analytics_pages(db)


def backfill_user_analytics_pages(db):
    """Backfill data historis analytics_daily_pages ke analytics_user_daily_pages."""
    # Pass 1: baris dengan post_id yang valid di tabel posts
    db.execute(
        '''INSERT INTO analytics_user_daily_pages (user_id, day, path, page_type, post_id, views)
           SELECT p.user_id, ap.day, ap.path, ap.page_type, ap.post_id, ap.views
           FROM analytics_daily_pages ap
           JOIN posts p ON ap.post_id = p.id
           WHERE ap.post_id IS NOT NULL
           ON CONFLICT(user_id, day, path) DO UPDATE SET
               views = MAX(analytics_user_daily_pages.views, excluded.views),
               post_id = COALESCE(excluded.post_id, analytics_user_daily_pages.post_id)'''
    )

    # Pass 2: halaman blog/arsip/tentang/custom dan post tanpa post_id cocok
    users = db.execute('SELECT id, username FROM users').fetchall()
    username_map = {u['username'].lower(): u['id'] for u in users if u['username']}
    rows = db.execute(
        '''SELECT day, path, page_type, post_id, views
           FROM analytics_daily_pages
           WHERE page_type NOT IN ('home', 'explore')'''
    ).fetchall()
    for row in rows:
        seg = (row['path'] or '').lstrip('/').split('/', 1)[0].lower()
        uid = username_map.get(seg)
        if uid is not None:
            db.execute(
                '''INSERT OR IGNORE INTO analytics_user_daily_pages
                   (user_id, day, path, page_type, post_id, views)
                   VALUES (?, ?, ?, ?, ?, ?)''',
                (uid, row['day'], row['path'], row['page_type'], row['post_id'], row['views']),
            )

    db.execute(
        "INSERT OR REPLACE INTO site_settings (key, value) VALUES ('analytics_user_backfill_done', '1')"
    )
    db.commit()

def ensure_user_default_pages(db, user_id):
    """Pastikan user memiliki halaman bawaan landing dan tentang."""
    db.execute(
        '''INSERT OR IGNORE INTO pages (user_id, type, slug, title, content, content_html)
           VALUES (?, 'landing', NULL, 'Halaman Utama', '', '')''',
        (user_id,)
    )
    db.execute(
        '''INSERT OR IGNORE INTO pages (user_id, type, slug, title, content, content_html)
           VALUES (?, 'tentang', NULL, 'Tentang', '', '')''',
        (user_id,)
    )

def init_app(app):
    app.teardown_appcontext(close_db)


def normalize_search_query(raw_query):
    """Rapikan teks pencarian dan batasi panjangnya."""
    if not raw_query:
        return ''
    cleaned = ' '.join(str(raw_query).split())
    return cleaned[:MAX_SEARCH_QUERY_LEN].strip()


def build_fts_query(raw_query):
    """Ubah input user menjadi ekspresi FTS5 yang aman dari sintaks error/injeksi."""
    normalized = normalize_search_query(raw_query)
    if not normalized:
        return ''
    tokens = re.findall(r'\w+', normalized, flags=re.UNICODE)[:MAX_SEARCH_TERMS]
    if not tokens:
        return ''
    return ' '.join(f'"{tok}"*' for tok in tokens)


def format_search_snippet(raw_snippet):
    """Bersihkan snippet Markdown dari FTS5 dan sorot kecocokan secara aman (anti-XSS)."""
    if not raw_snippet:
        return Markup('')
    text = str(raw_snippet)
    text = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', text)
    text = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', text)
    text = re.sub(r'(^|\s)[#>]+(?=\s)', r'\1', text)
    text = re.sub(r'[*_`~]', '', text)
    text = ' '.join(text.split())
    escaped = html.escape(text, quote=False)
    highlighted = escaped.replace('[[H]]', '<mark>').replace('[[/H]]', '</mark>')
    return Markup(highlighted)


def search_posts_fts(db, raw_query, user_id=None, published_only=True, exclude_docs=False, limit=15, offset=0):
    """Cari tulisan menggunakan SQLite FTS5 dengan peringkat BM25 dan cuplikan hasil."""
    fts_query = build_fts_query(raw_query)
    if not fts_query:
        return [], 0

    where_clauses = ['posts_fts MATCH ?']
    params = [fts_query]

    if published_only:
        where_clauses.append("p.status = 'published'")
        where_clauses.append('u.is_active = 1')
    if exclude_docs:
        where_clauses.append("u.username != 'docs'")
    if user_id is not None:
        where_clauses.append('p.user_id = ?')
        params.append(user_id)

    where_sql = ' AND '.join(where_clauses)

    try:
        count_row = db.execute(
            f'''SELECT COUNT(*) AS total
                FROM posts_fts
                JOIN posts p ON p.id = posts_fts.rowid
                JOIN users u ON u.id = p.user_id
                WHERE {where_sql}''',
            params,
        ).fetchone()
        total = count_row['total'] if count_row else 0

        rows = db.execute(
            f'''SELECT p.*, u.username, u.display_name, u.is_premium, u.is_admin,
                       u.plan_tier, u.plan_expires_at, u.custom_domain, u.custom_domain_verified,
                       (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) AS like_count,
                       (SELECT COUNT(*) FROM page_views pv WHERE pv.post_id = p.id) AS view_count,
                       snippet(posts_fts, 1, '[[H]]', '[[/H]]', '...', 24) AS match_snippet
                FROM posts_fts
                JOIN posts p ON p.id = posts_fts.rowid
                JOIN users u ON u.id = p.user_id
                WHERE {where_sql}
                ORDER BY bm25(posts_fts, 5.0, 1.0), COALESCE(p.published_at, p.created_at) DESC
                LIMIT ? OFFSET ?''',
            params + [limit, offset],
        ).fetchall()
        return rows, total
    except sqlite3.OperationalError:
        return [], 0

def update_sitemap(app=None):
    from flask import current_app
    from custom_domains import user_active_custom_domain
    import os
    try:
        app_obj = app or current_app._get_current_object()
    except RuntimeError:
        return

    db = get_db()
    base_domain = (app_obj.config.get('BASE_DOMAIN') or os.environ.get('QATA_BASE_DOMAIN', 'qata.blog')).strip().lower()
    subdomain_enabled = bool(app_obj.config.get('SUBDOMAIN_ENABLED', os.environ.get('QATA_SUBDOMAIN_ENABLED', '0').strip().lower() in ('1', 'true', 'yes', 'on')))
    custom_domain_enabled = bool(app_obj.config.get('CUSTOM_DOMAIN_ENABLED', False))
    base_url = f'https://{base_domain}'

    def user_base(row):
        uname = row['username']
        is_prem = bool(row['is_premium'] or row['is_admin'])
        if custom_domain_enabled:
            cd = user_active_custom_domain(row)
            if cd:
                return f'https://{cd}', True
        if subdomain_enabled and is_prem:
            return f'https://{uname}.{base_domain}', True
        return f'{base_url}/{uname}', False

    xml_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    ]

    # Beranda utama & Jelajahi
    xml_lines.append(f'  <url><loc>{base_url}/</loc><changefreq>daily</changefreq><priority>1.0</priority></url>')
    xml_lines.append(f'  <url><loc>{base_url}/jelajahi</loc><changefreq>hourly</changefreq><priority>0.9</priority></url>')

    # Blog & arsip pengguna aktif
    users = db.execute(
        '''SELECT username, is_premium, is_admin, plan_tier, plan_expires_at,
                  custom_domain, custom_domain_verified
           FROM users WHERE is_active = 1'''
    ).fetchall()
    for u in users:
        ub, is_host_root = user_base(u)
        blog_root = f'{ub}/' if is_host_root else ub
        xml_lines.append(f'  <url><loc>{blog_root}</loc><changefreq>daily</changefreq><priority>0.8</priority></url>')
        xml_lines.append(f'  <url><loc>{ub}/tulisan</loc><changefreq>weekly</changefreq><priority>0.6</priority></url>')
        xml_lines.append(f'  <url><loc>{ub}/tentang</loc><changefreq>monthly</changefreq><priority>0.5</priority></url>')

    # Tulisan yang terbit
    posts = db.execute('''
        SELECT p.slug, p.updated_at, p.published_at, p.created_at,
               u.username, u.is_premium, u.is_admin, u.plan_tier, u.plan_expires_at,
               u.custom_domain, u.custom_domain_verified
        FROM posts p
        JOIN users u ON p.user_id = u.id
        WHERE p.status = 'published' AND u.is_active = 1
        ORDER BY COALESCE(p.published_at, p.created_at) DESC
    ''').fetchall()
    for p in posts:
        ub, _ = user_base(p)
        slug = p['slug']
        tgl = str(p['updated_at'] or p['published_at'] or p['created_at'] or '')[:10]
        lastmod = f'<lastmod>{tgl}</lastmod>' if tgl else ''
        xml_lines.append(f'  <url><loc>{ub}/{slug}</loc>{lastmod}<changefreq>monthly</changefreq><priority>0.9</priority></url>')

    # Halaman custom
    pages = db.execute('''
        SELECT pg.slug, pg.updated_at,
               u.username, u.is_premium, u.is_admin, u.plan_tier, u.plan_expires_at,
               u.custom_domain, u.custom_domain_verified
        FROM pages pg
        JOIN users u ON pg.user_id = u.id
        WHERE pg.type = 'custom' AND u.is_active = 1
    ''').fetchall()
    for pg in pages:
        ub, _ = user_base(pg)
        slug = pg['slug']
        tgl = str(pg['updated_at'] or '')[:10]
        lastmod = f'<lastmod>{tgl}</lastmod>' if tgl else ''
        xml_lines.append(f'  <url><loc>{ub}/page/{slug}</loc>{lastmod}<changefreq>monthly</changefreq><priority>0.6</priority></url>')

    xml_lines.append('</urlset>\n')
    xml_content = '\n'.join(xml_lines)

    sitemap_path = os.path.join(app_obj.root_path, 'static', 'sitemap.xml')
    try:
        with open(sitemap_path, 'w', encoding='utf-8') as f:
            f.write(xml_content)
    except Exception as e:
        app_obj.logger.warning(f"Gagal memperbarui sitemap.xml: {e}")
