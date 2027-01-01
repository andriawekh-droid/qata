from database import get_db
from themes import MAX_CUSTOM_CSS_BYTES, custom_css_hash
from tests.base import QataTestCase


class TestCustomCSS(QataTestCase):
    def _create_published_post(self, user_id, title='Tulisan Pertama', slug='tulisan-pertama'):
        with self.app.app_context():
            db = get_db()
            db.execute(
                '''INSERT INTO posts (user_id, title, slug, content, content_html, status, reading_time, published_at)
                   VALUES (?, ?, ?, ?, ?, 'published', 1, CURRENT_TIMESTAMP)''',
                (user_id, title, slug, 'Isi artikel.', '<p>Isi artikel.</p>'),
            )
            db.commit()

    def test_save_serve_and_reset_custom_css(self):
        alice_id = self.create_user('alice', 'alice@example.com', display_name='Alice')
        self._create_published_post(alice_id)
        self.assertEqual(self.login('alice').status_code, 302)

        # Sebelum ada custom CSS, tidak ada link custom.css di HTML
        blog_before = self.client.get('/alice')
        self.assertEqual(blog_before.status_code, 200)
        self.assertNotIn('/alice/custom.css', blog_before.get_data(as_text=True))

        sample_css = ':root { --accent: #2D5A4C; }\n.container { max-width: 720px; }'
        expected_hash = custom_css_hash(sample_css)

        save_resp = self.client.post('/dashboard/tema/css', data={'custom_css': sample_css}, follow_redirects=False)
        self.assertEqual(save_resp.status_code, 302)

        # Endpoint custom.css menyajikan CSS dengan header keamanan & cache immutable saat ?v= cocok
        css_resp = self.client.get(f'/alice/custom.css?v={expected_hash}')
        self.assertEqual(css_resp.status_code, 200)
        self.assertEqual(css_resp.mimetype, 'text/css')
        self.assertEqual(css_resp.headers.get('X-Content-Type-Options'), 'nosniff')
        self.assertIn('immutable', css_resp.headers.get('Cache-Control', ''))
        self.assertEqual(css_resp.get_data(as_text=True), sample_css)

        # Tanpa ?v= cocok, tetap 200 namun cache singkat
        css_short = self.client.get('/alice/custom.css')
        self.assertEqual(css_short.status_code, 200)
        self.assertIn('max-age=300', css_short.headers.get('Cache-Control', ''))

        # Link custom.css muncul di seluruh halaman publik blog user
        expected_href = f'/alice/custom.css?v={expected_hash}'
        for path in ['/alice', '/alice/tulisan', '/alice/tentang', '/alice/tulisan-pertama']:
            page = self.client.get(path)
            self.assertEqual(page.status_code, 200)
            self.assertIn(expected_href, page.get_data(as_text=True), f'Missing custom CSS link on {path}')

        # Halaman platform & dashboard tidak memuat custom CSS user
        for path in ['/', '/jelajahi', '/dashboard/tema']:
            page = self.client.get(path)
            self.assertEqual(page.status_code, 200)
            self.assertNotIn('/alice/custom.css', page.get_data(as_text=True), f'Unexpected custom CSS link on {path}')

        # Reset custom CSS -> link hilang dari blog dan endpoint kosong no-store
        reset_resp = self.client.post('/dashboard/tema/css/reset', follow_redirects=False)
        self.assertEqual(reset_resp.status_code, 302)

        blog_after = self.client.get('/alice')
        self.assertEqual(blog_after.status_code, 200)
        self.assertNotIn('/alice/custom.css', blog_after.get_data(as_text=True))

        css_cleared = self.client.get('/alice/custom.css')
        self.assertEqual(css_cleared.status_code, 200)
        self.assertEqual(css_cleared.get_data(as_text=True), '')
        self.assertIn('no-store', css_cleared.headers.get('Cache-Control', ''))

    def test_reject_forbidden_and_oversized_custom_css(self):
        alice_id = self.create_user('alice', 'alice@example.com')
        self.assertEqual(self.login('alice').status_code, 302)

        # Simpan CSS awal yang valid agar bisa dipastikan tidak tertimpa saat input invalid
        initial_css = 'body { letter-spacing: 0.01em; }'
        self.client.post('/dashboard/tema/css', data={'custom_css': initial_css})

        forbidden_samples = [
            '@import "https://evil.example/a.css";',
            'body { background: url(https://tracker.example/pixel.png); }',
            'body { background: url(data:image/png;base64,abc); }',
            '/* </style><script>alert(1)</script> */',
            'body { width: expression(alert(1)); }',
            'a { color: #000; } /* ' + ('x' * MAX_CUSTOM_CSS_BYTES) + ' */',
        ]
        for bad_css in forbidden_samples:
            resp = self.client.post('/dashboard/tema/css', data={'custom_css': bad_css})
            self.assertEqual(resp.status_code, 400, f'Expected 400 for: {bad_css[:40]!r}')

        with self.app.app_context():
            db = get_db()
            stored = db.execute('SELECT custom_css FROM users WHERE id = ?', (alice_id,)).fetchone()['custom_css']
            self.assertEqual(stored, initial_css)

    def test_guide_link_and_reset_to_default_theme(self):
        alice_id = self.create_user('alice', 'alice@example.com')
        self.assertEqual(self.login('alice').status_code, 302)

        # Terapkan tema non-default & custom CSS
        self.client.post('/dashboard/tema/terapkan', data={'theme': 'koran'})
        self.client.post('/dashboard/tema/css', data={'custom_css': '.container { max-width: 740px; }'})

        page = self.client.get('/dashboard/tema')
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn('https://docs.qata.blog/membuat-tema-dan-css-custom', html)
        self.assertIn('/dashboard/tema/reset', html)

        # Reset ke tema bawaan -> kembali ke 'light' dan custom_css menjadi NULL
        reset_resp = self.client.post('/dashboard/tema/reset', follow_redirects=False)
        self.assertEqual(reset_resp.status_code, 302)

        with self.app.app_context():
            db = get_db()
            row = db.execute(
                'SELECT theme_preference, custom_css FROM users WHERE id = ?', (alice_id,)
            ).fetchone()
            self.assertEqual(row['theme_preference'], 'light')
            self.assertIsNone(row['custom_css'])

    def test_klasik_and_layar_penuh_themes(self):
        alice_id = self.create_user('alice', 'alice@example.com', display_name='Alice')
        self._create_published_post(alice_id)
        self.assertEqual(self.login('alice').status_code, 302)

        gallery = self.client.get('/dashboard/tema?page=3')
        self.assertEqual(gallery.status_code, 200)
        gallery_html = gallery.get_data(as_text=True)

        for theme_id in ('klasik', 'layar-penuh'):
            self.assertIn(f'theme-thumb-{theme_id}', gallery_html)
            self.assertIn(f'/dashboard/tema/preview/{theme_id}', gallery_html)

            preview = self.client.get(f'/dashboard/tema/preview/{theme_id}')
            self.assertEqual(preview.status_code, 200)
            preview_html = preview.get_data(as_text=True)
            self.assertIn(f'data-theme="{theme_id}"', preview_html)
            self.assertIn(f'themes/{theme_id}.css', preview_html)

            apply_resp = self.client.post('/dashboard/tema/terapkan', data={'theme': theme_id}, follow_redirects=False)
            self.assertEqual(apply_resp.status_code, 302)

            for path in ('/alice', '/alice/tulisan', '/alice/tulisan-pertama'):
                page = self.client.get(path)
                self.assertEqual(page.status_code, 200)
                html = page.get_data(as_text=True)
                self.assertIn(f'data-theme="{theme_id}"', html)
                self.assertIn(f'themes/{theme_id}.css', html)

    def test_embun_theme(self):
        alice_id = self.create_user('alice', 'alice@example.com', display_name='Alice')
        self._create_published_post(alice_id)
        self.assertEqual(self.login('alice').status_code, 302)

        gallery = self.client.get('/dashboard/tema?page=3')
        self.assertEqual(gallery.status_code, 200)
        gallery_html = gallery.get_data(as_text=True)
        self.assertIn('theme-thumb-embun', gallery_html)
        self.assertIn('/dashboard/tema/preview/embun', gallery_html)

        preview = self.client.get('/dashboard/tema/preview/embun')
        self.assertEqual(preview.status_code, 200)
        preview_html = preview.get_data(as_text=True)
        self.assertIn('data-theme="embun"', preview_html)
        self.assertIn('themes/embun.css', preview_html)

        apply_resp = self.client.post('/dashboard/tema/terapkan', data={'theme': 'embun'}, follow_redirects=False)
        self.assertEqual(apply_resp.status_code, 302)

        for path in ('/alice', '/alice/tulisan', '/alice/tulisan-pertama'):
            page = self.client.get(path)
            self.assertEqual(page.status_code, 200)
            html = page.get_data(as_text=True)
            self.assertIn('data-theme="embun"', html)
            self.assertIn('themes/embun.css', html)

    def test_themes_pagination(self):
        self.create_user('alice', 'alice@example.com', display_name='Alice')
        self.assertEqual(self.login('alice').status_code, 302)

        # Halaman 1: light, dark, sepia, forest
        page1 = self.client.get('/dashboard/tema')
        self.assertEqual(page1.status_code, 200)
        html1 = page1.get_data(as_text=True)
        for tid in ('light', 'dark', 'sepia', 'forest'):
            self.assertIn(f'theme-thumb-{tid}', html1)
        self.assertNotIn('theme-thumb-koran', html1)
        self.assertNotIn('theme-thumb-embun', html1)
        self.assertIn('/dashboard/tema?page=2', html1)

        # Halaman 2: koran, murni, poster, mesin-tik
        page2 = self.client.get('/dashboard/tema?page=2')
        self.assertEqual(page2.status_code, 200)
        html2 = page2.get_data(as_text=True)
        for tid in ('koran', 'murni', 'poster', 'mesin-tik'):
            self.assertIn(f'theme-thumb-{tid}', html2)
        self.assertIn('/dashboard/tema?page=1', html2)
        self.assertIn('/dashboard/tema?page=3', html2)

        # Halaman 3: klasik, layar-penuh, embun
        page3 = self.client.get('/dashboard/tema?page=3')
        self.assertEqual(page3.status_code, 200)
        html3 = page3.get_data(as_text=True)
        for tid in ('klasik', 'layar-penuh', 'embun'):
            self.assertIn(f'theme-thumb-{tid}', html3)
        self.assertNotIn('theme-thumb-light', html3)

        # Parameter di luar batas di-clamp ke halaman valid
        for bad_q, expected_tid in (('0', 'light'), ('abc', 'light'), ('99', 'embun')):
            resp = self.client.get(f'/dashboard/tema?page={bad_q}')
            self.assertEqual(resp.status_code, 200)
            self.assertIn(f'theme-thumb-{expected_tid}', resp.get_data(as_text=True))

        # Terapkan tema dari halaman 3 tetap mengarahkan kembali ke halaman 3
        apply_resp = self.client.post(
            '/dashboard/tema/terapkan',
            data={'theme': 'embun', 'page': '3'},
            follow_redirects=False,
        )
        self.assertEqual(apply_resp.status_code, 302)
        self.assertIn('/dashboard/tema?page=3', apply_resp.headers.get('Location', ''))
