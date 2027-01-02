# Dokumentasi Teknis — Platform Qata

> Versi: 1.0 | Terakhir diperbarui: Januari 2027

---

## 1. Gambaran Umum

**Qata** (qata.blog) adalah platform blogging minimalis berbasis teks yang dirancang dengan prinsip:

- **Privasi pengguna** — tidak ada pelacak eksternal (*no third-party trackers*)
- **Kecepatan muat** — ringan, tidak bergantung pada framework frontend berat, font lokal *self-hosted*
- **Server-side rendering (SSR)** — halaman dirender di sisi server, bukan browser
- **Monolitik** — tidak ada pemisahan frontend/backend via API; semua dalam satu aplikasi
- **Mode pendaftaran dinamis** — dapat diatur admin ke *open*, *invite*, atau *closed*
- **Analitik privasi-utama** — agregasi harian internal tanpa melacak pengguna yang login maupun bot
- **Dwibahasa (ID/EN)** — dukungan antarmuka Bahasa Indonesia dan Inggris (`i18n.py`)

---

## 2. Stack Teknologi

| Komponen | Teknologi |
|---|---|
| Bahasa pemrograman | Python 3.10+ |
| Web framework | Flask |
| Template engine | Jinja2 |
| Parser Markdown | Mistune |
| Pengolah gambar | Pillow (PIL) — auto-resize & konversi WebP |
| Autentikasi | `flask-login` + `bcrypt` |
| Database | SQLite3 (mode WAL) + **SQLite FTS5** (pencarian teks penuh) |
| Email transaksional | Resend REST API (`mailer.py` via `urllib.request`) |
| Keamanan & Domain | Cloudflare (DNS, SSL, **Turnstile**, **Cloudflare for SaaS**) |
| Pengujian otomatis | Python `unittest` (`tests/`) |
| Application server | Gunicorn |
| Web server / reverse proxy | Nginx |
| Sistem operasi (VPS) | Ubuntu 22.04 LTS |
| Version control | Git / GitHub (publik, `andriawekh-droid/qata`) |
| Monitoring sistem | `psutil` |

---

## 3. Arsitektur Sistem

```
Internet
   │
   ▼
Cloudflare (DNS + SSL Termination + Cloudflare for SaaS)
   │
   ▼
Nginx (Reverse Proxy, port 80/443, default_server untuk Custom Domain)
   │
   ▼
Gunicorn (WSGI Application Server)
   │
   ▼
Flask Application (qata.blog)
   │
   ▼
SQLite Database (WAL mode + FTS5)
```

Semua komponen berjalan dalam satu VPS (Ubuntu 22.04 LTS). Cloudflare menangani SSL/TLS sehingga koneksi antara pengguna dan Cloudflare selalu terenkripsi (HTTPS).

---

## 4. Struktur Database

Database menggunakan SQLite dengan mode WAL (*Write-Ahead Logging*) untuk performa dan keandalan yang lebih baik. Tabel-tabel utama (`database.py`):

### `users`
Menyimpan data pengguna terdaftar, preferensi tema, paket langganan, dan konfigurasi custom domain.

| Kolom | Keterangan |
|---|---|
| `id` | Primary key |
| `username` | Nama pengguna (unik) |
| `email` | Alamat email pengguna (unik) |
| `password` | Hash password (`bcrypt`) |
| `display_name` | Nama tampilan blog/penulis |
| `bio` | Bio singkat penulis |
| `website`, `twitter`, `instagram`, `threads`, `letterbird` | Tautan profil & media sosial |
| `is_admin`, `is_active` | Status admin dan keaktifan akun |
| `can_upload_image` | Izin unggah gambar per pengguna |
| `is_premium`, `premium_since` | Status legacy Premium dan waktu mulai |
| `plan_tier`, `plan_billing`, `plan_expires_at`, `plan_reminder_stage` | Paket aktif (`free`/`premium`/`platinum`), siklus (`none`/`annual`/`lifetime`), tanggal kedaluwarsa, dan tahap pengingat H-30/H-7/H-1 |
| `custom_domain`, `custom_domain_verified`, `custom_domain_token`, `custom_domain_cf_id`, `custom_domain_verified_at` | Data hostname custom domain, status verifikasi, token TXT, ID Cloudflare for SaaS, dan waktu verifikasi (indeks unik parsial `idx_users_custom_domain`) |
| `theme_preference` | ID tema aktif (default: `light`) |
| `custom_css` | CSS kustom blog pengguna (maks. 25 KB) |
| `created_at` | Tanggal registrasi |

### `posts`
Menyimpan seluruh tulisan blog.

| Kolom | Keterangan |
|---|---|
| `id` | Primary key |
| `user_id` | Foreign key ke `users` |
| `title` | Judul tulisan |
| `slug` | URL-friendly identifier (unik per `user_id`) |
| `content`, `content_html` | Konten Markdown mentah dan hasil render HTML |
| `reading_time` | Estimasi waktu baca (menit) |
| `status` | Status publikasi (`draft` / `published`) |
| `published_at` | Waktu pertama kali diterbitkan (`NULL` untuk draf) |
| `created_at`, `updated_at` | Timestamp pembuatan dan pembaruan |

### `posts_fts`
Tabel virtual **SQLite FTS5** (*external content* dari `posts`, tokenizer `unicode61 remove_diacritics 2`) dengan trigger sinkronisasi otomatis (`INSERT`, `DELETE`, `UPDATE OF title, content`) untuk pencarian teks penuh.

### `pages`
Menyimpan halaman statis per pengguna.

| Kolom | Keterangan |
|---|---|
| `id` | Primary key |
| `user_id` | Foreign key ke `users` |
| `type` | Tipe halaman (`landing`, `about`, `custom`) |
| `slug` | Slug URL halaman (unik per `user_id`) |
| `title` | Judul halaman |
| `content`, `content_html` | Konten Markdown mentah dan HTML hasil render |
| `created_at`, `updated_at` | Timestamp pembuatan dan pembaruan |

### Tabel Pendukung Lainnya
- **`invite_codes`**: kode undangan sekali pakai (`created_by`, `code`, `used`).
- **`page_views`**: pencatatan tampilan tulisan (`post_id`, `viewed_at`).
- **`likes`**: apresiasi tulisan tanpa akun berbasis hash IP SHA-256 (`post_id`, `ip_hash`, unik per pasangan).
- **`site_settings`**: konfigurasi landing page dan pengaturan global situs (mode pendaftaran, tautan footer, dll.).
- **`register_attempts` & `login_attempts`**: pencatatan percobaan pendaftaran dan login untuk rate limiting anti-bot / anti brute-force.
- **`password_reset_tokens` & `password_reset_attempts`**: token reset password acak (hash SHA-256, berlaku 60 menit, sekali pakai) dan rate limiting per IP/email.
- **`payments`**: riwayat pembayaran paket & donasi (QRIS/PayPal, `plan_tier`, `plan_billing`, `discount_code_id`, `discount_amount`, `prorata_credit`, bukti bayar, status verifikasi admin).
- **`discount_codes`**: manajemen kode promo/diskon (`code`, `discount_type`, `discount_value`, `applicable_plans`, `max_uses`, `used_count`, `expires_at`, `is_active`).
- **`analytics_daily_pages`, `analytics_daily_referrers`, `analytics_daily_countries`, `analytics_daily_devices`**: tabel agregasi harian analitik global platform.
- **`analytics_user_daily_pages`, `analytics_user_daily_referrers`, `analytics_user_daily_countries`, `analytics_user_daily_devices`**: tabel agregasi harian analitik terisolasi per penulis.

---

## 5. Fitur Platform

### 5.1 Sistem Registrasi Dinamis
- Mode pendaftaran dapat diatur admin melalui Panel Admin: **Terbuka (`open`)**, **Hanya Undangan (`invite`)**, atau **Ditutup (`closed`)**.
- Dilengkapi verifikasi **Cloudflare Turnstile**, kolom jebakan (*honeypot*), pertanyaan keamanan, *rate limiting* berbasis hash IP, serta kewajiban centang persetujuan Syarat Layanan & Kebijakan Privasi.

### 5.2 Autentikasi & Akun
- Autentikasi menggunakan `flask-login` dengan password ter-hash `bcrypt`.
- Sesi login berlaku **30 hari (*sliding*)** via cookie `Secure` yang terisolasi lintas subdomain.
- Fitur **Lupa Password & Reset Password** mandiri melalui email transaksional **Resend** (`mailer.py`) dengan token sekali pakai, respons generik anti-enumerasi email, serta fitur ganti password mandiri di dashboard.

### 5.3 Blog & Postingan
- Penulisan menggunakan **Markdown** (diproses oleh Mistune, lengkap dengan pembungkus tabel responsif yang aksesibel).
- Mendukung status **Draf** & **Terbit**, simpan draf tanpa keluar dari editor, pratinjau langsung sebelum terbit, pencatatan `published_at`, dan estimasi `reading_time`.
- **Unggah gambar WebP** (auto-resize sisi browser + kompresi Pillow maks. lebar 1200px) untuk akun berizin/Premium.
- **Impor & Ekspor Markdown** (`markdown_io.py`, `/dashboard/impor-ekspor`): unggah `.md`/`.markdown` tunggal atau `.zip` (hingga 100 file) ber-frontmatter YAML, serta ekspor seluruh tulisan ke arsip `.zip`.
- URL tulisan: `qata.blog/{username}/{slug}` (atau melalui subdomain/custom domain aktif).

### 5.4 Dashboard Penulis
- Manajemen & pencarian tulisan (termasuk draf) serta pratinjau langsung.
- **Galeri 11 Tema Blog** (`themes.py`) berpaginasi (4 tema/halaman): 4 tema standar (`light`, `dark`, `sepia`, `forest`) dan 7 tema editorial pure CSS (`koran`, `murni`, `poster`, `mesin-tik`, `klasik`, `layar-penuh`, `embun`), dilengkapi tombol **Reset ke Tema Bawaan**.
- **CSS Kustom** (`/dashboard/tema`): editor CSS mandiri (maks. 25 KB) yang divalidasi ketat dan disajikan terpisah di `/<username>/custom.css` dengan *cache-busting* hash `?v=...`.
- **Statistik Penulis** (`/dashboard/statistik`): ringkasan kunjungan + delta periode, suka, statistik menulis, tren harian, dan tulisan terpopuler; akun Premium/Admin mendapat rincian sumber klik, negara, perangkat, serta ekspor CSV.
- Menu **Impor & Ekspor**, **Profil** (termasuk tautan Threads & Letterbird), **Custom Domain**, serta **Premium & Donasi**.

### 5.5 Halaman Statis (Pages)
Setiap pengguna dapat mengelola hingga 3 halaman statis:
- **Landing** (`landing`) — deskripsi/pengantar halaman beranda blog
- **About** (`about`) — halaman tentang penulis
- **Custom** (`custom`) — satu halaman bebas tambahan

### 5.6 Panel Admin
- Manajemen pengguna, pengaturan izin unggah gambar, reset password, dan perubahan paket manual (`POST /dashboard/admin/set-plan/<user_id>`).
- Verifikasi pembayaran QRIS/PayPal (`/dashboard/admin/pembayaran`), manajemen **Kode Diskon** (`/dashboard/admin/diskon`), dan pemantauan **Custom Domain** (`/dashboard/admin/domain`).
- Manajemen kode undangan, editor landing page (termasuk tautan footer), statistik global + ekspor CSV (`/dashboard/sistem`), serta **cadangan database SQLite WAL** dengan riwayat hingga 10 versi.

### 5.7 RSS Feed, SEO, & Multibahasa
- RSS feed XML otomatis per penulis (`qata.blog/{username}/rss`).
- `sitemap.xml` dinamis (menyesuaikan subdomain/custom domain aktif), `robots.txt`, `<meta description>`, `<link rel="canonical">`, skema JSON-LD `BlogPosting`, *internal linking*, font lokal *self-hosted* dengan preloading, serta kontras warna & urutan heading WCAG AA.
- Dwibahasa otomatis **ID / EN** (`i18n.py`) di seluruh halaman publik, autentikasi, dan dashboard.

### 5.8 Pencarian, Arsip, & Jelajahi
- Pencarian teks penuh berbasis **SQLite FTS5** aktif di `/jelajahi?q=...`, `/<username>/tulisan?q=...`, dan `/dashboard/?q=...` (dengan `noindex, follow` pada hasil pencarian publik).
- Halaman arsip tulisan (`/<username>/tulisan`) berpaginasi **20 tulisan per halaman**.
- Halaman penemuan tulisan publik **`/jelajahi`** dengan filter *Acak*, *Terbaru*, dan *Populer*.

### 5.9 Homepage & Beranda Blog
- Halaman utama `qata.blog` (`/`) dan beranda blog pengguna (`/<username>`) menampilkan daftar tulisan **Terbaru** (bagian Populer telah dihapus dan dipusatkan di tab `/jelajahi?filter=populer`).
- Header blog pengguna bersih tanpa branding ganda Qata; tautan nama blog mengarah ke beranda penulis.

### 5.10 Monitor Status Sistem & Analitik Privasi-Utama
- Pemantauan kondisi server (CPU, memori, disk, swap, uptime) menggunakan `psutil`.
- Pencatatan trafik (`analytics.py`) menggunakan patokan waktu **WIB (GMT+7)**, mendukung filter rentang termasuk **Hari Ini**, serta otomatis mengabaikan bot dan kunjungan pengguna yang sedang login.

---

## 6. Deployment & Operasional

### 6.1 Proses Deployment
```bash
# Di VPS, tarik perubahan terbaru dari GitHub
git pull

# Restart layanan aplikasi
systemctl restart qata
```

### 6.2 Backup Database
Backup otomatis berjalan setiap hari pukul 02:00 via cron job menggunakan checkpoint/API SQLite yang aman untuk mode WAL.

### 6.3 Pengujian Otomatis
Rangkaian pengujian jalur kritis berbasis `unittest` (terisolasi memakai SQLite sementara) berada di folder `tests/`:
```bash
python -m unittest discover -s tests
```

### 6.4 Version Control
- Repository: GitHub (publik, `andriawekh-droid/qata`)
- Strategi: `git pull` langsung ke VPS — sederhana dan dapat diulang (*repeatable*)

---

## 7. Catatan Keamanan

### Yang Sudah Diterapkan
- Password di-hash dengan `bcrypt` dan `SECRET_KEY` wajib diset melalui environment variable (tanpa fallback default).
- **Content-Security-Policy (CSP)** berbasis *nonce* per permintaan (tanpa `unsafe-inline`).
- Header HTTP keamanan: `X-Frame-Options`, `Strict-Transport-Security` (HSTS tanpa `includeSubDomains` pada custom domain), `Permissions-Policy`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store` & `Referrer-Policy: no-referrer` pada halaman reset password, serta berkas `/.well-known/security.txt`.
- Isolasi cookie sesi (`Secure`) lintas subdomain agar sesi blog pengguna tidak menimpa sesi domain utama.
- Validasi ketat input URL profil, sanitasi query/snippet FTS5 tahan XSS, validasi keamanan **CSS Kustom** (menolak `@import`, `url(...)`, `expression(...)`, `javascript:`, `</style>`), dan ekspor CSV aman dari injeksi formula.
- Proteksi anti-bot & penyalahgunaan: **Cloudflare Turnstile**, honeypot, rate limiting login/register/reset password, serta token reset password sekali pakai ber-hash SHA-256.
- Koneksi HTTPS via Cloudflare dan mode WAL pada SQLite untuk integritas data.

### Catatan Repository
- Repository GitHub bersifat **publik**.
- Folder `instance/`, berkas `.env`, `mockups/`, `promo/`, dan dokumen internal di luar whitelist `.gitignore` tidak ikut di-track di repositori.

---

## 8. Insiden & Pelajaran

| Insiden | Penyelesaian |
|---|---|
| Konflik properti `is_active` pada `flask-login` | Diselesaikan dengan override properti di model User |
| Error format datetime | Diperbaiki di lapisan template Jinja2 |
| Error encoding SQLite | Ditangani di lapisan query |
| Korupsi database (7 postingan hilang) | Berhasil dipulihkan dari file database yang rusak |

---

## 9. Lingkungan Pengembangan Lokal

| Komponen | Detail |
|---|---|
| OS | Windows |
| Editor | Visual Studio Code |
| Python | 3.14 |
| Deployment lokal | Flask dev server |

---

## 10. Custom Domain (Cloudflare for SaaS), Skema 4 Paket, & Cron Pengingat

### Arsitektur Custom Domain
- Terminasi SSL/TLS untuk domain pengguna ditangani **Cloudflare for SaaS** dengan *Fallback Origin* `fallback.qata.blog` (A record proxied ke VPS).
- Nginx di VPS menerima host dinamis melalui `listen 443 ssl http2 default_server;` dan `server_name qata.blog www.qata.blog *.qata.blog _;`, meneruskan header `Host`, `X-Forwarded-Host`, dan `X-Forwarded-Proto`.
- Variabel environment utama di `/etc/qata.env`: `CF_ZONE_ID`, `CF_API_TOKEN`, `QATA_CUSTOM_DOMAIN_TARGET`, `QATA_CUSTOM_DOMAIN_ENABLED`.

### Modul Utama
- **`custom_domains.py`**: validasi & normalisasi hostname, `CustomDomainCache` (TTL 60 detik), klien API Cloudflare for SaaS (tambah/cek/hapus hostname), dan pengecekan propagasi DNS via Cloudflare DoH.
- **`plans.py`**: katalog 4 paket (`premium_annual`, `premium_lifetime`, `platinum_annual`, `platinum_lifetime`), validasi kode diskon (`discount_codes`), perhitungan kredit pro-rata upgrade Tahunan → Tahunan, dan penghitungan masa aktif baru.
- **`scripts/check_renewals.py`**: skrip cron harian (memuat `/etc/qata.env`) untuk mengirim pengingat idempoten **H-30 / H-7 / H-1** via `mailer.py`, menurunkan paket tahunan yang jatuh tempo ke Gratis (mempertahankan `custom_domain_cf_id` sementara), dan menghapus custom hostname Cloudflare pada **H+30**.

### Contoh Crontab Harian (08:00 WIB / 01:00 UTC)
```cron
0 1 * * * cd /var/www/qata && /var/www/qata/venv/bin/python scripts/check_renewals.py >> /var/log/qata-renewals.log 2>&1
```

---

*Dokumentasi ini mencerminkan kondisi platform per Januari 2027.*
