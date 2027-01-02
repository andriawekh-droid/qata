# Riwayat Perubahan Qata (Changelog)

Dokumen ini mencatat riwayat pengembangan, perbaikan, dan perubahan fitur pada **Qata** secara kronologis (terbaru di atas).

> **Aturan Pembaruan:** Setiap agen atau kontributor yang melakukan perubahan pada repositori ini **wajib** menambahkan ringkasan perubahan terbaru di bagian paling atas daftar (di bawah tanggal terkait) menggunakan kategori **Ditambahkan**, **Diubah**, **Diperbaiki**, atau **Dihapus**. Jangan hanya menyalin pesan commit mentah—jelaskan secara ringkas fitur atau perilaku apa yang berubah.

---

## 2027-01-02

### Diubah
- **Pembaruan dokumentasi publik di folder `doc/`**: Menyelaraskan `doc/README.md`, `doc/qata-dokumentasi-teknis.md`, dan `doc/qata-panduan-pengguna.md` dengan kondisi Qata terkini (mode pendaftaran dinamis, sesi 30 hari & reset password Resend, 11 tema & CSS kustom, impor/ekspor Markdown, SQLite FTS5, analitik privasi-utama, penghapusan blok Tulisan Populer di `/` & beranda blog, dwibahasa ID/EN, keamanan CSP *nonce*, serta rangkaian unit test).

### Dihapus
- **Dokumen rencana `doc/rencana-custom-domain.md`**: Menghapus dokumen perencanaan implementasi custom domain karena seluruh fasenya telah selesai diimplementasikan, sekaligus menghapus baris whitelist `!doc/rencana-custom-domain.md` di `.gitignore`.

---

## 2027-01-01

### Ditambahkan
- **Pagination pada halaman Tema dashboard (`/dashboard/tema`)**: Menambahkan pembagian halaman 4 tema per halaman (`THEMES_PER_PAGE = 4`, helper `_paginate_themes()` di `dashboard.py`) beserta navigasi `.pagination` standar di `templates/dashboard/tema.html`. Halaman aktif dipertahankan saat pengguna menerapkan tema atau saat validasi custom CSS gagal, dan dilengkapi pengujian unit `test_themes_pagination` di `tests/test_custom_css.py`.
- **Tema editorial baru **Embun** (`embun`)**: Menambahkan tema 1 kolom terpusat bergaya editorial hangat dengan bingkai latar belakang motif kotak-kotak (*gingham*) merah muda lembut 100% pure CSS, tipografi serif `Literata` & sans-serif `IBM Plex Sans`, titik aksen *berry* di sisi kiri judul blog, serta pemisah garis tipis. Terdaftar di `themes.py`, stylesheet di `static/themes/embun.css`, thumbnail galeri `.theme-thumb-embun` di `static/style.css?v=43`, terjemahan ID/EN di `i18n.py`, pembaruan versi *cache-busting* (`style.css?v=43`, `themes/*.css?v=7`) di `templates/base.html` dan `templates/landing.html`, serta pengujian unit `test_embun_theme` di `tests/test_custom_css.py`.
- **Fase 3 Custom Domain — cron pengingat, auto-expire, & pembersihan Cloudflare (`scripts/check_renewals.py`, `mailer.py`, `database.py`)**: Menambahkan kolom pelacak `plan_reminder_stage` pada `users` (di-reset saat perpanjangan diverifikasi admin), fungsi email pengingat `send_renewal_reminder_email()` (ID & EN), serta skrip cron harian `scripts/check_renewals.py` (dukungan `--dry-run`, `--date`, `--db`) untuk pengingat idempoten **H-30 / H-7 / H-1**, auto-expire ke paket Gratis saat jatuh tempo (mempertahankan `custom_domain_cf_id` sementara), dan penghapusan custom hostname Cloudflare pada **H+30**. Seluruh rangkaian 39 unit test di `tests/` lulus.
- **Fase 2 Custom Domain — katalog 4 paket, kode diskon, UI domain, & panel Admin (`plans.py`, `templates/dashboard/domain.html`, `templates/dashboard/admin_domain.html`, `templates/dashboard/admin_diskon.html`)**: Menambahkan katalog 4 paket (**Premium Tahunan** Rp 50rb/\$5, **Premium Sekali Bayar** Rp 250rb/\$25, **Platinum Tahunan** Rp 100rb/\$10, **Platinum Sekali Bayar** Rp 500rb/\$50) lengkap dengan perhitungan kredit pro-rata upgrade Tahunan → Tahunan (+365 hari) dan tanpa potongan pro-rata menuju Sekali Bayar, endpoint `POST /dashboard/donasi/cek-diskon`, halaman pengaturan `/dashboard/domain` dengan panduan setup DNS per registrar & tombol **Cek Propagasi DNS & SSL**, serta panel Admin `/dashboard/admin/domain` dan `/dashboard/admin/diskon`.
- **Fase 1 Custom Domain & skema paket (`custom_domains.py`, `tests/test_custom_domain.py`)**: Menambahkan modul helper validasi & normalisasi hostname custom domain, pengecekan kelayakan paket (`plan_tier`/`plan_expires_at`), *in-memory cache* TTL 60 detik untuk middleware, klien API Cloudflare for SaaS (tambah/cek/hapus hostname), serta pengecekan propagasi DNS via Cloudflare DoH (`CNAME`/`A`/`TXT`), lengkap dengan suite unit test dasar (`tests/test_custom_domain.py`).
- **Migrasi skema database paket, diskon, & custom domain (`database.py`)**: Menambahkan kolom `plan_tier`, `plan_billing`, `plan_expires_at`, `custom_domain*` beserta indeks unik parsial `idx_users_custom_domain` pada tabel `users`, tabel baru `discount_codes`, kolom `plan_tier`/`plan_billing`/`discount_code_id`/`discount_amount`/`prorata_credit` pada `payments`, serta migrasi idempoten pengguna Premium lama & Admin menjadi `premium` / `lifetime`.

### Diubah
- **Perbaikan UI menu dashboard, kartu 4 paket, panel admin, & dokumentasi (`static/style.css?v=45`, `templates/dashboard/index.html`, `templates/dashboard/admin.html`, `dashboard.py`, `doc/qata-panduan-pengguna.md`, `doc/qata-dokumentasi-teknis.md`)**:
  - Merapikan menu `AKUN & KONTEN` di `/dashboard` dengan memisahkan **Custom Domain · Premium & Donasi** ke baris tersendiri agar tidak wrap dengan titik pembatas menggantung.
  - Memperbaiki variabel CSS kartu 4 paket (`--line`, `--paper-raised`, `--accent-wash`), menambahkan efek elevasi/hover, indikator radio visual, dan `white-space: nowrap` pada nominal harga agar setiap opsi tampak jelas dapat dipilih dan harga tidak terpotong ke 2 baris (`style.css?v=45`).
  - Melengkapi `/dashboard/admin` dengan tombol cepat **Custom Domain** & **Kode Diskon**, tampilan badge tier/billing/expiry aktual, serta aksi `POST /dashboard/admin/set-plan/<user_id>` untuk mengubah paket pengguna secara manual.
  - Memperbarui dokumentasi pengguna dan teknis dengan rincian 4 paket, kode diskon, setup Custom Domain, dan cron `scripts/check_renewals.py`.
- **Routing host custom domain, SEO, & keamanan (`app.py`, `auth.py`, `public.py`, `database.py`, `templates/public/index.html`, `templates/public/explore.html`)**: Memperluas `SubdomainRouterMiddleware` agar mendukung lookup custom domain (aktif hanya bila `QATA_CUSTOM_DOMAIN_ENABLED=1`, mengembalikan `404` untuk host tak dikenal, meneruskan `/static/`, `/like/`, `/lang/`, dan mengarahkan rute platform/akun ke domain utama), mengatur HSTS tanpa `includeSubDomains` pada custom domain, memperbarui `blog_url()`, `main_url()`, `_check_subdomain_redirect()`, RSS, dan `update_sitemap()` agar memakai custom domain aktif, serta menambahkan `fallback` ke `USERNAME_RESERVED`.
- **Pembaruan checklist infrastruktur di `doc/rencana-custom-domain.md`**: Menandai selesai 3 item prasyarat infrastruktur Custom Domain (aktivasi **Cloudflare for SaaS** & Fallback Origin `fallback.qata.blog`, pembuatan **Cloudflare API Token** + konfigurasi variabel `.env`, serta penyesuaian **Nginx** `default_server` di VPS untuk meneruskan host dinamis) dan 4 item implementasi Fase 1.

---

## 2026-12-31

### Ditambahkan
- **Dokumen rencana penerapan fitur custom domain (`doc/rencana-custom-domain.md`)**: Menambahkan dokumen perencanaan teknis untuk implementasi custom domain di Qata menggunakan Cloudflare for SaaS, mencakup prasyarat infrastruktur/DNS, skema migrasi database, pembaruan middleware routing & `blog_url()`, redirect kanonis SEO, UI dashboard, serta checklist eksekusi.

### Diubah
- **Finalisasi dokumen rencana custom domain (`doc/rencana-custom-domain.md`)**: Memperbarui dokumen perencanaan ke skema final 4 paket (**Premium Tahunan** Rp 50rb/\$5, **Premium Sekali Bayar** Rp 250rb/\$25, **Platinum Tahunan** Rp 100rb/\$10, **Platinum Sekali Bayar** Rp 500rb/\$50) dengan pendekatan **BYOD + link *affiliate*** registrar, panduan setup DNS & cek propagasi DNS via DoH di dashboard, perlindungan status *Lifetime* bagi pengguna Premium lama (Rp 25rb), fitur **kode diskon**, aturan upgrade (pro-rata sisa masa aktif +1 tahun untuk Tahunan → Tahunan; tanpa potongan pro-rata menuju Sekali Bayar), serta pengingat email H-30/H-7/H-1 dan auto-expire tepat pas H-1 (belum dieksekusi).
- **Whitelist dokumen rencana custom domain di `.gitignore`**: Menambahkan `!doc/rencana-custom-domain.md` agar dokumen perencanaan ikut ter-track di repositori Git.

---

## 2026-12-29

### Diubah
- **Nama pembuat di footer landing page (`templates/landing.html`)**: Mengubah teks tautan nama pembuat pada footer halaman utama dari `awekh` menjadi `@awekh` (URL tujuan `blog_url('awekh', is_premium=True)` tetap tidak berubah).

---

## 2026-12-27

### Diubah
- **Perataan kiri tombol "Jelajahi tulisan lainnya →" (`static/style.css?v=42`)**: Mengubah `.landing-explore-cta` dari `text-align: center` menjadi `text-align: left` agar sejajar dengan daftar tulisan di atasnya pada halaman utama Qata, serta menaikkan versi *cache-busting* menjadi `style.css?v=42` di `templates/landing.html` dan `templates/base.html`.

### Dihapus
- **Bagian Tulisan Populer di halaman utama Qata dan beranda blog pengguna**: Menghapus blok daftar **Tulisan populer** dari `templates/public/index.html` (`/`) dan blok **Populer** dari `templates/public/blog.html` (`/<username>` serta pratinjau tema `/dashboard/tema/preview/<theme_id>`), termasuk kueri SQL `popular_posts` terkait di `public.py` dan `dashboard.py`, serta kunci terjemahan yang tidak lagi terpakai (`landing.popular_posts`, `blog.popular`) di `i18n.py`. Kondisi tampilan kosong pada `templates/public/blog.html` disederhanakan menjadi `{% if not recent_posts %}`. Tombol **Jelajahi tulisan lainnya →**, tab filter **Populer** di `/jelajahi`, dan tabel analitik terpopuler di dashboard tetap dipertahankan.

### Ditambahkan
- **Unit test peniadaan bagian Tulisan Populer (`tests/test_publish_search.py`)**: Menambahkan pengujian `test_landing_and_user_blog_hide_popular_posts_section` untuk memastikan `/` dan `/<username>` tidak menampilkan bagian populer, `/<username>` tanpa tulisan tetap menampilkan status kosong, pratinjau tema Koran bebas dari label Populer, dan tab `/jelajahi?filter=populer` tetap berfungsi.

### Diperbaiki
- **Tata letak grid tema Koran saat hanya satu daftar (`static/themes/koran.css`, `templates/base.html`)**: Menambahkan aturan `[data-theme="koran"] .landing-lists > div:only-child { grid-column: 1 / -1; }` agar daftar **Terbaru** membentang penuh satu kolom pada layar desktop (`min-width: 680px`), serta menaikkan versi *cache-busting* stylesheet tema editorial menjadi `?v=6`.

---

## 2026-12-25

### Diperbaiki
- **Kartu Draf kosong di `/dashboard/statistik`**: Memperbaiki salah nama kunci template (`analytics.writing_stats.drafts` → `analytics.writing_stats.draft_posts`) serta menambahkan `| default(0)` pada kartu Ringkasan Menulis (`templates/dashboard/statistik.html`) agar jumlah draf aktual tampil akurat dan tetap menampilkan `0` bila belum ada draf. Dilengkapi asersi unit test di `tests/test_analytics.py`.

### Ditambahkan
- **Statistik blog untuk penulis (`/dashboard/statistik`)**: Menambahkan 4 tabel agregasi harian per pengguna (`analytics_user_daily_pages`, `analytics_user_daily_referrers`, `analytics_user_daily_countries`, `analytics_user_daily_devices`) beserta migrasi & *backfill* otomatis dari `analytics_daily_pages` di `database.py`, fungsi agregasi dan ekspor CSV di `analytics.py`, rute `/dashboard/statistik` dan `/dashboard/statistik/ekspor-csv` di `dashboard.py`, template `templates/dashboard/statistik.html`, tautan menu **Statistik** di `templates/dashboard/index.html`, serta terjemahan ID/EN di `i18n.py`. Akun gratis mendapat ringkasan kunjungan (dengan indikator perbandingan periode), suka per periode & total, ringkasan menulis (jumlah tulisan terbit, draf, total kata, rata-rata waktu baca), tren harian, dan daftar halaman/tulisan terpopuler; akun **Premium** (dan Admin) mendapat detail tambahan (sumber klik, negara, perangkat) dan ekspor CSV.
- **Peningkatan statistik global admin & ekspor CSV (`/dashboard/sistem`)**: Menambahkan perbandingan periode (*delta*), ringkasan pertumbuhan komunitas (pengguna baru, tulisan baru terbit, like baru), proporsi trafik platform vs blog pengguna, daftar blog/penulis terpopuler, serta rute ekspor laporan keseluruhan `GET /dashboard/sistem/ekspor-csv` (`analytics.py`, `dashboard.py`, `templates/dashboard/sistem.html`, `static/style.css?v=41`).
- **Unit test analitik (`tests/test_analytics.py`)**: Menguji isolasi data per penulis, pengecualian user login/admin dan bot, *backfill* otomatis, pembatasan fitur Gratis vs Premium, ekspor CSV aman dari injeksi formula, metrik baru admin, serta pembersihan data saat tulisan/pengguna dihapus.

### Diubah
- **Pengecualian kunjungan pengguna yang sedang login**: Fungsi `should_ignore_hit()` di `analytics.py` dan pemanggilan pencatatan di `public.py` kini mengabaikan kunjungan dari setiap akun yang sedang login (termasuk pemilik blog dan admin) agar angka statistik di `page_views`, analitik global, dan analitik penulis tetap bersih.
- **Pembersihan data saat penghapusan (`dashboard.py`)**: Menghapus tulisan kini mengosongkan `post_id` pada tabel agregasi analitik global maupun per-user, dan menghapus pengguna kini membersihkan seluruh baris `analytics_user_daily_*` miliknya.

---

## 2026-12-24

### Ditambahkan
- **Mockup konsep logo Natal** (mockups/qata-logo-natal.html): pratinjau dua arah desain, yaitu topi Santa di huruf Q dan ekor Q berbentuk ranting cemara dengan bintang emas, dalam versi terang dan gelap. Hanya mockup, logo asli belum diubah.

---

## 2026-12-21

### Ditambahkan
- **Dua tema blog baru berbasis CSS murni: Qata Klasik & Layar Penuh**:
  - **Qata Klasik** (`static/themes/klasik.css`): menggunakan fon sans-serif bawaan sistem tanpa webfont eksternal, latar putih polos (`#FFFFFF`), dan tautan hijau khas Qata (`#3E5C55`).
  - **Layar Penuh** (`static/themes/layar-penuh.css`): mendobrak batas lebar 680px dengan tata letak grid 2 kolom layar penuh (sidebar kiri 280px untuk judul/navigasi/bio/footer, kanvas fluida kanan) yang responsif menjadi 1 kolom dengan menu pil di mobile tanpa JavaScript.
  - Didaftarkan pada `themes.py`, diberi terjemahan ID/EN di `i18n.py`, ditambahkan pratinjau kartu galeri (`.theme-thumb-klasik` & `.theme-thumb-layar-penuh`) di `static/style.css?v=40`, serta cache-busting tema editorial dinaikkan ke `?v=5` di `templates/base.html` (`landing.html` ke `style.css?v=40`). Dilengkapi unit test di `tests/test_custom_css.py`.
- **Pagination pada halaman arsip Tulisan (`/<username>/tulisan`)**: Membatasi tampilan menjadi **20 tulisan per halaman** baik untuk daftar arsip normal maupun hasil pencarian (`?q=...`), lengkap dengan navigasi Sebelumnya/Berikutnya, informasi halaman, *clamping* otomatis jika parameter `page` melebihi total halaman, serta `<link rel="canonical">` yang menyertakan `?page=...` pada halaman lanjutan (`public.py`, `templates/public/archive.html`, unit test di `tests/test_publish_search.py`).

### Diubah
- **Kecualikan folder `mockups/` dari Git (`.gitignore`)**: Menambahkan `mockups/` ke `.gitignore` agar berkas mockup tema HTML lokal (seperti rancangan **Qata Klasik** dan tema layar penuh) tidak ikut ter-track atau terunggah ke repositori.

### Diperbaiki
- **Tampilan header halaman Tema Blog di mobile (`static/style.css?v=39`)**: Menambahkan `gap: 1rem` dan `flex-wrap: wrap` pada `.dashboard-header`, `flex-wrap: wrap` pada `.theme-card-actions`, serta aturan responsif `@media (max-width: 640px)` agar judul, deskripsi, dan tombol aksi `.theme-header-actions` (Reset ke Tema Bawaan & Kembali ke Dashboard) bertumpuk rapi tanpa teks terjepit atau terpotong ke kanan di layar kecil. Versi cache stylesheet dinaikkan ke `style.css?v=39` di `templates/base.html` dan `templates/landing.html`.

---

## 2026-12-20

### Ditambahkan
- **Tautan panduan & tombol Reset ke Tema Bawaan di Dashboard → Tema**: Menyisipkan tautan panduan pembuatan tema dan CSS kustom (`https://docs.qata.blog/membuat-tema-dan-css-custom`) pada bagian **CSS Kustom** di `templates/dashboard/tema.html`, serta menambahkan tombol **Reset ke Tema Bawaan** (`POST /dashboard/tema/reset` di `dashboard.py`) yang mengembalikan `theme_preference` ke `light` (**Standar Terang**) sekaligus membersihkan `custom_css`. Dilengkapi terjemahan ID/EN di `i18n.py`, penataan `.theme-header-actions` dan `.custom-css-guide` di `static/style.css?v=38` (`templates/base.html`, `templates/landing.html`), serta unit test tambahan di `tests/test_custom_css.py`.
- **Fitur CSS Kustom di Dashboard → Tema**: Menambahkan editor **CSS Kustom** pada `templates/dashboard/tema.html` (beserta gaya di `static/style.css?v=37` dan terjemahan ID/EN di `i18n.py`) yang memungkinkan setiap penulis mengatur tampilan 5 halaman publik blognya (**Beranda**, **Artikel**, **Tulisan**, **Tentang**, dan **Halaman Kustom**) secara mandiri. CSS disimpan di kolom baru `users.custom_css` (`database.py`, `auth.py`), divalidasi di `themes.py` (batas maks. 25 KB serta menolak `@import`, `url(...)`, `expression(...)`, `javascript:`, dan `</style>`), dan disajikan melalui endpoint terpisah `GET /<username>/custom.css` (`public.py`) dengan header `Content-Type: text/css`, `X-Content-Type-Options: nosniff`, serta cache agresif `immutable` berbasis hash `?v=...`. Halaman platform dan dashboard tidak terpengaruh. Dilengkapi unit test `tests/test_custom_css.py`.

---

## 2026-12-19

### Diubah
- **Judul/nama blog di header dapat diklik menuju beranda penulis**: Membungkus `<h1>{{ user['display_name'] }}</h1>` pada `.profile-block` dengan tautan `<a href="{{ blog_url(user) }}">` di 4 template publik pengguna (`templates/public/blog.html`, `archive.html`, `tentang.html`, `page.html`), serta menyesuaikan gaya tautan `.profile-block h1 a` pada `static/style.css` (`?v=36` di `templates/base.html` dan `templates/landing.html`) dan tema editorial `murni.css`, `poster.css`, dan `mesin-tik.css` (`?v=4` di `templates/base.html`).
- **Pindahkan blok bio/deskripsi beranda blog ke bawah navigasi**: Memindahkan blok `landing_page` / `user['bio']` ke bawah `<nav class="profile-nav">` di dalam `.profile-block` pada `templates/public/blog.html` agar posisi judul blog (`<h1>`) dan navigasi seragam di semua halaman pengguna (`blog.html`, `archive.html`, `tentang.html`, `page.html`). Menambahkan aturan jarak atas `.profile-nav + p` / `.profile-nav + .blog-landing-content` di `static/style.css` (`?v=35` di `templates/base.html` dan `templates/landing.html`) serta menyesuaikan margin atas di `static/themes/koran.css` dan `static/themes/murni.css` (cache-busting tema editorial dinaikkan ke `?v=3`).
- **Hapus branding Qata dari header halaman publik pengguna**: Menghapus blok `<header class="site-header">` dari 5 template halaman blog pengguna (`templates/public/blog.html`, `post.html`, `archive.html`, `tentang.html`, dan `page.html`) serta membersihkan aturan CSS `.site-header`, `.wordmark`, dan `.header-links` yang tidak lagi terpakai di 4 tema editorial (`static/themes/koran.css`, `murni.css`, `poster.css`, dan `mesin-tik.css`, dengan cache-busting `?v=2` di `templates/base.html`). Perubahan ini berlaku konsisten di seluruh 8 tema (4 standar + 4 editorial), termasuk halaman pratinjau tema dan pratinjau draf tulisan, sehingga branding Qata pada blog pengguna kini hanya tampil di footer dan navigasi ganda di bagian atas hilang. Halaman platform Qata (`index.html`, `explore.html`, `donasi.html`) tetap mempertahankan header platform.

### Diperbaiki
- **Pergeseran tata letak horizontal saat berpindah antar halaman blog**: Menambahkan `scrollbar-gutter: stable` dan `background: var(--paper)` pada `html` di `static/style.css` (`?v=36`) agar kemunculan atau hilangnya scrollbar vertikal ketika berpindah dari beranda ke halaman lain (`Tulisan`, `Tentang`, halaman kustom) tidak menggeser posisi konten di seluruh 8 tema.

---

## 2026-12-18

### Ditambahkan
- **Rangkaian tes otomatis jalur kritis (`tests/`)**: Menambahkan pengujian otomatis berbasis `unittest` bawaan Python (tanpa dependensi baru dan terisolasi memakai SQLite sementara) untuk menguji alur pendaftaran/login/rate-limit & lupa/reset password (`tests/test_auth.py`), siklus draf–terbit–hapus & pencarian FTS5 (`tests/test_publish_search.py`), impor/ekspor Markdown (`tests/test_markdown_io.py`), serta backup SQLite WAL & arsip lengkap (`tests/test_backup.py`).
- **Pencarian tulisan berbasis SQLite FTS5 (`database.py`, `public.py`, `dashboard.py`)**: Menambahkan tabel virtual `posts_fts` (*external content* dari `posts` dengan tokenizer `unicode61 remove_diacritics 2`), trigger sinkronisasi otomatis (`INSERT`, `DELETE`, `UPDATE OF title, content`), *backfill* otomatis saat `init_db()`, serta sanitasi query dan format snippet `<mark>` tahan XSS. Pencarian aktif di `/jelajahi?q=...` (tulisan publik terbit), `/<username>/tulisan?q=...` (blog penulis), dan `/dashboard/?q=...` (termasuk draf penulis), lengkap dengan tag `<meta name="robots" content="noindex, follow">` pada halaman hasil pencarian publik, terjemahan ID/EN di `i18n.py`, dan gaya bertema di `static/style.css?v=34`.
- **Integrasi pengiriman email via Resend (`mailer.py`)**: Menambahkan modul `mailer.py` berbasis `urllib.request` (tanpa dependensi eksternal baru) untuk mengirim email transaksional melalui Resend REST API (`RESEND_API_KEY`, `QATA_MAIL_FROM`, `QATA_MAIL_REPLY_TO`), lengkap dengan antarmuka CLI uji kirim (`python mailer.py --to <email>`).
- **Fitur Lupa Password & Reset Password mandiri**: Menambahkan tabel `password_reset_tokens` dan `password_reset_attempts` di `database.py`, rute `/lupa-password` dan `/reset-password/<token>` di `auth.py` (token acak 32-byte disimpan sebagai hash SHA-256, berlaku 60 menit, sekali pakai, rate limiting per IP dan per email, dukungan Cloudflare Turnstile, serta respons generik anti-enumerasi email), tautan "Lupa password?" di `templates/auth/masuk.html`, halaman `templates/auth/lupa_password.html` dan `templates/auth/reset_password.html`, serta terjemahan ID/EN di `i18n.py`.

### Diubah
- **Konfigurasi & header keamanan untuk reset password (`app.py`)**: Menambahkan konfigurasi `RESEND_API_KEY`, `QATA_MAIL_FROM`, `QATA_MAIL_REPLY_TO`, dan variabel konteks `mail_enabled`, mengecualikan `/lupa-password` serta `/reset-password/...` dari routing subdomain agar selalu diarahkan ke domain utama, serta menetapkan `Cache-Control: no-store` dan `Referrer-Policy: no-referrer` pada halaman reset password.

---

## 2026-12-17

### Dihapus
- **Folder `promo/` dikeluarkan dari repositori**: Materi animasi iklan (`promo/`) tidak lagi di-track Git dan kini masuk `.gitignore`; berkas tetap ada di komputer lokal. Entri-entri di bawah ini mencatat riwayat pembuatannya.

### Ditambahkan
- **Animasi iklan media sosial (9:16, 15 detik)**: Menambahkan folder `promo/` berisi `index.html` (animasi HTML/CSS/JS berbasis garis waktu, memakai font Literata & IBM Plex Sans lokal serta palet 4 tema Qata) dan `render.mjs` (perekam frame via Chrome/Edge + ffmpeg menjadi `qata-iklan-9x16.mp4`, 1080×1920, 30 fps, tanpa audio). Alur: "Internet itu bising" → mengetik Markdown → ganti 4 tema → fitur tanpa iklan/pelacak/RSS/like tanpa akun → logo & ajakan `qata.blog`. Dependensi `node_modules` tidak ikut di-commit.

### Diubah
- **Audio untuk animasi iklan** (`promo/audio.mjs`, `promo/render.mjs`): menambahkan musik & efek suara hasil sintesis kode (bebas lisensi) yang disinkronkan dengan animasi: ping notifikasi dan dengung tidak nyaman saat adegan "bising", efek *whoosh* saat kartu keluar, ketikan keyboard lembut per karakter, pad akord hangat (Cmaj9 → Am9 → Fmaj7 → Cmaj9), denting saat pergantian tema, nada marimba untuk tiap kartu fitur, dan denting penutup saat logo muncul. `render.mjs` kini menggabungkan `audio.wav` ke video final (AAC) bila berkas audio ada.
- **Revisi teks & durasi animasi iklan** (`promo/index.html`, `promo/render.mjs`): durasi menjadi 17 detik karena adegan "Internet itu bising." diperpanjang ±2 detik (teks muncul lebih awal dan kartu pengganggu keluar lebih lambat; kartu cookie digeser agar tidak menutupi teks). Teks diganti: "Fokus pada tulisan.", "Tulis dan baca dengan tenang.", kartu fitur "Like tanpa akun" menjadi "Daftar dengan mudah", dan penutup menjadi "Ruang tenang untuk menulis."

---

## 2026-12-16

### Ditambahkan
- **Impor & Ekspor Markdown untuk Penulis**: Menambahkan halaman `/dashboard/impor-ekspor` beserta modul `markdown_io.py`, rute di `dashboard.py`, template `templates/dashboard/impor_ekspor.html`, tautan menu di dashboard penulis, dan terjemahan ID/EN di `i18n.py`. Penulis kini dapat mengunggah 1 file `.md`/`.markdown` atau arsip `.zip` (hingga 100 file) untuk mengimpor tulisan beserta metadata frontmatter YAML (`title`, `slug`, `date`/`published_at`, atau fallback heading `# Judul` / nama file) dengan opsi status draf/terbit serta penegakan izin gambar, maupun mengunduh seluruh tulisan miliknya dalam satu arsip `.zip` berisi file `.md` ber-frontmatter.

### Diperbaiki
- **Tampilan & responsivitas tabel Markdown di artikel**: Menambahkan gaya tabel khusus di bawah `.post-content` dan `.article-body` pada `static/style.css` (dinaikkan ke `style.css?v=33` di `templates/base.html` dan `templates/landing.html`) agar tabel memakai font sans-serif yang rapi, lebar kolom pertama minimum, header berwarna lembut sesuai variabel tema, garis batas halus, serta `word-break: normal` agar kata di kolom sempit tidak terpotong di tengah. Fungsi `render_markdown()` di `dashboard.py` dan `public.py` kini juga membungkus tabel dengan `<div class="table-responsive" tabindex="0" role="region" aria-label="Tabel">` agar dapat digulir horizontal dengan nyaman dan aksesibel di layar kecil.

---

## 2026-12-15

### Ditambahkan
- **Filter "Hari Ini" (`today`) pada Trafik & Analitik**: Menambahkan opsi rentang `Hari Ini` (`Today`) di bagian Trafik & Analitik pada `/dashboard/sistem` (`analytics.py`, `i18n.py`, `templates/dashboard/sistem.html`, `static/style.css` + `style.css?v=32`) yang memfilter seluruh statistik di bawahnya (ringkasan kunjungan, halaman & postingan terpopuler, sumber klik, negara pengunjung, dan perangkat) khusus untuk hari ini (WIB) serta menyembunyikan grafik tren harian saat mode 1 hari dipilih.

### Diubah
- **Perpanjangan masa simpan sesi login browser**: Mengubah masa simpan sesi login dari *session-only cookie* (habis saat browser ditutup) menjadi **30 hari (*sliding*)** melalui `session.permanent = True`, `login_user(user, remember=True)`, `PERMANENT_SESSION_LIFETIME`, `REMEMBER_COOKIE_DURATION`, dan `REMEMBER_COOKIE_REFRESH_EACH_REQUEST` di `app.py` dan `auth.py` agar pengguna tidak perlu login berulang kali dalam sehari.

---

## 2026-12-11

### Ditambahkan
- **Dokumentasi riwayat perubahan & aturan agen**: Menambahkan `doc/CHANGELOG.md` yang merangkum seluruh sejarah perubahan Qata sejak rilis awal, menautkannya di `doc/README.md`, mengizinkannya di `.gitignore`, serta menambahkan `AGENTS.md` agar setiap pembaruan berikutnya otomatis dicatat oleh agen.

### Diubah & Diperbaiki
- **Waktu terbit postingan (`published_at`)** (`045273f`): Menambahkan kolom `published_at` pada tabel `posts` beserta migrasi otomatis (`init_db()` melakukan *backfill* `published_at = created_at` untuk postingan yang sudah terbit, sedangkan draf tetap `NULL`). Postingan kini mencatat waktu terbit saat pertama kali dipublikasikan (bukan saat draf dibuat), mempertahankan waktu terbit ketika postingan diedit ulang, serta mengurutkan dan menampilkan tanggal berdasarkan `published_at` di beranda, Jelajahi, blog pengguna, arsip, RSS, sitemap, JSON-LD, dan dashboard penulis.

---

## 2026-12-10

### Ditambahkan
- **Statistik 5 teratas & zona waktu WIB** (`fc8cf81`): Memperluas tampilan statistik global admin untuk menampilkan daftar 5 teratas dan menyeragamkan patokan waktu pelaporan ke WIB (GMT+7).
- **Preload font utama** (`2d198a9`): Menambahkan `<link rel="preload">` untuk `ibm-plex-sans-latin.woff2` dan `literata-normal-latin.woff2` di template `base.html` dan `landing.html`, serta menyamakan versi cache-buster `style.css?v=31`.

### Diperbaiki
- **Aksesibilitas hasil audit PageSpeed Insights** (`2d198a9`):
  - Menyesuaikan token warna `--ink-faint` pada 4 tema (`light`, `dark`, `sepia`, `forest`) agar memenuhi rasio kontras minimum WCAG AA ($\ge 4.5:1$).
  - Menambahkan garis bawah default pada link inline di `.landing-login-hint` dan `.footer-left` agar dapat dibedakan tanpa bergantung pada warna saja.
  - Memperbaiki urutan heading agar berjenjang (`h1` → `h2` → `h3`) dengan mengubah `.section-label` dari `<div>` menjadi `<h2>` di beranda, blog pengguna, dan bagian tulisan lainnya.

---

## 2026-12-09

### Ditambahkan
- **Statistik global admin** (`f5ba14c`): Menambahkan modul `analytics.py` dan tabel agregasi harian (`analytics_daily_pages`, `analytics_daily_referrers`, `analytics_daily_countries`, `analytics_daily_devices`) untuk merekam dan menampilkan metrik kunjungan secara agregat di `/dashboard/sistem`.

### Diubah & Dihapus
- **Whitelist folder `doc/` di `.gitignore`** (`f5ba14c`): Mengatur agar isi `doc/` diabaikan secara default dan hanya dokumen publik tertentu yang di-track di repositori; menghapus `doc/setup-subdomain-vps.md` dari repo publik.

---

## 2026-12-08

### Ditambahkan
- **Proteksi Cloudflare Turnstile** (`d443054`): Menambahkan verifikasi Cloudflare Turnstile pada halaman masuk (`/masuk`) dan pendaftaran (`/daftar`) untuk mencegah pendaftaran dan login otomatis oleh bot.

---

## 2026-12-06

### Ditambahkan
- **Persetujuan Syarat & Privasi saat daftar** (`f3a6e80`): Mewajibkan pengguna mencentang kotak persetujuan Ketentuan Layanan dan Kebijakan Privasi pada halaman pendaftaran.
- **Link footer landing yang dapat diedit admin** (`72bd6c9`): Menambahkan pengaturan tautan footer beranda (Ketentuan, Privasi, Dokumentasi, Peta Jalan) di panel admin landing.
- **Cadangan database untuk Super Admin** (`626673c`, `247cc80`): Menambahkan fitur unduh backup dan riwayat hingga 10 versi cadangan pada `/dashboard/sistem` dengan tata letak tab dan dropdown pilihan versi.

### Diubah
- **Pembatasan embed gambar Markdown** (`d8ee446`): Membatasi penyematan gambar dalam konten Markdown hanya untuk akun Premium atau akun yang diberi izin unggah gambar, lengkap dengan pesan error yang jelas saat menyimpan maupun pratinjau.
- **Penyederhanaan dashboard & feed global** (`72bd6c9`, `8964aeb`, `247cc80`): Mengecualikan akun dokumentasi `docs` dari feed global (beranda & Jelajahi), menyederhanakan menu dashboard, menghapus field *Bio* yang redundan dari pengaturan profil, serta mengalihkan pengguna yang sudah login apabila mengakses `/masuk` atau `/daftar`.

### Diperbaiki
- **Isolasi session cookie lintas subdomain** (`2b39982`): Mengganti nama session cookie dan membersihkan cookie lama agar sesi subdomain (`username.qata.blog`) tidak saling menimpa sesi domain utama.
- **Keamanan & kestabilan** (`c717a1a`, `72bd6c9`, `9c78259`): Menambahkan hardening validasi URL website profil, mengaktifkan flag cookie `Secure`, memperbaiki escaping XML di feed RSS, membersihkan key i18n yang tidak terpakai, menambahkan template `preview_empty.html` untuk mencegah error 500 saat pratinjau konten kosong, serta memperbaiki penyimpanan profil, pembuatan halaman bawaan user, dan tautan header dashboard.

---

## 2026-12-03

### Ditambahkan
- **Sistem 8 tema blog & pratinjau langsung** (`a05c73a`): Menambahkan modul `themes.py`, galeri pilihan tema di `/dashboard/tema`, font `Special Elite`, serta 4 tema visual baru (`koran`, `mesin-tik`, `murni`, `poster`) melengkapi 4 palet bawaan (`light`, `dark`, `sepia`, `forest`) dengan dukungan pratinjau langsung (*live preview*).

---

## 2026-11-28

### Diubah & Dihapus
- **Pembersihan modul & perapian skrip migrasi** (`ab2c875`): Menghapus integrasi monitoring `sdmfsrd` dari halaman sistem, memindahkan skrip migrasi (`migrate.py`, `migrate_reading_time.py`, `migrate_theme.py`) ke folder `scripts/`, menambahkan `doc/screenshot.png`, serta memperbarui dokumentasi dan `requirements.txt`.

---

## 2026-11-26

### Ditambahkan
- **Dukungan multibahasa (ID/EN) & PayPal QR** (`4d5b7fe`): Menambahkan modul `i18n.py` dengan deteksi bahasa otomatis serta pengalih bahasa ID/EN di seluruh halaman publik, autentikasi, dan dashboard; menambahkan opsi pembayaran menggunakan PayPal QR (`static/img/paypal-qr.jpg`).

---

## 2026-11-25

### Ditambahkan
- **Fitur Premium QRIS, donasi opsional, & subdomain penulis** (`5283bd9`, `d3a9b29`): Menambahkan alur upgrade akun Premium dan donasi opsional dengan verifikasi bukti pembayaran oleh admin (`/dashboard/admin/pembayaran`, `/dashboard/donasi`), serta middleware/dukungan subdomain pribadi (`username.qata.blog`) beserta pembaruan `.gitignore`.

---

## 2026-11-14

### Diubah
- **Migrasi domain ke `qata.blog`** (`9c960d2`): Memperbarui seluruh referensi domain dari `qata.my.id` menjadi `qata.blog` di konfigurasi aplikasi, dokumentasi, `robots.txt`, `security.txt`, dan template.

---

## 2026-11-12

### Ditambahkan & Diperbaiki
- **Integrasi Letterbird & akun Threads** (`b378944`, `8d41574`): Menambahkan kolom profil `threads` dan `letterbird` beserta tampilannya di halaman profil, halaman Tentang, dan bagian bawah artikel; menetapkan dimensi eksplisit pada ikon Letterbird.

---

## 2026-11-09

### Ditambahkan & Diubah
- **Peningkatan SEO** (`8c76e88`, `3f292fa`): Memperbaiki struktur URL pada sitemap, menambahkan `meta description`, tag `canonical`, skema JSON-LD (`BlogPosting`), serta internal linking (*tulisan lainnya*) pada halaman artikel. Mengabaikan `static/sitemap.xml` dari git karena dihasilkan otomatis dari database.
- **Keamanan CSP berbasis nonce** (`2bfb777`): Memigrasikan Content-Security-Policy (CSP) ke mekanisme `nonce` per permintaan dan menghapus `unsafe-inline` pada skrip maupun style inline.

---

## 2026-11-06

### Ditambahkan
- **Header `Permissions-Policy` & `security.txt`** (`fc134b2`, `ae16451`): Menambahkan header HTTP `Permissions-Policy` serta berkas `/.well-known/security.txt` beserta alamat email kontak keamanan berdasarkan hasil audit webscan.

---

## 2026-10-23 – 2026-10-25

### Diubah & Diperbaiki
- **Auto-resize gambar di sisi browser** (`14ed798`): Mengubah ukuran gambar langsung di browser sebelum dikirim ke server untuk kompresi WebP agar unggahan lebih cepat dan hemat bandwidth.
- **Penyempurnaan UX CTA & tombol bagikan** (`686d715`, `52d61f2`): Menyederhanakan tombol bagikan menjadi ikon saja dengan tooltip khusus desktop (`hover:hover`), menghapus span label salin yang berlebih, serta merapikan tata letak CTA di landing page.

---

## 2026-10-12 – 2026-10-14

### Ditambahkan
- **Pratinjau tulisan, simpan draf di editor, & tombol bagikan** (`3150ff8`, `33c4c77`): Menambahkan fitur pratinjau tulisan sebelum terbit, simpan draf tanpa keluar dari halaman editor, tautan panduan Markdown, serta tombol bagikan ke X, Facebook, WhatsApp, Salin Tautan, dan Web Share API.
- **Halaman Jelajahi (`/jelajahi`)** (`dfc85e8`): Menambahkan halaman penemuan tulisan publik dengan filter *Acak*, *Terbaru*, dan *Populer*, lengkap dengan cuplikan teks dan paginasi.

### Diubah & Diperbaiki
- **Kewajiban `SECRET_KEY` & perapian navigasi dashboard** (`e771273`, `06c58d0`, `dfc85e8`): Menghapus fallback default `SECRET_KEY` sehingga wajib diset lewat environment variable; memperbaiki posisi tautan *Lihat Blog Saya* dan tombol *Kembali ke Dashboard*.

---

## 2026-10-08

### Ditambahkan
- **Security headers HTTP** (`1a20a04`): Menambahkan header keamanan `X-Frame-Options`, `Content-Security-Policy`, `Strict-Transport-Security` (HSTS), dan `X-XSS-Protection` pada setiap respons aplikasi.

---

## 2026-10-04

### Ditambahkan
- **Mode pendaftaran, anti-bot, & manajemen akun** (`d738ab8`, `2e5c07b`): Menambahkan mode pendaftaran (`open`, `invite`, `closed`), proteksi honeypot & rate limit pada pendaftaran/login (anti brute-force), reset password oleh admin, serta halaman ganti password mandiri bagi pengguna.
- **Unggah gambar WebP & kontrol izin** (`5dbcd4d`, `563a8da`, `6b4a514`, `73bd85b`): Menambahkan fitur unggah gambar di editor tulisan dan halaman dengan konversi otomatis ke WebP dan resize maksimal 1200px, batas lebar gambar di artikel, serta pengaturan izin unggah gambar per pengguna di panel admin.
- **Halaman donasi QRIS & sitemap dinamis** (`6b4a514`, `7362d92`): Menambahkan halaman donasi QRIS di dashboard (`static/img/qris.jpg`), otomatisasi generasi `sitemap.xml` dinamis dari database, serta pembaruan `README.md` dan `robots.txt`.

### Diperbaiki
- **Responsivitas tabel dashboard & admin** (`6b4a514`, `f22e180`): Merapikan garis tabel dashboard dan menyusun tabel pengguna di panel admin agar tetap muat pada layar sempit.

---

## 2026-09-18 – 2026-09-28

### Ditambahkan & Diubah
- **Desain ulang antarmuka & tipografi lokal** (`5e077e2`, `e598f8e`, `41b7894`): Merombak tampilan Qata dengan font self-hosted `Literata` dan `IBM Plex Sans`, token warna tenang, tata letak baru, paginasi 5 tulisan di dashboard, pembatasan 3 tulisan terbaru/populer, perapian footer, serta penambahan tombol/input Instagram di form pendaftaran.

---

## 2026-07-09 – 2026-07-25

### Ditambahkan
- **Waktu baca & waktu relatif** (`3edf920`, `10ddf4c`): Menambahkan perhitungan estimasi waktu baca dan format waktu relatif pada daftar tulisan serta arsip.
- **Tema blog per pengguna** (`459b51c`, `c02b762`, `c271483`): Menambahkan pilihan tema blog per pengguna (`Terang`, `Gelap`, `Sepia`, dan `Forest`) serta memperbaiki tampilan logo di tema gelap.
- **Logo SVG, favicon, SEO dasar, & monitoring sistem** (`7fd734f`, `38d2e9f`, `367fe84`, `fafdc16`): Menambahkan `robots.txt`, `sitemap.xml`, logo SVG (`qata-logo.svg`), favicon baru, monitoring status `sdmfsrd` di halaman sistem, serta dokumentasi `TECH_STACK.md` dan `requirements.txt`.

### Diperbaiki & Dihapus
- **Perbaikan bug, lokasi CSS, & pembersihan repo** (`1b8ef98`, `b16bf26`, `f27a20b`, `e9dbd44`, `a52792a`, `f7b64e3`, `f0efddc`, `37a4a0c`, `b2c63e3`, `10ddf4c`): Memindahkan `style.css` ke `static/` dengan cache-busting `?v=`, menambahkan underline tautan di isi artikel, memperbaiki footer flex & tampilan mobile, membaca IP asli pengunjung via `ProxyFix` untuk fitur like, memperbaiki `theme_preference` dan tampilan tautan media sosial di halaman Tentang, serta membersihkan folder `__pycache__/` dan `backup/` dan memperkuat `.gitignore`.

---

## 2026-06-07 – 2026-06-30

### Ditambahkan
- **Rilis awal platform Qata** (`532b822`): Membangun fondasi aplikasi blogging minimalis berbasis Flask dan SQLite meliputi sistem autentikasi dan kode undangan, editor tulisan Markdown, halaman statis kustom, dashboard penulis & admin, halaman blog publik, dan utilitas migrasi awal.
- **RSS feed, Markdown landing, & arsip** (`ee06e4c`, `03bcdf1`, `5fa77ce`): Menambahkan RSS feed per penulis, dukungan Markdown pada deskripsi dan daftar fitur di landing page, halaman arsip tulisan (`/tulisan`), serta daftar tulisan terbaru dan populer.
- **Dokumentasi proyek & keamanan awal** (`2d5cf09`, `7001625`, `2ec33ff`, `c05f547`, `7bd412c`): Menambahkan `README.md`, `doc/qata-dokumentasi-teknis.md`, dan `doc/qata-panduan-pengguna.md`, memindahkan `SECRET_KEY` ke environment variable, serta mengatur `.gitignore`.

### Diubah & Dihapus
- **Pembersihan struktur awal** (`5baa859`, `60587aa`, `5a64b05`, `e9f1ee7`): Menghapus file template/CSS duplikat, memperbaiki typo tag Jinja di `blog.html`, serta menghapus `qata.code-workspace`.
