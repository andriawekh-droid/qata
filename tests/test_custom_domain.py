import io
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from PIL import Image

from auth import USERNAME_RESERVED
from custom_domains import (
    cf_create_custom_hostname,
    cf_delete_custom_hostname,
    cf_get_custom_hostname,
    check_dns_propagation,
    custom_domain_cache,
    is_plan_expired,
    normalize_domain,
    validate_custom_domain,
)
from database import get_db, init_db
from plans import (
    calculate_upgrade_quote,
    compute_new_expiry,
    validate_discount_code,
)
from tests.base import QataTestCase


class CustomDomainFoundationTestCase(QataTestCase):
    def _make_platinum_user(
        self,
        username='budi',
        email='budi@example.com',
        custom_domain='blog.budi.id',
        verified=1,
        plan_tier='platinum',
        plan_billing='annual',
        plan_expires_at='2099-12-31',
        is_admin=0,
    ):
        uid = self.create_user(username, email, is_premium=1, is_admin=is_admin)
        with self.app.app_context():
            db = get_db()
            db.execute(
                '''UPDATE users
                   SET plan_tier = ?, plan_billing = ?, plan_expires_at = ?,
                       custom_domain = ?, custom_domain_verified = ?
                   WHERE id = ?''',
                (plan_tier, plan_billing, plan_expires_at, custom_domain, verified, uid),
            )
            db.commit()
        custom_domain_cache.invalidate()
        return uid

    def test_database_migration_and_legacy_premium_lifetime(self):
        uid = self.create_user('lama', 'lama@example.com', is_premium=1)
        with self.app.app_context():
            db = get_db()
            db.execute(
                "UPDATE users SET plan_tier = 'free', plan_billing = 'none' WHERE id = ?",
                (uid,),
            )
            db.commit()

            # Jalankan init_db ulang untuk memastikan migrasi idempoten
            init_db()

            row = db.execute(
                'SELECT plan_tier, plan_billing, plan_expires_at FROM users WHERE id = ?',
                (uid,),
            ).fetchone()
            self.assertEqual(row['plan_tier'], 'premium')
            self.assertEqual(row['plan_billing'], 'lifetime')
            self.assertIsNone(row['plan_expires_at'])

            user_cols = [c['name'] for c in db.execute('PRAGMA table_info(users)').fetchall()]
            for col in (
                'plan_tier', 'plan_billing', 'plan_expires_at',
                'custom_domain', 'custom_domain_verified',
                'custom_domain_token', 'custom_domain_cf_id', 'custom_domain_verified_at',
            ):
                self.assertIn(col, user_cols)

            pay_cols = [c['name'] for c in db.execute('PRAGMA table_info(payments)').fetchall()]
            for col in ('plan_tier', 'plan_billing', 'discount_code_id', 'discount_amount', 'prorata_credit'):
                self.assertIn(col, pay_cols)

            has_discount_tbl = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='discount_codes'"
            ).fetchone()
            self.assertIsNotNone(has_discount_tbl)

            # Indeks unik parsial custom_domain
            self._make_platinum_user('u1', 'u1@example.com', custom_domain='sama.example.org')
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    '''INSERT INTO users (username, email, password, custom_domain)
                       VALUES ('u2', 'u2@example.com', 'hash', 'sama.example.org')'''
                )

    def test_reserved_username_includes_fallback(self):
        self.assertIn('fallback', USERNAME_RESERVED)

    def test_normalize_and_validate_domain(self):
        self.assertEqual(normalize_domain('HTTPS://Blog.Budi.ID:8443/path?a=1#b'), 'blog.budi.id')
        self.assertEqual(normalize_domain('namaku.com.'), 'namaku.com')

        ok, err = validate_custom_domain('blog.namaku.com', 'qata.blog')
        self.assertEqual((ok, err), ('blog.namaku.com', None))

        ok, err = validate_custom_domain('namaku.my.id', 'qata.blog')
        self.assertEqual((ok, err), ('namaku.my.id', None))

        for bad, expected_err in (
            ('', 'empty'),
            ('*.namaku.com', 'wildcard'),
            ('103.169.206.209', 'ip_address'),
            ('localhost', 'reserved'),
            ('foo.localhost', 'reserved'),
            ('foo.local', 'reserved'),
            ('qata.blog', 'own_domain'),
            ('budi.qata.blog', 'own_domain'),
            ('invalid', 'invalid_format'),
            ('-bad.com', 'invalid_format'),
            ('bad-.com', 'invalid_format'),
        ):
            val, code = validate_custom_domain(bad, 'qata.blog')
            self.assertEqual(val, '', msg=f'should reject {bad}')
            self.assertEqual(code, expected_err, msg=f'wrong error for {bad}')

    def test_is_plan_expired(self):
        self.assertFalse(is_plan_expired(None))
        self.assertFalse(is_plan_expired(''))
        self.assertFalse(is_plan_expired('2099-12-31'))
        self.assertTrue(is_plan_expired('2020-01-01'))
        self.assertTrue(is_plan_expired('2020-01-01 00:00:00'))

    def test_custom_domain_routing_and_canonical_redirects(self):
        self.app.config['CUSTOM_DOMAIN_ENABLED'] = True
        self.app.config['SUBDOMAIN_ENABLED'] = True
        uid = self._make_platinum_user('budi', 'budi@example.com', custom_domain='blog.budi.id', verified=1)
        self.create_post(uid, 'Tulisan Pertama', 'tulisan-pertama', 'Halo dunia dari custom domain.')
        with self.app.app_context():
            db = get_db()
            db.execute(
                '''INSERT INTO pages (user_id, type, slug, title, content, content_html)
                   VALUES (?, 'custom', 'kontak', 'Kontak', 'Hubungi saya', '<p>Hubungi saya</p>')''',
                (uid,),
            )
            db.commit()

        # 1. Host asing -> 404
        res_unknown = self.client.get('/', base_url='https://asing.example.net')
        self.assertEqual(res_unknown.status_code, 404)

        # 2. Beranda custom domain -> 200, canonical & HSTS tanpa includeSubDomains
        res_home = self.client.get('/', base_url='https://blog.budi.id')
        self.assertEqual(res_home.status_code, 200)
        html = res_home.get_data(as_text=True)
        self.assertIn('Tulisan Pertama', html)
        self.assertIn('href="https://blog.budi.id/"', html)
        hsts = res_home.headers.get('Strict-Transport-Security', '')
        self.assertIn('max-age=31536000', hsts)
        self.assertNotIn('includeSubDomains', hsts)

        # 3. Post, arsip, tentang, halaman custom, dan RSS
        for path in ('/tulisan-pertama', '/tulisan', '/tentang', '/page/kontak'):
            r = self.client.get(path, base_url='https://blog.budi.id')
            self.assertEqual(r.status_code, 200, msg=f'path failed: {path}')

        res_rss = self.client.get('/rss', base_url='https://blog.budi.id')
        self.assertEqual(res_rss.status_code, 200)
        rss_xml = res_rss.get_data(as_text=True)
        self.assertIn('<link>https://blog.budi.id/</link>', rss_xml)
        self.assertIn('<link>https://blog.budi.id/tulisan-pertama</link>', rss_rss := rss_xml)

        # 4. Rute platform & akun -> 302 ke qata.blog
        for path in ('/dashboard', '/dashboard/profil', '/masuk', '/daftar', '/jelajahi', '/reset-password/abc'):
            r = self.client.get(path, base_url='https://blog.budi.id')
            self.assertEqual(r.status_code, 302, msg=f'path should redirect: {path}')
            self.assertEqual(r.headers.get('Location'), f'https://qata.blog{path}')

        # 5. Path /<username>/... -> 301 ke root custom domain
        r_strip = self.client.get('/budi/tulisan', base_url='https://blog.budi.id')
        self.assertEqual(r_strip.status_code, 301)
        self.assertEqual(r_strip.headers.get('Location'), 'https://blog.budi.id/tulisan')

        # 6. Akses lewat qata.blog/<username> atau <username>.qata.blog -> 301 ke custom domain
        r_main = self.client.get('/budi/tulisan-pertama', base_url='https://qata.blog')
        self.assertEqual(r_main.status_code, 301)
        self.assertEqual(r_main.headers.get('Location'), 'https://blog.budi.id/tulisan-pertama')

        r_sub = self.client.get('/tulisan-pertama', base_url='https://budi.qata.blog')
        self.assertEqual(r_sub.status_code, 301)
        self.assertEqual(r_sub.headers.get('Location'), 'https://blog.budi.id/tulisan-pertama')

        # 7. Landing qata.blog menampilkan tautan ke custom domain
        r_landing = self.client.get('/', base_url='https://qata.blog')
        self.assertEqual(r_landing.status_code, 200)
        self.assertIn('https://blog.budi.id/tulisan-pertama', r_landing.get_data(as_text=True))

    def test_expired_or_non_platinum_custom_domain_rejected(self):
        self.app.config['CUSTOM_DOMAIN_ENABLED'] = True
        self._make_platinum_user(
            'kadaluarsa', 'kadaluarsa@example.com',
            custom_domain='exp.example.org', verified=1,
            plan_tier='platinum', plan_billing='annual', plan_expires_at='2020-01-01',
        )
        self._make_platinum_user(
            'biasa', 'biasa@example.com',
            custom_domain='prem.example.org', verified=1,
            plan_tier='premium', plan_billing='lifetime', plan_expires_at=None,
        )
        self.assertEqual(self.client.get('/', base_url='https://exp.example.org').status_code, 404)
        self.assertEqual(self.client.get('/', base_url='https://prem.example.org').status_code, 404)

    @patch('custom_domains.urllib.request.urlopen')
    def test_cloudflare_api_helpers_mocked(self, mock_urlopen):
        def fake_resp(payload):
            m = MagicMock()
            m.read.return_value = json.dumps(payload).encode('utf-8')
            m.__enter__.return_value = m
            return m

        mock_urlopen.return_value = fake_resp({'success': True, 'result': {'id': 'cf123', 'status': 'pending'}})
        res_create = cf_create_custom_hostname('blog.budi.id', 'zone1', 'tok1')
        self.assertTrue(res_create['ok'])
        self.assertEqual(res_create['data']['id'], 'cf123')

        mock_urlopen.return_value = fake_resp({'success': True, 'result': {'id': 'cf123', 'status': 'active'}})
        res_get = cf_get_custom_hostname('cf123', 'zone1', 'tok1')
        self.assertTrue(res_get['ok'])
        self.assertEqual(res_get['data']['status'], 'active')

        mock_urlopen.return_value = fake_resp({'success': True, 'result': {'id': 'cf123'}})
        res_del = cf_delete_custom_hostname('cf123', 'zone1', 'tok1')
        self.assertTrue(res_del['ok'])

    @patch('custom_domains._doh_query')
    def test_check_dns_propagation_cname_and_txt(self, mock_doh):
        def side_effect(name, rtype, timeout=10):
            if rtype == 'CNAME':
                return ['fallback.qata.blog.']
            if rtype == 'TXT':
                return ['"qata-verify-123"']
            return []

        mock_doh.side_effect = side_effect
        res = check_dns_propagation(
            'blog.budi.id',
            target='fallback.qata.blog',
            txt_name='_qata.blog.budi.id',
            txt_value='qata-verify-123',
        )
        self.assertTrue(res['dns_ok'])
        self.assertEqual(res['match_type'], 'cname')
        self.assertTrue(res['txt_ok'])

    def _make_proof_bytes(self):
        buf = io.BytesIO()
        Image.new('RGB', (10, 10), (100, 150, 200)).save(buf, format='PNG')
        buf.seek(0)
        return buf

    def test_plans_prorata_and_lifetime_upgrade_rules(self):
        now = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
        exp_182 = (now.date() + timedelta(days=182)).isoformat()
        user_prem_annual = {
            'plan_tier': 'premium',
            'plan_billing': 'annual',
            'plan_expires_at': exp_182,
        }

        # Tahunan -> Tahunan: dapat kredit pro-rata sisa ~182/365 * 50000 ≈ 25000
        q_annual = calculate_upgrade_quote(user_prem_annual, 'platinum_annual', currency='IDR', now=now)
        self.assertEqual(q_annual['base_price'], 100000)
        self.assertEqual(q_annual['prorata_credit'], 25000)
        self.assertEqual(q_annual['final_price'], 75000)

        # Masa aktif upgrade Tahunan -> Tahunan = +365 hari dari sekarang
        new_exp = compute_new_expiry(exp_182, 'premium', 'annual', 'platinum', 'annual', now=now)
        self.assertEqual(new_exp, (now.date() + timedelta(days=365)).isoformat())

        # Menuju Sekali Bayar (Lifetime): TIDAK dikurangi pro-rata
        q_life = calculate_upgrade_quote(user_prem_annual, 'platinum_lifetime', currency='IDR', now=now)
        self.assertEqual(q_life['base_price'], 500000)
        self.assertEqual(q_life['prorata_credit'], 0)
        self.assertEqual(q_life['final_price'], 500000)
        self.assertIsNone(compute_new_expiry(exp_182, 'premium', 'annual', 'platinum', 'lifetime', now=now))

    def test_discount_codes_checkout_and_admin_verification(self):
        admin_id = self.create_user('adminq', 'adminq@example.com', is_admin=1)
        user_id = self.create_user('citra', 'citra@example.com')

        # Admin membuat kode diskon 20% khusus platinum_annual
        self.login('adminq')
        r_disc = self.client.post(
            '/dashboard/admin/diskon',
            data={
                'code': 'HEMAT20',
                'discount_type': 'percent',
                'discount_value': '20',
                'applicable_plans': ['platinum_annual'],
                'max_uses': '2',
            },
            follow_redirects=False,
        )
        self.assertEqual(r_disc.status_code, 302)
        self.client.get('/keluar')

        # User login dan cek diskon
        self.login('citra')
        r_bad = self.client.post(
            '/dashboard/donasi/cek-diskon',
            json={'plan_key': 'premium_annual', 'method': 'qris', 'discount_code': 'HEMAT20'},
        )
        self.assertFalse(r_bad.get_json()['ok'])

        r_ok = self.client.post(
            '/dashboard/donasi/cek-diskon',
            json={'plan_key': 'platinum_annual', 'method': 'qris', 'discount_code': 'HEMAT20'},
        )
        data = r_ok.get_json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['quote']['discount_amount'], 20000)
        self.assertEqual(data['quote']['final_price'], 80000)

        # User submit pembayaran dengan nominal diskon 80000
        r_pay = self.client.post(
            '/dashboard/donasi',
            data={
                'type': 'plan',
                'plan_key': 'platinum_annual',
                'method': 'qris',
                'discount_code': 'HEMAT20',
                'amount': '80000',
                'sender_name': 'Citra Dewi',
                'proof': (self._make_proof_bytes(), 'bukti.png'),
            },
            content_type='multipart/form-data',
            follow_redirects=False,
        )
        self.assertEqual(r_pay.status_code, 302)

        with self.app.app_context():
            db = get_db()
            pay = db.execute('SELECT * FROM payments WHERE user_id = ?', (user_id,)).fetchone()
            self.assertIsNotNone(pay)
            self.assertEqual(pay['plan_tier'], 'platinum')
            self.assertEqual(pay['plan_billing'], 'annual')
            self.assertEqual(pay['discount_amount'], 20000)
            pay_id = pay['id']

        # Admin verifikasi pembayaran
        self.client.get('/keluar')
        self.login('adminq')
        r_ver = self.client.post(
            f'/dashboard/admin/pembayaran/{pay_id}/review',
            data={'decision': 'verified', 'current_filter': 'pending'},
            follow_redirects=False,
        )
        self.assertEqual(r_ver.status_code, 302)

        with self.app.app_context():
            db = get_db()
            u = db.execute('SELECT plan_tier, plan_billing, plan_expires_at, is_premium FROM users WHERE id = ?', (user_id,)).fetchone()
            self.assertEqual(u['plan_tier'], 'platinum')
            self.assertEqual(u['plan_billing'], 'annual')
            self.assertEqual(u['is_premium'], 1)
            self.assertIsNotNone(u['plan_expires_at'])
            dc = db.execute("SELECT used_count FROM discount_codes WHERE code = 'HEMAT20'").fetchone()
            self.assertEqual(dc['used_count'], 1)

    @patch('dashboard.check_dns_propagation')
    @patch('dashboard.cf_delete_custom_hostname')
    @patch('dashboard.cf_get_custom_hostname')
    @patch('dashboard.cf_create_custom_hostname')
    def test_custom_domain_dashboard_lifecycle(self, mock_create, mock_get, mock_del, mock_doh):
        self.app.config['CF_ZONE_ID'] = 'zone-test'
        self.app.config['CF_API_TOKEN'] = 'token-test'

        free_id = self.create_user('gratis', 'gratis@example.com')
        plat_id = self._make_platinum_user('dina', 'dina@example.com', custom_domain=None, verified=0)

        # User gratis ditolak saat POST
        self.login('gratis')
        r_locked = self.client.get('/dashboard/domain')
        self.assertEqual(r_locked.status_code, 200)
        self.assertIn('Platinum', r_locked.get_data(as_text=True))
        self.client.post('/dashboard/domain', data={'custom_domain': 'blog.gratis.id'})
        with self.app.app_context():
            db = get_db()
            self.assertIsNone(db.execute('SELECT custom_domain FROM users WHERE id = ?', (free_id,)).fetchone()['custom_domain'])
        self.client.get('/keluar')

        # User Platinum hubungkan, cek propagasi, lalu putuskan domain
        mock_create.return_value = {
            'ok': True,
            'data': {
                'id': 'cf-dina-1',
                'status': 'pending',
                'ssl': {
                    'status': 'pending_validation',
                    'validation_records': [{'txt_name': '_acme.dina.id', 'txt_value': 'tok-123'}],
                },
            },
            'error': None,
        }
        self.login('dina')
        r_save = self.client.post('/dashboard/domain', data={'custom_domain': 'dina.id'}, follow_redirects=False)
        self.assertEqual(r_save.status_code, 302)
        mock_create.assert_called_once()

        mock_doh.return_value = {
            'domain': 'dina.id', 'target': 'fallback.qata.blog',
            'dns_ok': True, 'match_type': 'cname',
            'cname_records': ['fallback.qata.blog'], 'a_records': [], 'target_ips': [],
            'txt_ok': True, 'txt_records': ['tok-123'], 'error': None,
        }
        mock_get.return_value = {
            'ok': True,
            'data': {'id': 'cf-dina-1', 'status': 'active', 'ssl': {'status': 'active'}},
            'error': None,
        }
        r_chk = self.client.post('/dashboard/domain/cek')
        self.assertEqual(r_chk.status_code, 200)
        with self.app.app_context():
            db = get_db()
            row = db.execute('SELECT custom_domain, custom_domain_verified FROM users WHERE id = ?', (plat_id,)).fetchone()
            self.assertEqual(row['custom_domain'], 'dina.id')
            self.assertEqual(row['custom_domain_verified'], 1)

        mock_del.return_value = {'ok': True, 'data': {'id': 'cf-dina-1'}, 'error': None}
        r_del = self.client.post('/dashboard/domain/hapus', follow_redirects=False)
        self.assertEqual(r_del.status_code, 302)
        mock_del.assert_called_once()
        with self.app.app_context():
            db = get_db()
            self.assertIsNone(db.execute('SELECT custom_domain FROM users WHERE id = ?', (plat_id,)).fetchone()['custom_domain'])

    @patch('scripts.check_renewals.cf_delete_custom_hostname')
    @patch('scripts.check_renewals.send_renewal_reminder_email')
    @patch('scripts.check_renewals.is_mail_configured', return_value=True)
    def test_renewal_reminders_auto_expire_and_cf_cleanup(self, _mock_mail_cfg, mock_send, mock_cf_del):
        from scripts.check_renewals import run_renewal_check

        mock_send.return_value = (True, 'email-id-1')
        mock_cf_del.return_value = {'ok': True, 'data': {}, 'error': None}

        uid_annual = self._make_platinum_user(
            'eka', 'eka@example.com',
            custom_domain='eka.id', verified=1,
            plan_tier='platinum', plan_billing='annual', plan_expires_at='2027-01-31',
        )
        with self.app.app_context():
            db = get_db()
            db.execute("UPDATE users SET custom_domain_cf_id = 'cf-eka-1' WHERE id = ?", (uid_annual,))
            db.commit()

        uid_life = self._make_platinum_user(
            'fajar', 'fajar@example.com',
            custom_domain='fajar.id', verified=1,
            plan_tier='platinum', plan_billing='lifetime', plan_expires_at=None,
        )

        # H-30: kirim 1x, panggil ulang tidak kirim duplikat
        t_h30 = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
        s1 = run_renewal_check(self.db_path, cf_zone_id='z', cf_api_token='t', now=t_h30)
        self.assertEqual(s1['reminded_30'], 1)
        s1_dup = run_renewal_check(self.db_path, cf_zone_id='z', cf_api_token='t', now=t_h30)
        self.assertEqual(s1_dup['reminded_30'], 0)

        # H-7
        t_h7 = datetime(2027, 1, 24, 12, 0, tzinfo=timezone.utc)
        s2 = run_renewal_check(self.db_path, cf_zone_id='z', cf_api_token='t', now=t_h7)
        self.assertEqual(s2['reminded_7'], 1)

        # H-1
        t_h1 = datetime(2027, 1, 30, 12, 0, tzinfo=timezone.utc)
        s3 = run_renewal_check(self.db_path, cf_zone_id='z', cf_api_token='t', now=t_h1)
        self.assertEqual(s3['reminded_1'], 1)

        # Jatuh tempo (H+0): otomatis turun ke Gratis, tapi cf_id masih disimpan sementara
        t_exp = datetime(2027, 1, 31, 12, 0, tzinfo=timezone.utc)
        s4 = run_renewal_check(self.db_path, cf_zone_id='z', cf_api_token='t', now=t_exp)
        self.assertEqual(s4['expired'], 1)
        mock_cf_del.assert_not_called()
        with self.app.app_context():
            db = get_db()
            u_eka = db.execute('SELECT plan_tier, is_premium, custom_domain_verified, custom_domain_cf_id FROM users WHERE id = ?', (uid_annual,)).fetchone()
            self.assertEqual(u_eka['plan_tier'], 'free')
            self.assertEqual(u_eka['is_premium'], 0)
            self.assertEqual(u_eka['custom_domain_verified'], 0)
            self.assertEqual(u_eka['custom_domain_cf_id'], 'cf-eka-1')

        # H+30: custom hostname Cloudflare dihapus
        t_h30_after = datetime(2027, 3, 2, 12, 0, tzinfo=timezone.utc)
        s5 = run_renewal_check(self.db_path, cf_zone_id='z', cf_api_token='t', now=t_h30_after)
        self.assertEqual(s5['cf_cleaned'], 1)
        mock_cf_del.assert_called_once_with('cf-eka-1', 'z', 't')
        with self.app.app_context():
            db = get_db()
            u_eka = db.execute('SELECT custom_domain, custom_domain_cf_id, plan_expires_at FROM users WHERE id = ?', (uid_annual,)).fetchone()
            self.assertIsNone(u_eka['custom_domain'])
            self.assertIsNone(u_eka['custom_domain_cf_id'])
            self.assertIsNone(u_eka['plan_expires_at'])
            u_fajar = db.execute('SELECT plan_tier, plan_billing, custom_domain_verified FROM users WHERE id = ?', (uid_life,)).fetchone()
            self.assertEqual(u_fajar['plan_tier'], 'platinum')
            self.assertEqual(u_fajar['plan_billing'], 'lifetime')
            self.assertEqual(u_fajar['custom_domain_verified'], 1)

    @patch('dashboard.cf_delete_custom_hostname')
    def test_admin_domains_and_discount_management(self, mock_cf_del):
        self.app.config['CF_ZONE_ID'] = 'zone-a'
        self.app.config['CF_API_TOKEN'] = 'token-a'
        mock_cf_del.return_value = {'ok': True, 'data': {}, 'error': None}

        self.create_user('adminz', 'adminz@example.com', is_admin=1)
        uid = self._make_platinum_user('gita', 'gita@example.com', custom_domain='gita.id', verified=0)
        with self.app.app_context():
            db = get_db()
            db.execute("UPDATE users SET custom_domain_cf_id = 'cf-gita' WHERE id = ?", (uid,))
            db.commit()

        self.login('adminz')
        r_list = self.client.get('/dashboard/admin/domain')
        self.assertEqual(r_list.status_code, 200)
        self.assertIn('gita.id', r_list.get_data(as_text=True))

        self.client.post(f'/dashboard/admin/domain/{uid}/verifikasi')
        with self.app.app_context():
            db = get_db()
            self.assertEqual(db.execute('SELECT custom_domain_verified FROM users WHERE id = ?', (uid,)).fetchone()['custom_domain_verified'], 1)

        self.client.post(f'/dashboard/admin/domain/{uid}/hapus')
        mock_cf_del.assert_called_once()
        with self.app.app_context():
            db = get_db()
            self.assertIsNone(db.execute('SELECT custom_domain FROM users WHERE id = ?', (uid,)).fetchone()['custom_domain'])

        # CRUD kode diskon: buat, toggle, hapus
        self.client.post('/dashboard/admin/diskon', data={'code': 'PROMO10', 'discount_type': 'percent', 'discount_value': '10'})
        with self.app.app_context():
            db = get_db()
            cid = db.execute("SELECT id FROM discount_codes WHERE code = 'PROMO10'").fetchone()['id']
        self.client.post(f'/dashboard/admin/diskon/{cid}/toggle')
        with self.app.app_context():
            db = get_db()
            self.assertEqual(db.execute('SELECT is_active FROM discount_codes WHERE id = ?', (cid,)).fetchone()['is_active'], 0)
        self.client.post(f'/dashboard/admin/diskon/{cid}/hapus')
        with self.app.app_context():
            db = get_db()
            self.assertIsNone(db.execute('SELECT id FROM discount_codes WHERE id = ?', (cid,)).fetchone())
