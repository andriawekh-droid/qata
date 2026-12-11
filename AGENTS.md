# Aturan Repositori Qata untuk AI Agent

## Pembaruan Wajib `doc/CHANGELOG.md`
Setiap kali Anda melakukan perubahan pada kode, template, aset, konfigurasi, atau dokumentasi di repositori ini:

1. **Perbarui [`doc/CHANGELOG.md`](doc/CHANGELOG.md)** sebelum menyelesaikan tugas atau melakukan commit.
2. Tambahkan entri baru di **bagian paling atas** daftar kronologis di bawah tanggal saat ini (`YYYY-MM-DD`). Jika tanggal hari ini sudah ada, tambahkan ke bagian tanggal tersebut.
3. Kelompokkan perubahan menggunakan kategori yang sesuai (**Ditambahkan**, **Diubah**, **Diperbaiki**, **Dihapus**).
4. **Jangan hanya menyalin pesan commit mentah** — tuliskan ringkasan singkat yang jelas dalam Bahasa Indonesia mengenai fitur apa yang ditambahkan, diubah, diperbaiki, atau dihapus beserta dampaknya (sertakan hash commit singkat bila sudah diketahui atau setelah commit).
5. Catatan `.gitignore`: Folder `doc/` diabaikan secara default; hanya file yang masuk whitelist (termasuk `!doc/CHANGELOG.md`) yang ikut ter-track di Git. Pastikan `doc/CHANGELOG.md` selalu ikut di-stage saat commit.
