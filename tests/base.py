import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('SECRET_KEY', 'test-secret-key-for-qata-unittest')
os.environ.pop('TURNSTILE_SITE_KEY', None)
os.environ.pop('TURNSTILE_SECRET_KEY', None)
os.environ.pop('RESEND_API_KEY', None)

import bcrypt
import app as qata_app_module
from custom_domains import custom_domain_cache
from database import get_db, init_db, ensure_user_default_pages


class QataTestCase(unittest.TestCase):
    """Base test case dengan SQLite sementara yang terisolasi per pengujian."""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = os.path.join(self._tmpdir.name, 'test_qata.db')

        self.app = qata_app_module.app
        self.app.config['DATABASE'] = self.db_path
        self.app.config['TESTING'] = True
        self.app.config['TURNSTILE_SITE_KEY'] = ''
        self.app.config['TURNSTILE_SECRET_KEY'] = ''
        self.app.config['RESEND_API_KEY'] = ''
        self.app.config['QATA_MAIL_FROM'] = 'Qata <noreply@qata.blog>'
        self.app.config['QATA_MAIL_REPLY_TO'] = ''
        self._orig_subdomain_enabled = self.app.config.get('SUBDOMAIN_ENABLED', False)
        self._orig_custom_domain_enabled = self.app.config.get('CUSTOM_DOMAIN_ENABLED', False)
        self.app.config['SUBDOMAIN_ENABLED'] = False
        self.app.config['CUSTOM_DOMAIN_ENABLED'] = False
        custom_domain_cache.invalidate()

        self._sitemap_patcher = patch('dashboard.update_sitemap', return_value=None)
        self._sitemap_patcher.start()

        with self.app.app_context():
            init_db()

        self.client = self.app.test_client()

    def tearDown(self):
        self.app.config['SUBDOMAIN_ENABLED'] = self._orig_subdomain_enabled
        self.app.config['CUSTOM_DOMAIN_ENABLED'] = self._orig_custom_domain_enabled
        custom_domain_cache.invalidate()
        self._sitemap_patcher.stop()
        self._tmpdir.cleanup()

    def create_user(
        self,
        username,
        email,
        password='password123',
        is_admin=0,
        is_active=1,
        is_premium=0,
        can_upload_image=0,
        display_name=None,
    ):
        hashed = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        with self.app.app_context():
            db = get_db()
            cur = db.execute(
                '''INSERT INTO users
                   (username, email, password, display_name, is_admin, is_active, is_premium, can_upload_image)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                (
                    username,
                    email,
                    hashed,
                    display_name or username,
                    is_admin,
                    is_active,
                    is_premium,
                    can_upload_image,
                ),
            )
            user_id = cur.lastrowid
            ensure_user_default_pages(db, user_id)
            db.commit()
            return user_id

    def login(self, username, password='password123'):
        return self.client.post(
            '/masuk',
            data={'username': username, 'password': password},
            follow_redirects=False,
        )

    def create_post(self, user_id, title, slug, content, status='published', published_at='2026-12-10 10:00:00'):
        with self.app.app_context():
            db = get_db()
            from dashboard import render_markdown, hitung_waktu_baca
            content_html = render_markdown(content)
            reading_time = hitung_waktu_baca(content)
            if status == 'published':
                cur = db.execute(
                    '''INSERT INTO posts (user_id, title, slug, content, content_html, reading_time, status, published_at)
                       VALUES (?, ?, ?, ?, ?, ?, 'published', ?)''',
                    (user_id, title, slug, content, content_html, reading_time, published_at),
                )
            else:
                cur = db.execute(
                    '''INSERT INTO posts (user_id, title, slug, content, content_html, reading_time, status)
                       VALUES (?, ?, ?, ?, ?, ?, 'draft')''',
                    (user_id, title, slug, content, content_html, reading_time),
                )
            post_id = cur.lastrowid
            db.commit()
            return post_id
