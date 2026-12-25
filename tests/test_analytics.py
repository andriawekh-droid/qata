from datetime import datetime, timedelta, timezone
from unittest.mock import patch, MagicMock
from tests.base import QataTestCase
from database import get_db, backfill_user_analytics_pages
from analytics import get_user_analytics, get_global_analytics, _safe_csv_cell
from i18n import WIB


BROWSER_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0.0.0',
    'Referer': 'https://google.com/search?q=qata',
    'CF-IPCountry': 'ID',
}

MOBILE_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile/15E148',
    'Referer': 'https://t.co/abc',
    'CF-IPCountry': 'SG',
}

BOT_HEADERS = {
    'User-Agent': 'Googlebot/2.1 (+http://www.google.com/bot.html)',
    'CF-IPCountry': 'US',
}


class TestUserAndAdminAnalytics(QataTestCase):
    def test_per_user_recording_and_isolation(self):
        alice_id = self.create_user('alice', 'alice@example.com', is_premium=1)
        bob_id = self.create_user('bob', 'bob@example.com', is_premium=0)
        alice_post = self.create_post(alice_id, 'Tulisan Alice', 'tulisan-alice', 'Satu dua tiga empat lima kata.')
        bob_post = self.create_post(bob_id, 'Tulisan Bob', 'tulisan-bob', 'Halo dunia.')

        # Anonymous visits
        r1 = self.client.get('/alice', headers=BROWSER_HEADERS)
        self.assertEqual(r1.status_code, 200)
        r2 = self.client.get('/alice/tulisan-alice', headers=MOBILE_HEADERS)
        self.assertEqual(r2.status_code, 200)
        r3 = self.client.get('/bob/tulisan-bob', headers=BROWSER_HEADERS)
        self.assertEqual(r3.status_code, 200)
        # Bot visit must be ignored
        self.client.get('/alice/tulisan-alice', headers=BOT_HEADERS)

        with self.app.app_context():
            db = get_db()
            alice_data = get_user_analytics(db, alice_id, range_key='30d', include_details=True)
            bob_data = get_user_analytics(db, bob_id, range_key='30d', include_details=True)

            self.assertEqual(alice_data['period_views'], 2)
            self.assertEqual(bob_data['period_views'], 1)

            # Isolation check: Bob never sees Alice's paths/referrers
            bob_paths = [p['path'] for p in bob_data['top_pages']]
            self.assertEqual(bob_paths, ['/bob/tulisan-bob'])

            # Referrers / countries / devices captured for Alice
            alice_refs = {r['referrer']: r['views'] for r in alice_data['top_referrers']}
            self.assertEqual(alice_refs.get('google.com'), 1)
            self.assertEqual(alice_refs.get('t.co'), 1)
            alice_countries = {c['code']: c['views'] for c in alice_data['top_countries']}
            self.assertEqual(alice_countries.get('ID'), 1)
            self.assertEqual(alice_countries.get('SG'), 1)
            alice_devices = {d['device']: d['views'] for d in alice_data['devices']}
            self.assertEqual(alice_devices.get('desktop'), 1)
            self.assertEqual(alice_devices.get('mobile'), 1)

            # Writing stats check
            self.assertEqual(alice_data['writing_stats']['published_posts'], 1)
            self.assertEqual(alice_data['writing_stats']['total_words'], 6)

            # page_views matches non-bot hits
            alice_pv = db.execute('SELECT COUNT(*) FROM page_views WHERE post_id = ?', (alice_post,)).fetchone()[0]
            bob_pv = db.execute('SELECT COUNT(*) FROM page_views WHERE post_id = ?', (bob_post,)).fetchone()[0]
            self.assertEqual(alice_pv, 1)
            self.assertEqual(bob_pv, 1)

    def test_logged_in_users_and_admin_are_ignored(self):
        author_id = self.create_user('penulis', 'penulis@example.com')
        self.create_user('pembaca', 'pembaca@example.com')
        self.create_user('admin', 'admin@example.com', is_admin=1)
        post_id = self.create_post(author_id, 'Artikel Uji', 'artikel-uji', 'Isi artikel uji.')

        # Logged in as author
        self.login('penulis')
        self.client.get('/penulis/artikel-uji', headers=BROWSER_HEADERS)
        self.client.get('/penulis', headers=BROWSER_HEADERS)
        self.client.get('/keluar')

        # Logged in as another user
        self.login('pembaca')
        self.client.get('/penulis/artikel-uji', headers=BROWSER_HEADERS)
        self.client.get('/jelajahi', headers=BROWSER_HEADERS)
        self.client.get('/keluar')

        # Logged in as admin
        self.login('admin')
        self.client.get('/penulis/artikel-uji', headers=BROWSER_HEADERS)
        self.client.get('/', headers=BROWSER_HEADERS)
        self.client.get('/keluar')

        with self.app.app_context():
            db = get_db()
            self.assertEqual(db.execute('SELECT COUNT(*) FROM page_views WHERE post_id = ?', (post_id,)).fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM analytics_daily_pages').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM analytics_user_daily_pages').fetchone()[0], 0)

        # Now anonymous visitor IS counted
        self.client.get('/penulis/artikel-uji', headers=BROWSER_HEADERS)
        with self.app.app_context():
            db = get_db()
            self.assertEqual(db.execute('SELECT COUNT(*) FROM page_views WHERE post_id = ?', (post_id,)).fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT SUM(views) FROM analytics_daily_pages').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT SUM(views) FROM analytics_user_daily_pages WHERE user_id = ?', (author_id,)).fetchone()[0], 1)

    def test_backfill_from_global_pages(self):
        author_id = self.create_user('sari', 'sari@example.com')
        post_id = self.create_post(author_id, 'Catatan Lama', 'catatan-lama', 'Isi catatan lama.')
        today = datetime.now(WIB).strftime('%Y-%m-%d')

        with self.app.app_context():
            db = get_db()
            db.executemany(
                'INSERT INTO analytics_daily_pages (day, path, page_type, post_id, views) VALUES (?, ?, ?, ?, ?)',
                [
                    (today, '/sari/catatan-lama', 'post', post_id, 12),
                    (today, '/sari', 'blog', None, 7),
                    (today, '/sari/tulisan', 'archive', None, 3),
                    (today, '/', 'home', None, 50),
                    (today, '/jelajahi', 'explore', None, 20),
                ],
            )
            db.execute("DELETE FROM site_settings WHERE key = 'analytics_user_backfill_done'")
            db.commit()

            backfill_user_analytics_pages(db)

            rows = db.execute(
                'SELECT path, page_type, post_id, views FROM analytics_user_daily_pages WHERE user_id = ? ORDER BY path',
                (author_id,),
            ).fetchall()
            result = {r['path']: (r['page_type'], r['post_id'], r['views']) for r in rows}
            self.assertEqual(result['/sari/catatan-lama'], ('post', post_id, 12))
            self.assertEqual(result['/sari'], ('blog', None, 7))
            self.assertEqual(result['/sari/tulisan'], ('archive', None, 3))
            self.assertNotIn('/', result)
            self.assertNotIn('/jelajahi', result)

            # Re-running backfill must be idempotent
            backfill_user_analytics_pages(db)
            total = db.execute(
                'SELECT SUM(views) FROM analytics_user_daily_pages WHERE user_id = ?',
                (author_id,),
            ).fetchone()[0]
            self.assertEqual(total, 22)

    def test_free_vs_premium_statistik_and_csv_access(self):
        free_id = self.create_user('gratis', 'gratis@example.com', is_premium=0)
        prem_id = self.create_user('sultan', 'sultan@example.com', is_premium=1)
        self.create_post(free_id, 'Post Gratis', 'post-gratis', 'Satu dua tiga.')
        self.create_post(prem_id, '=SUM(1,1) Post', 'post-premium', 'Empat lima enam.')
        self.create_post(prem_id, 'Draf Sultan', 'draf-sultan', 'Belum terbit.', status='draft')

        self.client.get('/gratis/post-gratis', headers=BROWSER_HEADERS)
        self.client.get('/sultan/post-premium', headers=MOBILE_HEADERS)

        # Free user sees page + locked teaser, but NOT referrer/country details and gets 403 on CSV
        self.login('gratis')
        resp = self.client.get('/dashboard/statistik')
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn('Post Gratis', html)
        self.assertRegex(html, r'>\s*Draf\s*</span>\s*<span class="sistem-value">0</span>')
        self.assertIn('analytics-locked-box', html)
        self.assertNotIn('google.com', html)

        csv_resp = self.client.get('/dashboard/statistik/ekspor-csv')
        self.assertEqual(csv_resp.status_code, 403)
        self.client.get('/keluar')

        # Premium user sees details + CSV export works and escapes formula injection
        self.login('sultan')
        resp = self.client.get('/dashboard/statistik?range=30d')
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn('=SUM(1,1) Post', html)
        self.assertRegex(html, r'>\s*Draf\s*</span>\s*<span class="sistem-value">1</span>')
        self.assertIn('t.co', html)
        self.assertIn('SG', html)
        self.assertNotIn('analytics-locked-box', html)

        csv_resp = self.client.get('/dashboard/statistik/ekspor-csv?range=30d')
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn('text/csv', csv_resp.headers['Content-Type'])
        body = csv_resp.get_data(as_text=True)
        self.assertTrue(body.startswith('\ufeff'))
        self.assertIn("'=SUM(1,1) Post", body)
        self.assertIn('t.co', body)
        self.assertEqual(_safe_csv_cell('=CMD()'), "'=CMD()")

    def test_admin_enhanced_analytics_and_csv_export(self):
        author_id = self.create_user('budi', 'budi@example.com', display_name='Budi Penulis')
        self.create_user('admin', 'admin@example.com', is_admin=1)
        now_utc = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
        self.create_post(author_id, 'Tulisan Budi', 'tulisan-budi', 'Isi tulisan.', published_at=now_utc)

        # Record traffic split: 1 platform, 2 blog
        self.client.get('/', headers=BROWSER_HEADERS)
        self.client.get('/budi', headers=BROWSER_HEADERS)
        self.client.get('/budi/tulisan-budi', headers=MOBILE_HEADERS)

        today = datetime.now(WIB).date()
        prev_day = (today - timedelta(days=10)).isoformat()
        with self.app.app_context():
            db = get_db()
            # Previous 7d window hit for delta testing
            db.execute(
                "INSERT INTO analytics_daily_pages (day, path, page_type, post_id, views) VALUES (?, '/', 'home', NULL, 2)",
                (prev_day,),
            )
            db.commit()

            ga = get_global_analytics(db, range_key='7d')
            self.assertEqual(ga['period_views'], 3)
            self.assertEqual(ga['views_delta']['prev'], 2)
            self.assertEqual(ga['views_delta']['pct'], 50)
            self.assertEqual(ga['views_delta']['direction'], 'up')
            self.assertEqual(ga['traffic_split']['platform_views'], 1)
            self.assertEqual(ga['traffic_split']['blog_views'], 2)
            self.assertEqual(ga['community_growth']['new_users'], 2)
            self.assertEqual(ga['community_growth']['new_posts'], 1)
            self.assertEqual(ga['top_blogs'][0]['username'], 'budi')
            self.assertEqual(ga['top_blogs'][0]['views'], 2)

        # Non-admin blocked from admin CSV export
        self.login('budi')
        self.assertEqual(self.client.get('/dashboard/sistem/ekspor-csv').status_code, 403)
        self.client.get('/keluar')

        # Admin can view /dashboard/sistem and export CSV
        self.login('admin')
        mock_vm = MagicMock(used=512 * 1024 * 1024, total=1024 * 1024 * 1024, percent=50.0)
        mock_disk = MagicMock(used=10 * 1024**3, total=40 * 1024**3, percent=25.0)
        mock_swap = MagicMock(used=0, total=512 * 1024 * 1024, percent=0.0)
        mock_psutil = MagicMock()
        mock_psutil.cpu_percent.return_value = 5.0
        mock_psutil.virtual_memory.return_value = mock_vm
        mock_psutil.disk_usage.return_value = mock_disk
        mock_psutil.swap_memory.return_value = mock_swap
        mock_psutil.boot_time.return_value = datetime.now(WIB).timestamp() - 3600
        with patch.dict('sys.modules', {'psutil': mock_psutil}):
            resp = self.client.get('/dashboard/sistem?range=7d')
            self.assertEqual(resp.status_code, 200)
            html = resp.get_data(as_text=True)
            self.assertIn('Budi Penulis', html)
            self.assertIn('analytics-split-bar', html)
            self.assertIn('/dashboard/sistem/ekspor-csv?range=7d', html)

        csv_resp = self.client.get('/dashboard/sistem/ekspor-csv?range=7d')
        self.assertEqual(csv_resp.status_code, 200)
        body = csv_resp.get_data(as_text=True)
        self.assertTrue(body.startswith('\ufeff'))
        self.assertIn('Top Blogs', body)
        self.assertIn('@budi', body)
        self.assertIn('Traffic Split', body)

    def test_deletion_cleanup(self):
        author_id = self.create_user('dina', 'dina@example.com')
        self.create_user('admin', 'admin@example.com', is_admin=1)
        post_id = self.create_post(author_id, 'Hapus Ini', 'hapus-ini', 'Konten sementara.')

        self.client.get('/dina/hapus-ini', headers=BROWSER_HEADERS)

        # Delete post -> post_id becomes NULL in rollup tables
        self.login('dina')
        self.client.post(f'/dashboard/tulisan/hapus/{post_id}', follow_redirects=False)
        self.client.get('/keluar')

        with self.app.app_context():
            db = get_db()
            self.assertIsNone(
                db.execute('SELECT post_id FROM analytics_daily_pages WHERE path = ?', ('/dina/hapus-ini',)).fetchone()['post_id']
            )
            self.assertIsNone(
                db.execute('SELECT post_id FROM analytics_user_daily_pages WHERE path = ?', ('/dina/hapus-ini',)).fetchone()['post_id']
            )

        # Delete user -> user rollup rows are removed
        self.login('admin')
        self.client.post(f'/dashboard/admin/hapus-user/{author_id}', follow_redirects=False)

        with self.app.app_context():
            db = get_db()
            for tbl in (
                'analytics_user_daily_pages',
                'analytics_user_daily_referrers',
                'analytics_user_daily_countries',
                'analytics_user_daily_devices',
            ):
                cnt = db.execute(f'SELECT COUNT(*) FROM {tbl} WHERE user_id = ?', (author_id,)).fetchone()[0]
                self.assertEqual(cnt, 0)
