from database import get_db, build_fts_query, search_posts_fts
from tests.base import QataTestCase


class TestPublishAndSearch(QataTestCase):
    def test_draft_publish_delete_and_image_restriction(self):
        alice_id = self.create_user('alice', 'alice@example.com', is_premium=0, can_upload_image=0)
        login_resp = self.login('alice')
        self.assertEqual(login_resp.status_code, 302)

        # Non-premium tidak boleh menerbitkan tulisan yang menyematkan gambar
        img_resp = self.client.post('/dashboard/tulisan/baru', data={
            'title': 'Tulisan Bergambar',
            'content': 'Halo ![gambar](https://example.com/pic.png)',
            'status': 'published',
        })
        self.assertEqual(img_resp.status_code, 200)
        with self.app.app_context():
            db = get_db()
            self.assertEqual(db.execute('SELECT COUNT(*) FROM posts').fetchone()[0], 0)

        # Buat sebagai draf -> belum tampil di publik
        draft_resp = self.client.post('/dashboard/tulisan/baru', data={
            'title': 'Catatan Senja',
            'content': 'Menulis catatan tenang tentang kopi senja.',
            'status': 'draft',
        }, follow_redirects=False)
        self.assertEqual(draft_resp.status_code, 302)

        with self.app.app_context():
            db = get_db()
            post = db.execute("SELECT id, slug, status, published_at FROM posts WHERE user_id = ?", (alice_id,)).fetchone()
            self.assertIsNotNone(post)
            self.assertEqual(post['status'], 'draft')
            self.assertIsNone(post['published_at'])
            post_id = post['id']
            slug = post['slug']

        self.assertEqual(self.client.get(f'/alice/{slug}').status_code, 404)

        # Terbitkan draf -> published_at terisi & tampil di publik dan RSS
        pub_resp = self.client.post(f'/dashboard/tulisan/edit/{post_id}', data={
            'title': 'Catatan Senja',
            'content': 'Menulis catatan tenang tentang kopi senja.',
            'status': 'published',
        }, follow_redirects=False)
        self.assertEqual(pub_resp.status_code, 302)

        with self.app.app_context():
            db = get_db()
            pub_post = db.execute('SELECT status, published_at FROM posts WHERE id = ?', (post_id,)).fetchone()
            self.assertEqual(pub_post['status'], 'published')
            self.assertIsNotNone(pub_post['published_at'])

        detail_resp = self.client.get(f'/alice/{slug}')
        self.assertEqual(detail_resp.status_code, 200)
        self.assertIn('Catatan Senja', detail_resp.get_data(as_text=True))

        rss_resp = self.client.get('/alice/rss')
        self.assertEqual(rss_resp.status_code, 200)
        self.assertIn('Catatan Senja', rss_resp.get_data(as_text=True))

        # Hapus tulisan -> hilang dari posts & indeks FTS5
        del_resp = self.client.post(f'/dashboard/tulisan/hapus/{post_id}', follow_redirects=False)
        self.assertEqual(del_resp.status_code, 302)
        with self.app.app_context():
            db = get_db()
            self.assertIsNone(db.execute('SELECT id FROM posts WHERE id = ?', (post_id,)).fetchone())
            rows, total = search_posts_fts(db, 'senja', published_only=False)
            self.assertEqual(total, 0)
            self.assertEqual(rows, [])

    def test_fts5_search_routes_ranking_and_xss_safety(self):
        alice_id = self.create_user('alice', 'alice@example.com')
        bob_id = self.create_user('bob', 'bob@example.com')
        docs_id = self.create_user('docs', 'docs@example.com')

        self.create_post(
            alice_id,
            'Menulis dengan Tenang',
            'menulis-tenang',
            'Panduan **tenang** <script>alert(1)</script> menulis harian di Qata.',
            status='published',
            published_at='2026-12-01 10:00:00',
        )
        self.create_post(
            alice_id,
            'Draf Tenang Alice',
            'draf-tenang',
            'Catatan draf tenang belum terbit.',
            status='draft',
        )
        self.create_post(
            bob_id,
            'Catatan Pagi',
            'catatan-pagi',
            'Menikmati kopi sambil membaca tulisan tenang.',
            status='published',
            published_at='2026-12-02 10:00:00',
        )
        self.create_post(
            docs_id,
            'Dokumentasi Tenang',
            'dok-tenang',
            'Halaman dokumentasi tenang.',
            status='published',
            published_at='2026-12-03 10:00:00',
        )

        # Pencarian global di /jelajahi
        explore_resp = self.client.get('/jelajahi?q=tenang')
        self.assertEqual(explore_resp.status_code, 200)
        explore_html = explore_resp.get_data(as_text=True)
        self.assertIn('<meta name="robots" content="noindex, follow">', explore_html)
        self.assertIn('Menulis dengan Tenang', explore_html)
        self.assertIn('Catatan Pagi', explore_html)
        self.assertNotIn('Draf Tenang Alice', explore_html)
        self.assertNotIn('Dokumentasi Tenang', explore_html)
        self.assertIn('<mark>', explore_html)
        self.assertNotIn('<script>alert(1)</script>', explore_html)

        # Pencarian blog penulis di /<username>/tulisan
        archive_resp = self.client.get('/alice/tulisan?q=tenang')
        self.assertEqual(archive_resp.status_code, 200)
        archive_html = archive_resp.get_data(as_text=True)
        self.assertIn('<meta name="robots" content="noindex, follow">', archive_html)
        self.assertIn('Menulis dengan Tenang', archive_html)
        self.assertNotIn('Catatan Pagi', archive_html)
        self.assertNotIn('Draf Tenang Alice', archive_html)

        # Pencarian dashboard penulis (termasuk draf, tanpa tulisan penulis lain)
        self.login('alice')
        dash_resp = self.client.get('/dashboard/?q=tenang')
        self.assertEqual(dash_resp.status_code, 200)
        dash_html = dash_resp.get_data(as_text=True)
        self.assertIn('Menulis dengan Tenang', dash_html)
        self.assertIn('Draf Tenang Alice', dash_html)
        self.assertNotIn('Catatan Pagi', dash_html)

        # Karakter khusus FTS5 tidak menimbulkan error
        for tricky in ('"quote"', 'a-b', 'OR NOT', '???'):
            _ = build_fts_query(tricky)
            r = self.client.get('/jelajahi', query_string={'q': tricky})
            self.assertEqual(r.status_code, 200)
