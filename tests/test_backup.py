import io
import os
import sqlite3
import zipfile

from tests.base import QataTestCase


class TestBackupIntegrity(QataTestCase):
    def test_backup_requires_admin(self):
        self.create_user('alice', 'alice@example.com', is_admin=0)
        self.login('alice')

        self.assertEqual(self.client.post('/dashboard/sistem/backup/db').status_code, 403)
        self.assertEqual(self.client.post('/dashboard/sistem/backup/lengkap').status_code, 403)

    def test_admin_db_backup_captures_wal_data(self):
        admin_id = self.create_user('admin', 'admin@example.com', is_admin=1)
        self.create_post(
            admin_id,
            'Tulisan Baru di WAL',
            'tulisan-wal',
            'Memastikan SQLite WAL ikut ter-backup dengan utuh.',
            status='published',
        )
        self.login('admin')

        resp = self.client.post('/dashboard/sistem/backup/db')
        try:
            self.assertEqual(resp.status_code, 200)
            self.assertIn('no-store', resp.headers.get('Cache-Control', ''))
            db_bytes = resp.get_data()
        finally:
            resp.close()

        backup_file = os.path.join(self._tmpdir.name, 'downloaded.db')
        with open(backup_file, 'wb') as f:
            f.write(db_bytes)

        conn = sqlite3.connect(backup_file)
        try:
            row = conn.execute("SELECT title, status FROM posts WHERE slug = 'tulisan-wal'").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], 'Tulisan Baru di WAL')
            self.assertEqual(row[1], 'published')
        finally:
            conn.close()

    def test_admin_full_backup_zip_contains_valid_db(self):
        admin_id = self.create_user('admin', 'admin@example.com', is_admin=1)
        self.create_post(
            admin_id,
            'Tulisan Backup Lengkap',
            'backup-lengkap',
            'Isi backup lengkap.',
            status='published',
        )
        self.login('admin')

        resp = self.client.post('/dashboard/sistem/backup/lengkap')
        try:
            self.assertEqual(resp.status_code, 200)
            self.assertIn('application/zip', resp.headers.get('Content-Type', ''))
            zip_bytes = resp.get_data()
        finally:
            resp.close()

        extracted_db = os.path.join(self._tmpdir.name, 'extracted_qata.db')
        with zipfile.ZipFile(io.BytesIO(zip_bytes), 'r') as zf:
            self.assertIn('qata.db', zf.namelist())
            with open(extracted_db, 'wb') as f:
                f.write(zf.read('qata.db'))

        conn = sqlite3.connect(extracted_db)
        try:
            row = conn.execute("SELECT title FROM posts WHERE slug = 'backup-lengkap'").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], 'Tulisan Backup Lengkap')
        finally:
            conn.close()
