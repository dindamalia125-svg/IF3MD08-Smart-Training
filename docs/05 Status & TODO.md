# Status & TODO

## Sedang dikerjakan
- (kosong)

## Selesai
- Seed: master Shift (6 kode dari Manpower Loading) dan Lini (Line 1-3, WIP) mengikuti manpower loading; supervisor manpower disamakan dengan supervisor shift-nya (`sesuaikan_supervisor`); opsi `--tanpa-akun`
- Seed demo diganti: data trainee/capaian/sertifikat contoh dihapus; `seed_demo` kini mengisi 29 master proses (`training/seed_data/master_proses.csv`) dan 583 manpower Haemo anonim (`manpower.csv`), opsi `--reset` dan `--manpower` (tes `SeedDemoTests`)
- Input Manpower (AI): area drag & drop file Word/PDF (`partials/dropzone.html`, `static/js/dropzone.js`); dokumen diparsing, dipisah per Sect/Dept, dan hanya 2700 / Haemo yang diimpor setelah konfirmasi preview
- AI Parser upload Word (`/manpower/upload/`): AI hanya membantu mengenali header, validasi tetap aturan deterministik, simpan hanya setelah konfirmasi preview (tes `ai_parser`)
- Pembacaan otomatis dokumen Word (tabel bersarang, baris judul, teks tab, fallback AI baca dokumen) — tes `AutoReadDocxTests`
- UC-01 s.d. UC-13 sudah diimplementasikan (51 tes)
- UC-02: form Tambah/Ubah Akun Trainer memakai Emp No. (menggantikan Email)

## TODO
- [ ] Master proses hanya menyimpan kode, nama, target harian, dan durasi maks.; kolom lain di `master_proses.csv` (area, kategori, jendela kualifikasi, batas reject, sampling, report writing) belum punya field
- [ ] Nilai target/durasi proses selain Coiling dan Capping B masih data dummy; konfirmasi ke klien (juga kepanjangan OMO)
- [ ] Uji panggilan Claude sungguhan untuk pemetaan header dengan `ANTHROPIC_API_KEY` (tes saat ini memakai AI tiruan)
- [ ] PDF hasil scan (butuh OCR, mis. PaddleOCR) belum didukung; PDF digital sudah (pypdf)
- [ ] `training/file_reader.py` belum dipanggil dari mana pun (jalur teks `/trainer/manpower/`)
- [ ] Jalur teks `/trainer/manpower/` (Trainee) dan jalur upload Word (Manpower) masih terpisah
- [ ] Perbaiki `login.html`: pesan "Username atau Password Salah" tidak tampil
- [ ] Aktifkan link "Lupa kata sandi?"
- [ ] Batasi akses `sertifikat_pdf`
- [ ] Hapus duplikat `show_form =show_form =`