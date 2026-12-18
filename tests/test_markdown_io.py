import io
import zipfile

from database import get_db
from tests.base import QataTestCase


class TestMarkdownImportExport(QataTestCase):
    def test_import_single_markdown_with_frontmatter(self):
        alice_id = self.create_user('alice', 'alice@example.com')
        self.login('alice')

        md_bytes = (
            '---\n'
            'title: "Catatan Impor Pertama"\n'
            'slug: catatan-impor-pertama\n'
            'date: 2026-11-15\n'
            '---\n\n'
            'Isi tulisan yang diimpor dari berkas Markdown.\n'
        ).encode('utf-8')

        resp = self.client.post(
            '/dashboard/impor-ekspor/impor',
            data={
                'import_status': 'published',
                'file': (io.BytesIO(md_bytes), 'catatan.md'),
            },
            content_type='multipart/form-data',
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/dashboard', resp.headers['Location'])

        with self.app.app_context():
            db = get_db()
            post = db.execute(
                'SELECT title, slug, status, published_at FROM posts WHERE user_id = ?',
                (alice_id,),
            ).fetchone()
            self.assertIsNotNone(post)
            self.assertEqual(post['title'], 'Catatan Impor Pertama')
            self.assertEqual(post['slug'], 'catatan-impor-pertama')
            self.assertEqual(post['status'], 'published')
            self.assertTrue(str(post['published_at']).startswith('2026-11-15'))

    def test_import_zip_skips_image_for_non_premium(self):
        alice_id = self.create_user('alice', 'alice@example.com', is_premium=0, can_upload_image=0)
        self.login('alice')

        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('normal.md', '# Tulisan Polos\n\nTanpa gambar sama sekali.\n')
            zf.writestr('gambar.md', '# Tulisan Gambar\n\n![foto](https://example.com/a.jpg)\n')
        zip_buf.seek(0)

        resp = self.client.post(
            '/dashboard/impor-ekspor/impor',
            data={
                'import_status': 'draft',
                'file': (zip_buf, 'arsip.zip'),
            },
            content_type='multipart/form-data',
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)

        with self.app.app_context():
            db = get_db()
            posts = db.execute('SELECT title, status FROM posts WHERE user_id = ?', (alice_id,)).fetchall()
            self.assertEqual(len(posts), 1)
            self.assertEqual(posts[0]['title'], 'Tulisan Polos')
            self.assertEqual(posts[0]['status'], 'draft')

    def test_export_markdown_zip(self):
        alice_id = self.create_user('alice', 'alice@example.com')
        self.create_post(
            alice_id,
            'Judul Ekspor',
            'judul-ekspor',
            'Konten ekspor untuk diunduh.',
            status='published',
            published_at='2026-12-05 08:00:00',
        )
        self.login('alice')

        resp = self.client.post('/dashboard/impor-ekspor/ekspor')
        try:
            self.assertEqual(resp.status_code, 200)
            self.assertIn('application/zip', resp.headers.get('Content-Type', ''))
            self.assertIn('no-store', resp.headers.get('Cache-Control', ''))
            zip_data = resp.get_data()
        finally:
            resp.close()

        with zipfile.ZipFile(io.BytesIO(zip_data), 'r') as zf:
            names = zf.namelist()
            self.assertEqual(len(names), 1)
            content = zf.read(names[0]).decode('utf-8')
            self.assertIn('title:', content)
            self.assertIn('Judul Ekspor', content)
            self.assertIn('Konten ekspor untuk diunduh.', content)
