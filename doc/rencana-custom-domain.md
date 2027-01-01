# Rencana Penerapan Fitur Custom Domain — Qata

Dokumen ini berisi rencana teknis, prasyarat infrastruktur, dan checklist langkah demi langkah untuk menerapkan fitur **Custom Domain** (misalnya `blog.namaku.com` atau `namaku.com`) bagi pengguna Premium di **Qata** (`qata.blog`).

---

## 1. Ringkasan Arsitektur

Qata saat ini berjalan di VPS (1 vCPU / 1 GB RAM, Ubuntu 22.04 LTS) dengan stack:

```text
Internet
   │
   ▼
Cloudflare (DNS + Cloudflare for SaaS / SSL Termination)
   │
   ▼
Nginx (Reverse Proxy, meneruskan Host & X-Forwarded-Host)
   │
   ▼
Gunicorn (127.0.0.1:8000)
   │
   ▼
Flask Application (SubdomainRouterMiddleware + Custom Domain Lookup)
   │
   ▼
SQLite Database (WAL mode)
```

### Mengapa Cloudflare for SaaS?
- **Beban SSL/TLS di Cloudflare:** Penerbitan, pembaruan, dan *TLS handshake* untuk setiap domain pengguna ditangani oleh Cloudflare Edge, sehingga VPS 1C 1G tidak terbebani.
- **Biaya:** Tersedia pada paket Cloudflare Free — **100 custom hostnames pertama/bulan gratis**, lalu **\$0.10/hostname/bulan** setelahnya (memerlukan metode pembayaran aktif di akun Cloudflare).

---

## 2. Prasyarat Infrastruktur & Konfigurasi Awal

1. **Aktifkan Cloudflare for SaaS di Dashboard Cloudflare (`qata.blog`):**
   - Buka **SSL/TLS → Custom Hostnames** (atau menu **Cloudflare for Platforms**).
   - Aktifkan fitur (*Enable Cloudflare for SaaS*, tambahkan metode pembayaran jika belum ada).
2. **Buat Fallback Origin:**
   - Di **DNS → Records** zona `qata.blog`, buat record ter-proxy (*awan oranye*), misalnya:
     - `A` record `fallback.qata.blog` → IP VPS Qata (Proxy status: **Proxied**).
   - Di halaman **Custom Hostnames**, tetapkan `fallback.qata.blog` sebagai **Fallback Origin** dan tunggu hingga statusnya **Active**.
3. **Siapkan Cloudflare API Token (untuk otomasi dari backend Qata):**
   - Buat API Token dengan izin minimal: `Zone → SSL and Certificates → Edit` (dan `Read`) khusus untuk zona `qata.blog`.
   - Simpan di `.env` VPS:
     - `CF_ZONE_ID=...`
     - `CF_API_TOKEN=...`
     - `QATA_CUSTOM_DOMAIN_TARGET=fallback.qata.blog`
     - `QATA_CUSTOM_DOMAIN_ENABLED=1`
4. **Konfigurasi Nginx di VPS:**
   - Pastikan blok `server` Nginx untuk Qata menerima request dengan `Host` selain `qata.blog` (misalnya `default_server` atau *catch-all* pada port 80/443 dengan Origin Certificate Cloudflare), serta meneruskan header:
     - `proxy_set_header Host $host;`
     - `proxy_set_header X-Forwarded-Host $host;`
     - `proxy_set_header X-Forwarded-Proto $scheme;`

---

## 3. Rencana Perubahan Kode

### Tahap 1 — Database (`database.py`)
Tambahkan kolom pada tabel `users` (melalui migrasi `ALTER TABLE` yang aman untuk database berjalan):
- `custom_domain TEXT` (unik via indeks `CREATE UNIQUE INDEX IF NOT EXISTS idx_users_custom_domain ON users(custom_domain) WHERE custom_domain IS NOT NULL`)
- `custom_domain_verified INTEGER NOT NULL DEFAULT 0`
- `custom_domain_token TEXT` (token verifikasi kepemilikan DNS/TXT jika diperlukan)
- `custom_domain_cf_id TEXT` (ID *Custom Hostname* dari Cloudflare API agar mudah dicek statusnya atau dihapus)
- `custom_domain_verified_at TEXT`

### Tahap 2 — Modul Helper Custom Domain (`custom_domains.py` atau di `app.py` / `dashboard.py`)
1. **Validasi & Normalisasi Input Domain:**
   - Ubah ke huruf kecil, buang skema (`http://`/`https://`), path, dan port.
   - Validasi format hostname yang sah (tanpa wildcard `*`, tanpa IP address, tanpa `localhost`).
   - Tolak domain terlarang: `qata.blog`, `*.qata.blog`, atau domain yang sudah terdaftar pada akun lain.
2. **Integrasi Cloudflare for SaaS API:**
   - Fungsi mendaftarkan custom hostname (`POST /zones/{zone_id}/custom_hostnames`) dengan metode validasi SSL (`txt` atau `http`).
   - Fungsi mengecek status aktivasi SSL & verifikasi (`GET /zones/{zone_id}/custom_hostnames/{id}`).
   - Fungsi menghapus custom hostname (`DELETE /zones/{zone_id}/custom_hostnames/{id}`) saat pengguna memutuskan domain atau akun dihapus.
3. **Pengecekan DNS Lokal (Opsional / Pra-validasi):**
   - Cek cepat sebelum memanggil API atau untuk memberi umpan balik jelas ke pengguna (misal memakai `dnspython` atau DNS-over-HTTPS) apakah `CNAME` / `A` record sudah mengarah ke target.

### Tahap 3 — Middleware Routing & Keamanan (`app.py`)
Perluas `SubdomainRouterMiddleware` (atau ganti namanya menjadi `HostRouterMiddleware` dengan tetap menjaga kompatibilitas):
1. **Deteksi Host:**
   - Jika `host == base_domain`: proses normal.
   - Jika `host.endswith('.' + base_domain)`: jalankan logika subdomain (`<username>.qata.blog`) yang sudah ada.
   - Jika `host` adalah domain lain: lakukan lookup ke database (gunakan *in-memory cache* dengan TTL singkat, misalnya 60 detik, dan invalidasi saat domain diubah/dihapus) untuk mencari pengguna dengan `custom_domain = host`, `custom_domain_verified = 1`, `is_active = 1`, dan `(is_premium = 1 OR is_admin = 1)`.
2. **Aturan Routing untuk Custom Domain:**
   - Jika tidak ditemukan di database → kembalikan `404 Not Found` (mencegah *Host header injection* atau domain asing menumpang tampil).
   - Teruskan (`PASSTHROUGH`) rute bersama: `/static/`, `/like/`, `/lang/`, `/.well-known/`, `/favicon.ico`, `/robots.txt`.
   - Arahkan (`302 Found`) rute platform & akun ke `https://qata.blog/...`: `/dashboard`, `/dashboard/*`, `/masuk`, `/daftar`, `/keluar`, `/lupa-password`, `/reset-password/*`, `/jelajahi`, `/explore`, `/discover`.
   - Arahkan (`301`) path berawalan `/<username>` ke root custom domain (mis. `domain.com/<username>/tulisan` → `domain.com/tulisan`).
   - Petakan `/` → `/<username>` dan `/<path>` → `/<username>/<path>`, serta set `environ['HTTP_X_QATA_CUSTOM_DOMAIN_USER'] = username` dan `environ['HTTP_X_QATA_CUSTOM_DOMAIN_HOST'] = host`.
3. **Context & Security Headers:**
   - Set `g.custom_domain_user` dan `g.custom_domain_host` di `set_request_context()`.
   - Pastikan cookie sesi (`qata_session`, `qata_remember`) tetap terikat ke domain utama `qata.blog` (dashboard & login selalu lewat `qata.blog`).
   - Pastikan `Strict-Transport-Security` pada custom domain tidak memakai `includeSubDomains` jika pengguna memiliki subdomain lain di luar Qata, atau atur header dengan aman.

### Tahap 4 — Helper URL, Redirect Kanonis, & SEO (`app.py`, `public.py`, template)
1. **Perbarui `blog_url()` di `app.py`:**
   - Jika pengguna memiliki `custom_domain` yang aktif & terverifikasi (dan fitur diaktifkan), gunakan `https://<custom_domain><subpath>` (atau path relatif jika request memang sedang berada di host custom domain tersebut).
2. **Perbarui `_check_subdomain_redirect()` di `public.py`:**
   - Jika pemilik blog punya custom domain aktif dan pengunjung mengakses lewat `qata.blog/<username>` atau `<username>.qata.blog`, arahkan (`301`) ke `https://<custom_domain>/...`.
   - Jika pengunjung mengakses lewat custom domain yang sudah tidak aktif / akun tidak lagi Premium, arahkan (`302`) kembali ke URL utama/subdomain yang valid.
3. **Canonical, Open Graph, RSS, & Sitemap:**
   - Pastikan `<link rel="canonical">`, `og:url`, tautan item di `/rss`, dan entri di `sitemap.xml` menggunakan custom domain aktif agar tidak terjadi duplikasi indeks SEO.

### Tahap 5 — Dashboard Pengguna, Admin, & Terjemahan (`dashboard.py`, `templates/dashboard/`, `i18n.py`)
1. **Pengaturan Custom Domain di Dashboard (khusus Premium/Admin):**
   - Tambahkan bagian/halaman pengaturan **Custom Domain** (misalnya di `/dashboard/pengaturan` atau tab khusus `/dashboard/domain`).
   - Tampilkan form input domain, instruksi DNS (`CNAME` ke `fallback.qata.blog` / instruksi apex domain + `TXT` record verifikasi jika ada), status aktivasi (*Menunggu DNS*, *Memproses SSL*, *Aktif*), tombol **Cek Status / Verifikasi**, dan tombol **Putuskan Domain**.
   - Untuk akun gratis, tampilkan informasi bahwa fitur ini eksklusif untuk akun **Premium** (mengarah ke `/dashboard/donasi`).
2. **Panel Admin:**
   - Tampilkan daftar pengguna yang memakai custom domain (dan opsi memutus paksa domain jika ada penyalahgunaan).
3. **Terjemahan (`i18n.py`):**
   - Tambahkan seluruh teks UI dan pesan error dalam bahasa Indonesia (`id`) dan Inggris (`en`).

### Tahap 6 — Pengujian & Dokumentasi (`tests/`, `doc/`)
1. **Unit Test (`tests/test_custom_domain.py`):**
   - Validasi format domain & pemblokiran domain terlarang/duplikat.
   - Routing `HTTP_HOST` custom domain ke beranda blog, tulisan, halaman statis (`/tentang`, `/page/<slug>`), dan `/rss`.
   - Penolakan host tak dikenal (`404`).
   - Redirect `/dashboard`, `/masuk`, `/reset-password` ke `qata.blog`.
   - Redirect kanonis dari `qata.blog/<username>` / `<username>.qata.blog` → custom domain.
   - Mocking panggilan Cloudflare API saat tambah/cek/hapus custom hostname.
2. **Dokumentasi:**
   - Perbarui `doc/qata-panduan-pengguna.md` dengan panduan menghubungkan domain pribadi (Cloudflare, Niagahoster, Rumahweb, Namecheap, dll.).
   - Perbarui `doc/qata-dokumentasi-teknis.md` dan `doc/CHANGELOG.md`.

---

## 4. Skema Paket, Harga, Upgrade, & Kode Diskon

> **Status:** Skema final disepakati — **belum dieksekusi**.

### Pendekatan Custom Domain (BYOD + Affiliate)
- Qata **tidak menjual domain sendiri**. Pengguna membeli domain di registrar pilihannya masing-masing (*bring your own domain* / BYOD).
- Qata menyediakan **link *affiliate*** ke beberapa penyedia domain populer (mis. DomaiNesia, Niagahoster, Rumahweb, Namecheap, Porkbun).
- Di halaman checkout & dashboard pengaturan domain, tampilkan:
  - **Panduan langkah setup DNS** per registrar (mis. `CNAME` ke `fallback.qata.blog` untuk subdomain, atau `CNAME flattening`/`ALIAS` untuk apex domain + `TXT` verifikasi bila diminta Cloudflare).
  - **Tombol Cek Propagasi DNS & Status SSL** langsung di dashboard menggunakan **DNS-over-HTTPS** (`https://cloudflare-dns.com/dns-query`) dan API Cloudflare for SaaS, menampilkan status DNS serta status sertifikat SSL secara jelas.

### 4 Opsi Paket (Metode Pembayaran Tetap QRIS / PayPal + Konfirmasi Admin)

| Paket | Harga | Fitur | Masa Aktif |
| :--- | :---: | :--- | :--- |
| **Premium Tahunan** | **Rp 50.000 / \$5** per tahun | Fitur Premium saat ini & yang akan datang | 1 tahun sejak dikonfirmasi admin; otomatis turun ke Gratis saat jatuh tempo jika tidak diperpanjang. |
| **Premium Sekali Bayar** | **Rp 250.000 / \$25** | Fitur Premium saat ini & yang akan datang | Aktif selamanya setelah dikonfirmasi admin. |
| **Platinum Tahunan** | **Rp 100.000 / \$10** per tahun | Semua fitur Premium Tahunan + Custom Domain (BYOD) | 1 tahun sejak dikonfirmasi admin; otomatis turun ke Gratis saat jatuh tempo jika tidak diperpanjang. |
| **Platinum Sekali Bayar** | **Rp 500.000 / \$50** | Semua fitur Premium Sekali Bayar + Custom Domain (BYOD) | Aktif selamanya setelah dikonfirmasi admin. |

### Status Pengguna Premium Lama (Rp 25.000)
- Pengguna yang sudah menyumbang Rp 25.000 sebelum skema baru ini berlaku otomatis tetap melekat sebagai **Premium Sekali Bayar (*Lifetime* / *Early Supporter*)**.
- Jika ingin naik ke paket **Platinum**, admin dapat memberikan harga khusus melalui fitur **kode diskon**.

### Aturan Upgrade Paket
- **Tahunan → Tahunan** (mis. Premium Tahunan → Platinum Tahunan):
  - Harga paket baru **dikurangi kredit pro-rata sisa masa aktif** langganan sebelumnya: `kredit = harga_paket_lama * (sisa_hari / 365)`.
  - Masa aktif paket baru menjadi **+1 tahun penuh (365 hari)** sejak aktivasi upgrade.
- **Menuju Sekali Bayar (*Lifetime*)**:
  - **Tidak dikurangi pro-rata sisa langganan tahunan** (bayar harga penuh paket Sekali Bayar, kecuali jika memakai **kode diskon**).
  - *Catatan:* Untuk pemegang **Premium Sekali Bayar** yang naik ke **Platinum Sekali Bayar**, cukup bayar selisihnya (atau gunakan kode diskon khusus *Early Supporter*).

### Fitur Kode Diskon (*Promo Code*)
- Admin dapat membuat dan mengelola kode diskon di panel Admin:
  - Tipe potongan: nominal tetap (`Rp` / `\$`) atau persentase (`%`).
  - Opsional: berlaku untuk paket tertentu saja atau semua paket.
  - Opsional: batas jumlah pemakaian (`max_uses`) dan tanggal kedaluwarsa (`expires_at`).
  - Status aktif/nonaktif.
- Pengguna memasukkan kode diskon di halaman checkout/donasi → nominal tagihan otomatis dipotong sebelum membayar lewat QRIS/PayPal, dan kode yang dipakai tercatat pada riwayat pembayaran.

---

## 5. Mekanisme Penagihan, Pengingat, & Auto-Expire

Alur ini menyesuaikan infrastruktur Qata saat ini (`SQLite`, `mailer.py`, serta verifikasi QRIS/PayPal manual di `/dashboard/donasi`):

### Tambahan Skema Database (saat nanti dieksekusi)
- Pada tabel `users`:
  - `plan_tier TEXT NOT NULL DEFAULT 'free'` (`free` / `premium` / `platinum`)
  - `plan_billing TEXT NOT NULL DEFAULT 'none'` (`none` / `annual` / `lifetime`)
  - `plan_expires_at TEXT` (`NULL` untuk gratis/selamanya; terisi tanggal untuk paket tahunan)
  - Kolom `is_premium` tetap disinkronkan otomatis agar kompatibel dengan seluruh kode dan template yang sudah ada.
- Tabel baru `discount_codes`:
  - `id`, `code` (unik), `discount_type` (`percent` / `fixed_idr` / `fixed_usd`), `discount_value`, `applicable_plans` (opsional), `max_uses` (opsional), `used_count`, `expires_at` (opsional), `is_active`, `created_at`.
- Penambahan kolom pada tabel pembayaran (`payments` / `invoices`):
  - `plan_tier`, `plan_billing`, `discount_code_id`, `discount_amount`, `prorata_credit`, `amount_final`.

### Pengingat & Penurunan Status Otomatis (Cron Job Harian)
Skrip ringan `scripts/check_renewals.py` dijalankan sekali sehari lewat cron di VPS:
1. **Pengingat dimulai 1 bulan sebelum jatuh tempo:**
   - **H-30**, **H-7**, dan **H-1**: kirim email pengingat perpanjangan via `mailer.py` beserta tautan ke halaman checkout/perpanjangan.
   - Di dashboard pengguna, tampilkan banner pengingat selama memasuki rentang 30 hari sebelum jatuh tempo.
2. **Penurunan status otomatis (tanpa *grace period* setelah tenggat):**
   - Tepat saat tenggat **H-1** berakhir / melewati tanggal kedaluwarsa tanpa perpanjangan, akun otomatis turun ke **Gratis** (`plan_tier = 'free'`, `plan_billing = 'none'`, `is_premium = 0`).
   - Untuk pengguna Platinum, routing custom domain otomatis dinonaktifkan—**tulisan dan akun tidak dihapus** dan blog tetap dapat diakses lewat `qata.blog/<username>`.
3. **Pembersihan kuota Cloudflare (H+30):**
   - Custom hostname di Cloudflare API baru dihapus pada **H+30** setelah jatuh tempo agar bila pengguna memperpanjang tidak lama kemudian, sertifikat SSL tidak perlu diterbitkan ulang dari awal.

---

## 6. Checklist Eksekusi di Rumah

> **Belum dieksekusi.** Gunakan checklist ini saat sudah siap mulai menerapkan fitur Custom Domain, skema 4 paket, kode diskon, dan pengingat otomatis.

### Infrastruktur & Persiapan Non-Teknis
- [x] Aktifkan **Cloudflare for SaaS** di dashboard Cloudflare `qata.blog` & buat **Fallback Origin** (`fallback.qata.blog`).
- [x] Buat **Cloudflare API Token** dan tambahkan variabel env (`CF_ZONE_ID`, `CF_API_TOKEN`, `QATA_CUSTOM_DOMAIN_TARGET`, `QATA_CUSTOM_DOMAIN_ENABLED`).
- [x] Sesuaikan konfigurasi **Nginx** di VPS agar meneruskan host dinamis.
- [ ] Siapkan daftar **link *affiliate*** penyedia domain (DomaiNesia, Niagahoster, Rumahweb, Namecheap, Porkbun, dll.) untuk ditampilkan di checkout & panduan domain.

### Implementasi Kode
- [x] Tambahkan kolom & indeks `custom_domain*`, `plan_tier`, `plan_billing`, `plan_expires_at`, serta tabel `discount_codes` (dan kolom paket/diskon/pro-rata pada pembayaran) di `database.py`.
- [x] Buat migrasi data agar seluruh pengguna Premium lama (Rp 25.000) otomatis tercatat sebagai `plan_tier='premium'`, `plan_billing='lifetime'`, `plan_expires_at=NULL`.
- [x] Buat helper validasi, klien Cloudflare API, & pengecekan propagasi DNS via DoH (`custom_domains.py`).
- [x] Perbarui middleware routing & `blog_url()` di `app.py` serta `_check_subdomain_redirect()` di `public.py`.
- [x] Perbarui halaman checkout/donasi untuk 4 paket (Premium/Platinum Tahunan & Sekali Bayar), perhitungan kredit pro-rata upgrade Tahunan → Tahunan, input **kode diskon**, serta panduan setup DNS + link *affiliate*.
- [x] Tambahkan UI pengaturan custom domain & tombol **Cek Propagasi DNS & SSL** di `dashboard.py` + template + terjemahan `i18n.py`.
- [x] Tambahkan panel Admin untuk manajemen custom domain, konfirmasi paket/upgrade, dan CRUD **kode diskon**.
- [x] Buat skrip cron `scripts/check_renewals.py` untuk pengingat H-30/H-7/H-1 via `mailer.py`, auto-expire ke Gratis pas H-1, dan pembersihan custom hostname Cloudflare pada H+30.
- [x] Tulis unit test (`tests/test_custom_domain.py`, termasuk tes paket, upgrade pro-rata, kode diskon, dan auto-expire) dan pastikan semua test lulus.
- [x] Perbarui `doc/CHANGELOG.md` dan dokumentasi pengguna sebelum deploy.

Contoh jadwal **cron harian di VPS** (`crontab -e`), dijalankan setiap hari pukul 08:00 WIB (01:00 UTC):

```cron
0 1 * * * cd /var/www/qata && /var/www/qata/venv/bin/python scripts/check_renewals.py >> /var/log/qata-renewals.log 2>&1
```
