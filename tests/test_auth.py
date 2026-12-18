import hashlib
import json
import re
from unittest.mock import patch

from database import get_db
from tests.base import QataTestCase


class _FakeResendResponse:
    def __init__(self, status=200, payload=None):
        self.status = status
        self._body = json.dumps(payload or {'id': 're_unit_test_1'}).encode('utf-8')

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestAuthFlows(QataTestCase):
    def test_register_invite_only_and_default_pages(self):
        admin_id = self.create_user('admin', 'admin@example.com', is_admin=1)
        with self.app.app_context():
            db = get_db()
            db.execute(
                "INSERT INTO invite_codes (created_by, code, used) VALUES (?, 'INV-OK-123', 0)",
                (admin_id,),
            )
            db.commit()

        # Kode undangan salah ditolak
        bad_resp = self.client.post('/daftar', data={
            'invite_code': 'SALAH-999',
            'username': 'writer1',
            'email': 'writer1@example.com',
            'password': 'password123',
            'agree_terms': '1',
        }, follow_redirects=True)
        self.assertEqual(bad_resp.status_code, 200)
        with self.app.app_context():
            db = get_db()
            self.assertIsNone(db.execute("SELECT id FROM users WHERE username = 'writer1'").fetchone())

        # Kode undangan valid berhasil mendaftar
        ok_resp = self.client.post('/daftar', data={
            'invite_code': 'INV-OK-123',
            'username': 'writer1',
            'email': 'writer1@example.com',
            'password': 'password123',
            'agree_terms': '1',
        }, follow_redirects=False)
        self.assertEqual(ok_resp.status_code, 302)
        self.assertIn('/masuk', ok_resp.headers['Location'])

        with self.app.app_context():
            db = get_db()
            user = db.execute("SELECT id, is_admin FROM users WHERE username = 'writer1'").fetchone()
            self.assertIsNotNone(user)
            self.assertEqual(user['is_admin'], 0)
            invite = db.execute("SELECT used FROM invite_codes WHERE code = 'INV-OK-123'").fetchone()
            self.assertEqual(invite['used'], 1)
            pages = db.execute("SELECT type FROM pages WHERE user_id = ?", (user['id'],)).fetchall()
            self.assertEqual({p['type'] for p in pages}, {'landing', 'tentang'})

    def test_register_closed_mode_blocks_signup(self):
        with self.app.app_context():
            db = get_db()
            db.execute(
                "INSERT OR REPLACE INTO site_settings (key, value) VALUES ('registration_mode', 'closed')"
            )
            db.commit()

        get_resp = self.client.get('/daftar')
        self.assertEqual(get_resp.status_code, 200)

        post_resp = self.client.post('/daftar', data={
            'username': 'blockeduser',
            'email': 'blocked@example.com',
            'password': 'password123',
            'agree_terms': '1',
        })
        self.assertEqual(post_resp.status_code, 200)
        with self.app.app_context():
            db = get_db()
            self.assertIsNone(db.execute("SELECT id FROM users WHERE username = 'blockeduser'").fetchone())

    def test_login_and_rate_limit(self):
        self.create_user('alice', 'alice@example.com', password='correctpassword')

        # 5 kali gagal login
        for _ in range(5):
            r = self.login('alice', 'wrongpassword')
            self.assertEqual(r.status_code, 200)

        # Percobaan ke-6 diblokir oleh rate limit walau password benar
        blocked = self.login('alice', 'correctpassword')
        self.assertEqual(blocked.status_code, 200)
        body = blocked.get_data(as_text=True)
        self.assertTrue('15 menit' in body or '15 minutes' in body)

    def test_forgot_and_reset_password_flow(self):
        self.create_user('alice', 'alice@example.com', password='oldpassword123')

        # Saat RESEND_API_KEY kosong, tampilkan pesan belum aktif
        unconf = self.client.get('/lupa-password')
        self.assertEqual(unconf.status_code, 200)
        unconf_body = unconf.get_data(as_text=True)
        self.assertTrue('belum diaktifkan' in unconf_body or 'not enabled' in unconf_body)

        # Aktifkan RESEND_API_KEY dengan mock HTTP Resend
        self.app.config['RESEND_API_KEY'] = 're_test_secret'
        sent_requests = []

        def fake_urlopen(req, timeout=10):
            sent_requests.append({
                'url': req.full_url,
                'headers': {k.lower(): v for k, v in req.header_items()},
                'body': json.loads(req.data.decode('utf-8')),
            })
            return _FakeResendResponse()

        with patch('urllib.request.urlopen', side_effect=fake_urlopen):
            # Email tidak terdaftar tetap redirect generik (anti-enumerasi)
            unknown = self.client.post('/lupa-password', data={'email': 'unknown@example.com'}, follow_redirects=False)
            self.assertEqual(unknown.status_code, 302)
            self.assertEqual(len(sent_requests), 0)

            # Email terdaftar membuat token hash & mengirim email
            known = self.client.post('/lupa-password', data={'email': 'alice@example.com'}, follow_redirects=False)
            self.assertEqual(known.status_code, 302)
            self.assertEqual(len(sent_requests), 1)

        email_html = sent_requests[0]['body']['html']
        match = re.search(r'/reset-password/([A-Za-z0-9_\-]+)', email_html)
        self.assertIsNotNone(match)
        raw_token = match.group(1)
        token_hash = hashlib.sha256(raw_token.encode('utf-8')).hexdigest()

        with self.app.app_context():
            db = get_db()
            tok = db.execute(
                'SELECT used_at FROM password_reset_tokens WHERE token_hash = ?',
                (token_hash,),
            ).fetchone()
            self.assertIsNotNone(tok)
            self.assertIsNone(tok['used_at'])

        # Halaman reset memiliki header keamanan ketat
        reset_get = self.client.get(f'/reset-password/{raw_token}')
        self.assertEqual(reset_get.status_code, 200)
        self.assertEqual(reset_get.headers.get('Cache-Control'), 'no-store')
        self.assertEqual(reset_get.headers.get('Referrer-Policy'), 'no-referrer')

        # Simpan password baru
        reset_post = self.client.post(f'/reset-password/{raw_token}', data={
            'password': 'newpassword456',
            'password_confirm': 'newpassword456',
        }, follow_redirects=False)
        self.assertEqual(reset_post.status_code, 302)
        self.assertIn('/masuk', reset_post.headers['Location'])

        # Token sekali pakai tidak dapat dipakai ulang
        reuse = self.client.get(f'/reset-password/{raw_token}')
        self.assertEqual(reuse.status_code, 400)

        # Login dengan password baru berhasil
        login_ok = self.login('alice', 'newpassword456')
        self.assertEqual(login_ok.status_code, 302)
        self.assertIn('/dashboard', login_ok.headers['Location'])
