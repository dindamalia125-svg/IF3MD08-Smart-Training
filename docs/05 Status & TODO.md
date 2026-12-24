# Status & TODO

## Sedang dikerjakan
- (kosong)

## Selesai
- Fase 1-4 AI (cabang `ai-fase-1-4`): risiko training dan anomali capaian (`training/ml/`), OCR PDF scan (`ai_parser/ocr.py`), fallback header ML di PDF, rekomendasi penempatan (`training/ml/recommender.py`), ringkasan insight (`reports/insights.py`); evaluasi di `docs/evaluasi/`
- Data training sintetis: perintah `buat_capaian_sintetis` (`training/sintetis.py`), dataset CSV di `training/artefak/` (tes `DataSintetisTests`, `SimulasiTests`)
- Halaman Manpower Loading (`/manpower/loading/`): model `Penempatan`, parser xlsx (`ai_parser/loading_parser.py`), 760 slot anonim di seed, penanda slot bermasalah, ubah/kosongkan slot + audit log (tes `LoadingParserTests`, `LoadingViewTests`)
- AI tanpa API pihak ketiga: pemetaan header dokumen recruitment memakai model scikit-learn sendiri (`ai_parser/ml/`, perintah `latih_model_header`, tes `HeaderModelTests`); semua panggilan Anthropic API dihapus
- Seed: master Shift (6 kode dari Manpower Loading) dan Lini (Line 1-3, WIP) mengikuti manpower loading; supervisor manpower disamakan dengan supervisor shift-nya (`sesuaikan_supervisor`); opsi `--tanpa-akun`
- Seed demo diganti: data trainee/capaian/sertifikat contoh dihapus; `seed_demo` kini mengisi 29 master proses (`training/seed_data/master_proses.csv`) dan 583 manpower Haemo anonim (`manpower.csv`), opsi `--reset` dan `--manpower` (tes `SeedDemoTests`)
- Input Manpower (AI): area drag & drop file Word/PDF (`partials/dropzone.html`, `static/js/dropzone.js`); dokumen diparsing, dipisah per Sect/Dept, dan hanya 2700 / Haemo yang diimpor setelah konfirmasi preview
- AI Parser upload Word (`/manpower/upload/`): AI hanya membantu mengenali header, validasi tetap aturan deterministik, simpan hanya setelah konfirmasi preview (tes `ai_parser`)
- Pembacaan otomatis dokumen Word (tabel bersarang, baris judul, teks tab, fallback AI baca dokumen) — tes `AutoReadDocxTests`
- UC-01 s.d. UC-13 sudah diimplementasikan (51 tes)
- UC-02: form Tambah/Ubah Akun Trainer memakai Emp No. (menggantikan Email)

## TODO
- [ ] Model rekomendasi kandidat slot kosong (scikit-learn) dari `ringkasan_training.csv`
- [ ] Rekomendasi kualifikasi UC-10 (rata-rata >= 90%) belum sama dengan aturan form (target di jendela terakhir)
- [ ] Upload file Manpower Loading dari halaman (saat ini lewat `seed_demo --loading`)
- [ ] Fitur AI di halaman loading: rekomendasi kandidat slot kosong, deteksi penempatan janggal, prediksi kesiapan line
- [ ] Master proses hanya menyimpan kode, nama, target harian, dan durasi maks.; kolom lain di `master_proses.csv` (area, kategori, jendela kualifikasi, batas reject, sampling, report writing) belum punya field
- [ ] Nilai target/durasi proses selain Coiling dan Capping B masih data dummy; konfirmasi ke klien (juga kepanjangan OMO)
- [ ] Tambah data latih header dari dokumen HR asli (saat ini sintetis) lalu latih ulang `latih_model_header`
- [ ] Dokumen Word tanpa tabel tidak lagi dibaca otomatis (sebelumnya lewat Claude); pertimbangkan model pelabelan baris/token
- [ ] `training/file_reader.py` belum dipanggil dari mana pun (jalur teks `/trainer/manpower/`)
- [ ] Jalur teks `/trainer/manpower/` (Trainee) dan jalur upload Word (Manpower) masih terpisah
- [ ] Perbaiki `login.html`: pesan "Username atau Password Salah" tidak tampil
- [ ] Aktifkan link "Lupa kata sandi?"
- [ ] Batasi akses `sertifikat_pdf`
- [ ] Hapus duplikat `show_form =show_form =`
- [ ] Uji rekomendasi penempatan dan penalti beban dengan data capaian asli (data sintetis tidak memuat efek lini/shift)
- [ ] Anomali tipe tukar digit (mis. 120 -> 102) belum terdeteksi; perlu fitur tambahan
- [ ] OCR kadang menggabungkan kata; baris seperti ini masuk perlu review di preview
- [ ] Cabang `main` masih memuat `header_ai.py` (Claude API) dan README terhapus; tentukan strategi merge
- [ ] Training log Packing LN 620 memakai CODE PROCESS 33 (20.000 pcs/8 jam, cycle time 1,44 detik), sedangkan P33 di `master_proses.csv` berisi Assembly Needle (dummy); konfirmasi skema kode proses
