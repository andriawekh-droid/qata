# Panduan Pengguna — Platform Qata

> qata.blog | Panduan ini ditujukan untuk pengguna platform Qata.

---

## Selamat Datang di Qata

Qata adalah platform blogging minimalis yang fokus pada tulisan. Tanpa iklan, tanpa pelacak, tanpa gangguan — hanya kamu dan kata-katamu.

---

## 1. Cara Bergabung

Mode pendaftaran Qata dapat diatur oleh pengelola menjadi **Terbuka** (*Open*), **Hanya Undangan** (*Invite Only*), atau **Ditutup** (*Closed*). Jika mode *Hanya Undangan* sedang aktif, kamu memerlukan **kode undangan** sekali pakai dari pengelola atau pengguna lain.

### Langkah Registrasi
1. Buka `qata.blog`
2. Klik **Daftar** / *Register*
3. Isi username, email, dan password (serta kode undangan bila diwajibkan)
4. Selesaikan verifikasi keamanan (**Cloudflare Turnstile**) dan centang persetujuan **Ketentuan Layanan & Kebijakan Privasi**
5. Akun kamu langsung aktif

> Kode undangan hanya bisa digunakan **satu kali**. Setelah dipakai, kode tidak bisa digunakan lagi.

---

## 2. Login, Logout, & Password

- Buka `qata.blog` dan klik **Masuk** (sesi login bertahan hingga **30 hari** selama aktif digunakan)
- **Lupa Password:** Jika lupa kata sandi, klik **Lupa password?** di halaman masuk untuk menerima tautan reset password via email (berlaku 60 menit dan hanya sekali pakai)
- **Ganti Password:** Pengguna yang sudah masuk dapat mengganti kata sandi kapan saja melalui menu dashboard
- Untuk keluar, klik tombol **Keluar / Logout** di dashboard

---

## 3. Menulis & Mengelola Postingan

Qata menggunakan **Markdown** untuk memformat tulisan. Berikut sintaks yang paling sering dipakai:

### Panduan Cepat Markdown

| Yang ingin ditulis | Sintaks Markdown |
|---|---|
| **Teks tebal** | `**teks tebal**` |
| *Teks miring* | `*teks miring*` |
| # Judul Besar | `# Judul` |
| ## Subjudul | `## Subjudul` |
| [Tautan](https://url.com) | `[teks](https://url.com)` |
| Kode inline | `` `kode` `` |
| > Kutipan | `> teks kutipan` |
| Garis pemisah | `---` |

Tabel Markdown juga didukung penuh dan otomatis menjadi responsif (dapat digulir horizontal) di layar kecil.

### Membuat Postingan Baru
1. Masuk ke **Dashboard**
2. Klik **Tulis Postingan Baru**
3. Isi **judul** dan **konten** dalam format Markdown
4. Gunakan tombol **Simpan Draf** untuk menyimpan tanpa menerbitkan, atau **Pratinjau** untuk melihat hasil sebelum tayang
5. Klik **Publikasikan** saat siap tayang (waktu terbit `published_at` dicatat saat pertama kali dipublikasikan)

Setelah diterbitkan, postinganmu bisa diakses di:
```
qata.blog/usernamemu/judul-postingan
```
(atau melalui subdomain `usernamemu.qata.blog/judul-postingan` / custom domain aktif).

### Unggah Gambar & Impor/Ekspor Markdown
- **Unggah Gambar WebP:** Akun **Premium**, **Platinum**, atau akun yang diberi izin admin dapat menyisipkan gambar langsung di editor. Gambar otomatis dikecilkan dan dikompresi ke format WebP.
- **Impor & Ekspor Markdown (`/dashboard/impor-ekspor`):** Unggah 1 file `.md`/`.markdown` atau arsip `.zip` (hingga 100 file) dengan frontmatter YAML, maupun ekspor seluruh tulisanmu ke dalam satu arsip `.zip`.

### Mengedit atau Menghapus Postingan
- Buka **Dashboard** (gunakan kotak pencarian bila tulisanmu sudah banyak)
- Klik **Edit** untuk mengubah atau **Hapus** untuk menghapus

---

## 4. Dashboard

Dashboard adalah pusat kendali akunmu. Di sini kamu bisa:

- Mengelola, mencari, mempratinjau, dan menghapus postingan (draf maupun terbit)
- Mengatur **Halaman Statis** (*Landing*, *About*, dan *Custom*)
- Mengganti **Tema & CSS Kustom** (`/dashboard/tema`): pilih dari **11 tema** (4 tema standar + 7 tema editorial pure CSS) dengan pratinjau langsung, atur **CSS Kustom** (maks. 25 KB), atau klik **Reset ke Tema Bawaan**
- Memantau **Statistik** blog (`/dashboard/statistik`)
- Melakukan **Impor & Ekspor** tulisan Markdown (`/dashboard/impor-ekspor`)
- Mengatur **Profil** (nama tampilan, bio, tautan situs, Twitter/X, Instagram, **Threads**, **Letterbird**) dan pengalih bahasa **ID / EN**
- Menghubungkan **Custom Domain** (`/dashboard/domain`, khusus paket Platinum)
- Mengelola langganan & donasi di **Premium & Donasi** (`/dashboard/donasi`)

---

## 5. Halaman Statis (Pages)

Setiap pengguna memiliki hingga **3 halaman statis** yang bisa dikustomisasi:

| Halaman | Fungsi |
|---|---|
| **Landing** | Pengantar utama yang tampil di bawah navigasi beranda blogmu |
| **About** | Halaman perkenalan/tentang dirimu |
| **Custom** | Halaman bebas tambahan (portofolio, kontak, dll.) |

Semua halaman menggunakan format **Markdown**, sama seperti postingan biasa.

---

## 6. Statistik Blog

Buka **Dashboard → Statistik** (`/dashboard/statistik`) untuk memantau performa blog tanpa pelacak pihak ketiga:
- **Semua pengguna:** ringkasan kunjungan (dengan indikator perbandingan periode), jumlah suka per periode & total, ringkasan menulis (terbit, draf, total kata, rata-rata waktu baca), grafik tren harian, serta daftar halaman/tulisan terpopuler.
- **Paket Premium / Platinum & Admin:** tambahan rincian **sumber klik**, **negara pengunjung**, **perangkat**, serta fitur **Ekspor CSV**.

> Kunjungan dari pengguna yang sedang login dan bot otomatis diabaikan agar statistik tetap akurat.

---

## 7. RSS Feed, Like, & Berbagi

- **RSS Feed:** Tersedia otomatis untuk setiap penulis di `qata.blog/usernamemu/rss` agar pembaca bisa berlangganan lewat RSS reader.
- **Like Tanpa Akun:** Pembaca dapat menyukai tulisanmu tanpa harus login (duplikasi dicegah secara privat dengan hash IP lokal).
- **Tombol Bagikan:** Setiap artikel menyediakan tombol bagikan ke X, Facebook, WhatsApp, Salin Tautan, dan *Web Share API*.

---

## 8. Halaman Tulisan (Arsip & Pencarian)

Seluruh riwayat postinganmu dapat dilihat dan dicari di halaman **Tulisan** (`qata.blog/usernamemu/tulisan`), dilengkapi paginasi **20 tulisan per halaman**.

---

## 9. Homepage Platform & Halaman Jelajahi

- **Halaman utama (`qata.blog`):** menampilkan daftar tulisan **Terbaru** dari komunitas.
- **Halaman Jelajahi (`/jelajahi`):** tempat menemukan tulisan publik dengan filter **Acak**, **Terbaru**, **Populer**, serta **pencarian teks penuh**.

---

## 10. Tips Menulis di Qata

- Gunakan **judul yang jelas** — judul akan menjadi bagian dari URL postinganmu
- Manfaatkan **Markdown** (termasuk subjudul dan tabel) agar tulisan nyaman dibaca
- Lengkapi halaman **About** dan tautan **Threads / Letterbird** agar pembaca mengenalmu
- Bagikan tautan tulisan atau RSS feed-mu; tulisan terbit yang konsisten juga mudah ditemukan melalui halaman **Jelajahi**

---

## 11. Pertanyaan Umum (FAQ)

**Apakah postinganku bisa dilihat orang lain?**
Ya. Semua postingan berstatus **terbit** bersifat publik dan bisa diakses siapa saja melalui URL-nya. Postingan berstatus **draf** hanya bisa dilihat olehmu.

**Bisakah saya mengubah username?**
Fitur ini belum tersedia. Hubungi pengelola platform jika ada kebutuhan mendesak.

**Apakah saya harus punya kode undangan untuk mendaftar?**
Tergantung mode pendaftaran yang sedang aktif (*Terbuka* atau *Hanya Undangan*). Jika mode undangan aktif, kode diberikan oleh pengelola atau pengguna terdaftar.

**Bagaimana jika saya lupa password?**
Klik **Lupa password?** di halaman `/masuk` dan masukkan email akunmu. Tautan reset sekali pakai akan dikirim ke email tersebut.

**Apakah antarmuka tersedia dalam bahasa Inggris?**
Ya. Kamu bisa berpindah antara **Bahasa Indonesia (ID)** dan **English (EN)** melalui pengalih bahasa di halaman publik maupun dashboard.

**Apakah ada batasan jumlah postingan?**
Tidak ada batasan jumlah postingan per pengguna.

**Apakah data saya aman?**
Qata tidak menggunakan pelacak eksternal. Password disimpan dalam bentuk hash `bcrypt`, dan koneksi selalu melalui HTTPS.

---

## 12. Paket Premium & Platinum, Kode Diskon, & Custom Domain

Mulai Januari 2027, Qata menyediakan 4 pilihan paket (metode pembayaran QRIS atau PayPal dengan verifikasi admin di menu **Dashboard → Premium & Donasi**):

| Paket | Harga | Keterangan |
|---|---|---|
| **Premium Tahunan** | Rp 50.000 / \$5 per tahun | Upload gambar, subdomain `<username>.qata.blog`, analitik detail, dan fitur Premium mendatang. |
| **Premium Sekali Bayar** | Rp 250.000 / \$25 | Seluruh fitur Premium aktif selamanya. |
| **Platinum Tahunan** | Rp 100.000 / \$10 per tahun | Seluruh fitur Premium + **Custom Domain** pribadi (beli domain sendiri / BYOD). |
| **Platinum Sekali Bayar** | Rp 500.000 / \$50 | Seluruh fitur Premium + **Custom Domain** aktif selamanya. |

- **Kode Diskon:** Bila memiliki kode promo, masukkan pada kolom **Kode Diskon** di halaman checkout lalu klik **Terapkan** sebelum membayar.
- **Upgrade Paket:** Upgrade **Tahunan → Tahunan** otomatis dikurangi kredit pro-rata sisa hari langganan sebelumnya dan masa aktif menjadi +1 tahun penuh. Upgrade menuju **Sekali Bayar** tidak dikurangi pro-rata.
- **Pengingat & Perpanjangan:** Pengguna paket tahunan mendapat banner di dashboard serta email pengingat **H-30, H-7, dan H-1**. Jika tidak diperpanjang hingga tenggat waktu, akun otomatis kembali ke Gratis tanpa menghapus tulisan.
- **Pengguna Premium lama (Rp 25.000):** Tetap aktif selamanya sebagai **Premium Sekali Bayar**.

### Cara Menghubungkan Custom Domain (Platinum)
1. Buka **Dashboard → Custom Domain**.
2. Masukkan nama domain pribadi Anda (mis. `blog.namaku.com` atau `namaku.com`), lalu klik **Hubungkan Domain**.
3. Di panel DNS registrar Anda (Cloudflare, DomaiNesia, Niagahoster, Rumahweb, Namecheap, Porkbun, dll.), tambahkan record `CNAME` mengarah ke `fallback.qata.blog` (serta record `TXT` bila ditampilkan).
   - Untuk *apex domain* (`namaku.com`), gunakan registrar yang mendukung *CNAME flattening* / `ALIAS` / `ANAME` (seperti Cloudflare DNS).
4. Kembali ke **Dashboard → Custom Domain** dan klik **Cek Propagasi DNS & SSL** hingga status berubah menjadi **Aktif**.

---

## 13. Kontak & Bantuan

Jika mengalami masalah atau butuh bantuan, hubungi pengelola platform secara langsung.

---

*Panduan ini berlaku untuk versi platform per Januari 2027.*
