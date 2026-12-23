# IF3MD08 — Smart Training Analytics Platform (Django)

Implementasi wireframe + activity diagram **STA** (UC-01 s.d. UC-13) menggunakan Django 5.

## Menjalankan
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo          # akun + master proses + data manpower (opsional, aman diulang)
python manage.py seed_demo --reset  # hapus data lama (trainee, capaian, sertifikat, manpower, proses, shift, lini) lalu isi ulang
python manage.py seed_demo --tanpa-akun   # isi data saja, tanpa membuat akun demo (akun sendiri tidak ditimpa)
python manage.py seed_demo --tanpa-akun --loading <MP_Loading.xlsx>   # muat Manpower Loading dari file asli (lokal)
python manage.py seed_analitik      # data dummy semua fitur analitik AI + sertifikat + latih model, satu langkah (--reset untuk mengganti data lama)
python manage.py buat_capaian_sintetis   # hanya data training sintetis: trainee, proses, capaian harian (mengganti yang ada)
python manage.py runserver
```
Buka http://127.0.0.1:8000 .

| Peran | Username | Password |
|---|---|---|
| Super Admin | `superadmin` | `admin12345` |
| Trainer | `trainer_dedi` / `trainer_sari` | `trainer12345` |
| Trainer nonaktif (uji login ditolak) | `trainer_budi` | `trainer12345` |

> Data manpower bawaan (`training/seed_data/manpower.csv`) **sudah dianonimkan** (nama, Emp No., dan supervisor palsu) karena repo ini publik. Untuk data asli secara lokal: `python manage.py seed_demo --reset --tanpa-akun --manpower <MP_Loading.xlsx>` (sheet `MP`, hanya section Haemo). Supervisor tiap karyawan otomatis disamakan dengan supervisor shift-nya, dan nilai shift diseragamkan dengan kode master Shift (mis. `A (7to7) SHIFT` menjadi `A(7to7)`). Jangan commit file asli.

> Akun demo hanya untuk pengembangan. Ganti semua password dan `DJANGO_SECRET_KEY`, set `DJANGO_DEBUG=0` dan `DJANGO_ALLOWED_HOSTS` di produksi.

Tes otomatis: `python manage.py test` (46 tes).

## Pemetaan Use Case → URL → kode
| UC | Layar wireframe | URL | Kode utama |
|---|---|---|---|
| UC-01 | Login | `/masuk/` | `accounts/views.py::login_view` |
| UC-02 | Manajemen Pengguna | `/pengguna/` | `accounts/views.py::user_list`, `forms.TrainerForm` |
| UC-03 | Master Proses | `/master/proses/` | `master/views.py::proses_list` |
| UC-04 | Master Shift & Lini | `/master/shift-lini/` | `master/views.py::shift_lini` |
| UC-05 | Audit Log | `/audit-log/` | `accounts/views.py::audit_log`, `models.AuditLog` |
| UC-06 | Dashboard Super Admin | `/dashboard/admin/` | `dashboard/views.py::super_admin` |
| UC-07 | Parsing Manpower AI | `/trainer/manpower/` | `training/views.py::manpower`, `training/ai_parser.py` |
| UC-08 | Input Capaian Harian | `/trainer/capaian/` | `training/views.py::capaian` |
| UC-09 | Penelusuran Trainee | `/trainer/penelusuran/` | `training/views.py::penelusuran`, `trainee_profil` |
| UC-10 | Evaluasi & Cetak Sertifikat | `/trainer/trainee/<id>/evaluasi/` | `training/views.py::evaluasi`, `evaluasi.py`, `pdf.py` |
| UC-11 | Ekspor Laporan | `/laporan/` | `reports/views.py`, `reports/services.py` |
| UC-12/13 | Dashboard Trainer | `/dashboard/trainer/` | `dashboard/views.py::trainer` |
| Baru | Manpower Loading | `/manpower/loading/` | `ai_parser/views.py::loading`, `loading_parser.py` |

## Cabang alternatif activity diagram yang diimplementasikan
- **UC-01** kredensial salah / akun Trainer nonaktif → "Username atau Password Salah".
- **UC-02/03/04** kolom kosong, format email salah, kode/akun duplikat → pesan kesalahan; berhasil → konfirmasi + audit log.
- **UC-05** tidak ada aktivitas pada filter → "Data tidak ditemukan". Audit log tidak bisa diubah/dihapus.
- **UC-06** data kosong → dashboard kosong dengan keterangan.
- **UC-07** teks kosong → diminta menempel data; baris gagal parsing ditandai; Emp No. duplikat ditolak saat simpan.
- **UC-08** isian bukan angka / negatif → error; capaian sudah ada → konfirmasi timpa (riwayat lama disimpan, `aktif=False`).
- **UC-09** tidak ditemukan → pesan; lebih dari satu hasil → daftar untuk dipilih.
- **UC-10** tidak disetujui / belum qualified → tombol Cetak nonaktif (divalidasi juga di server); PDF gagal → pesan + bisa coba lagi (transaksi di-rollback).
- **UC-11** periode kosong / tanpa data → pesan, file tidak dibuat.
- **UC-12/13** tanpa operator mendekati batas / tanpa kontrak habis → tidak ada notifikasi.

## Modul AI (UC-07)
AI dibangun sendiri dengan **scikit-learn**, tanpa API AI pihak ketiga dan tanpa API key. Tidak ada data yang dikirim keluar.

- **Klasifikasi header kolom** dokumen recruitment (`ai_parser/ml/`): TF-IDF n-gram karakter (2-4) + Logistic Regression, dilatih dari dataset header sintetis (4.940 sampel: variasi Inggris/Indonesia, singkatan, salah ketik, dan kelas `abaikan`). Dipakai untuk header yang tidak ada di kamus alias, mis. `Badge No.`, `Employe Nmae`, `Dept/Sect`.
- Evaluasi memakai frasa yang tidak pernah dilihat saat latih. Akurasi model 79,6% (F1 makro 0,784), sedangkan baseline kamus alias 35,2%. Laporan lengkap: `ai_parser/ml/artefak/evaluasi_model_header.md`.
- Latih ulang dan buat laporan: `python manage.py latih_model_header`. Bila file model belum ada, model dilatih otomatis di memori saat pertama dipakai.
- Hasil selalu berupa rekomendasi: keputusan data tetap oleh aturan (`validate_record`) dan konfirmasi Trainer di preview.

### Fitur AI training (scikit-learn dan statistik, offline)
Semua model dilatih lewat `python manage.py train_ai_models` (artefak di `ml_models/`, tidak di-commit). Bila artefak belum ada
atau data historis belum cukup, fitur memakai aturan statistik (hybrid). Laporan evaluasi: `python manage.py train_ai_models --evaluasi`
menulis `docs/evaluasi/` (butuh dataset dari `buat_capaian_sintetis`).

| Fitur | Metode | Tempat di aplikasi | Hasil evaluasi (data sintetis) |
|---|---|---|---|
| Early warning risiko gagal/terlambat | Regresi logistik (fallback heuristik) | Dashboard Trainer, profil trainee | ROC-AUC 0,869 vs heuristik 0,864 pada 30% masa training |
| Deteksi anomali capaian | IsolationForest per proses + aturan pasti (hybrid) | Konfirmasi sebelum simpan di Input Capaian | F1 0,674 vs aturan histori tanpa model 0,187 |
| Rekomendasi penempatan | Empirical Bayes per proses-lini-shift + penalti beban | Profil trainee (Top 3) | Setara baseline per proses; data sintetis tidak memuat efek lini/shift |
| Ringkasan insight | Agregasi ORM + template kalimat | Dashboard Super Admin, ekspor PDF/Excel | Angka diuji sama dengan query ORM |

### OCR PDF hasil scan (opsional)
`pip install -r requirements-ocr.txt` (pypdfium2 + rapidocr-onnxruntime, tanpa instal Tesseract). PDF dengan teks digital kurang dari
80 karakter per halaman dibaca lewat OCR (maks. 15 halaman) dan preview menampilkan peringatan untuk memeriksa ejaan nama dan Emp No.
Bila urutan kolom PDF tidak standar, header dikenali model klasifikasi header yang sama.

## Data training sintetis
`python manage.py seed_analitik` menjalankan `buat_capaian_sintetis` lalu `train_ai_models` sekaligus, lalu menerbitkan sertifikat dummy untuk proses yang lulus sejak 3 bulan lalu
(`--sertifikat-sejak YYYY-MM-DD` mengubah batasnya, `--tanpa-sertifikat` melewatinya), menyebar contoh untuk peringatan masa
training, early warning risiko, dan finish kontrak (`--tanpa-peringatan` melewatinya), dan menampilkan hasil
periksa tiap fitur (deteksi dini risiko, anomali input, rekomendasi, insight, sertifikat, notifikasi kontrak). Data trainee/capaian yang sudah ada
tidak ditimpa kecuali memakai `--reset`.

`python manage.py buat_capaian_sintetis` membangkitkan trainee, riwayat proses, dan capaian harian dari Manpower Data,
Manpower Loading, dan master proses (`training/sintetis.py`). Polanya meniru training log asli: kurva belajar eksponensial,
reject menurun, hari kerja Senin-Jumat dengan ketidakhadiran, lulus menurut aturan form (rata-rata output di 2/5 hari
terakhir >= target), operator lama punya riwayat proses, sebagian karyawan baru gagal lalu dipindah, dan sekitar 0,8% capaian
disisipi salah input berlabel. Hasil sama untuk `--seed` dan tanggal yang sama. Dataset CSV (capaian, ringkasan training,
label anomali, profil laten operator) ditulis ke `training/artefak/` (tidak di-commit) untuk pelatihan model dan lampiran laporan.

## Pengaturan yang dapat diubah (env)
`QUALIFY_THRESHOLD` (default 0.9 — rata-rata output ≥ 90% target = Qualified), `TRAINING_WARNING_RATIO` (0.9), `CONTRACT_WARNING_DAYS` (30).

## Catatan
- Basis data default SQLite; ganti `DATABASES` di `config/settings.py` untuk PostgreSQL/MySQL.
- Chart.js dimuat dari CDN pada dashboard Super Admin.
- Rekomendasi kualifikasi (UC-10) saat ini berbasis aturan (`training/evaluasi.py`); dapat diganti pemanggilan model AI tanpa mengubah view.
