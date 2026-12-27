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

    def test_archive_pagination_and_search_pagination(self):
        alice_id = self.create_user('alice', 'alice@example.com')

        # Buat 25 tulisan terbit agar melewati batas 20 per halaman
        for i in range(1, 26):
            self.create_post(
                alice_id,
                f'Catatan Pagination {i:02d}',
                f'catatan-pagination-{i:02d}',
                f'Isi tulisan pagination nomor {i:02d} dengan kata kunci seragam.',
                status='published',
                published_at=f'2026-12-{i:02d} 10:00:00',
            )

        # Halaman 1: memuat tulisan terbaru (25..06), tidak memuat 01..05
        p1 = self.client.get('/alice/tulisan')
        self.assertEqual(p1.status_code, 200)
        p1_html = p1.get_data(as_text=True)
        self.assertIn('Catatan Pagination 25', p1_html)
        self.assertIn('Catatan Pagination 06', p1_html)
        self.assertNotIn('Catatan Pagination 05', p1_html)
        self.assertIn('Halaman 1 dari 2', p1_html)
        self.assertIn('?page=2', p1_html)

        # Halaman 2: memuat tulisan lama (05..01) & canonical menyertakan ?page=2
        p2 = self.client.get('/alice/tulisan?page=2')
        self.assertEqual(p2.status_code, 200)
        p2_html = p2.get_data(as_text=True)
        self.assertIn('Catatan Pagination 05', p2_html)
        self.assertIn('Catatan Pagination 01', p2_html)
        self.assertNotIn('Catatan Pagination 25', p2_html)
        self.assertIn('Halaman 2 dari 2', p2_html)
        self.assertIn('?page=2', p2_html)

        # Nomor halaman melebihi batas di-clamp ke halaman terakhir
        p_over = self.client.get('/alice/tulisan?page=99')
        self.assertEqual(p_over.status_code, 200)
        self.assertIn('Halaman 2 dari 2', p_over.get_data(as_text=True))

        # Pencarian dengan pagination mempertahankan parameter q
        sp1 = self.client.get('/alice/tulisan?q=seragam')
        self.assertEqual(sp1.status_code, 200)
        sp1_html = sp1.get_data(as_text=True)
        self.assertIn('Halaman 1 dari 2', sp1_html)
        self.assertIn('q=seragam&amp;page=2', sp1_html)

        sp2 = self.client.get('/alice/tulisan?q=seragam&page=2')
        self.assertEqual(sp2.status_code, 200)
        sp2_html = sp2.get_data(as_text=True)
        self.assertIn('Halaman 2 dari 2', sp2_html)
        self.assertIn('q=seragam&amp;page=1', sp2_html)

    def test_landing_and_user_blog_hide_popular_posts_section(self):
        alice_id = self.create_user('alice', 'alice@example.com')
        self.create_user('emptyuser', 'empty@example.com')
        post_id = self.create_post(
            alice_id,
            'Tulisan Sangat Disukai',
            'tulisan-sangat-disukai',
            'Isi tulisan yang memiliki like.',
            status='published',
            published_at='2026-12-20 10:00:00',
        )
        with self.app.app_context():
            db = get_db()
            db.execute(
                'INSERT INTO likes (post_id, ip_hash) VALUES (?, ?)',
                (post_id, 'hash-uji-1'),
            )
            db.commit()

        # Landing page Qata (/)
        landing_resp = self.client.get('/')
        self.assertEqual(landing_resp.status_code, 200)
        landing_html = landing_resp.get_data(as_text=True)
        self.assertIn('Tulisan terbaru', landing_html)
        self.assertIn('Tulisan Sangat Disukai', landing_html)
        self.assertIn('Jelajahi tulisan lainnya', landing_html)
        self.assertNotIn('Tulisan populer', landing_html)

        # Beranda blog pengguna (/<username>)
        blog_resp = self.client.get('/alice')
        self.assertEqual(blog_resp.status_code, 200)
        blog_html = blog_resp.get_data(as_text=True)
        self.assertIn('<h2 class="section-label">Terbaru</h2>', blog_html)
        self.assertIn('Tulisan Sangat Disukai', blog_html)
        self.assertNotIn('<h2 class="section-label">Populer</h2>', blog_html)

        # Beranda blog pengguna tanpa tulisan tetap menampilkan empty state
        empty_resp = self.client.get('/emptyuser')
        self.assertEqual(empty_resp.status_code, 200)
        self.assertIn('Belum ada tulisan yang diterbitkan.', empty_resp.get_data(as_text=True))

        # Pratinjau tema Koran tidak menampilkan bagian Populer
        self.assertEqual(self.login('alice').status_code, 302)
        preview_resp = self.client.get('/dashboard/tema/preview/koran')
        self.assertEqual(preview_resp.status_code, 200)
        self.assertNotIn('<h2 class="section-label">Populer</h2>', preview_resp.get_data(as_text=True))

        # Tab filter Populer di /jelajahi tetap berjalan
        explore_pop = self.client.get('/jelajahi?filter=populer')
        self.assertEqual(explore_pop.status_code, 200)
