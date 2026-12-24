# Changelog

## 2026-10-25
- Membuat vault Obsidian sebagai konteks untuk AI agent.
- UC-02: field Email pada form Tambah/Ubah Akun Trainer diganti Employee No (unik). Kolom `employee_no` ditambahkan ke `User` (migrasi `0002_employee_no`); `email` kini opsional. Login menerima username, email, atau Employee No; pencarian pengguna memakai Employee No.
- Seluruh teks "Nomor Badge" / "No. Badge" / "Badge" pada antarmuka, PDF sertifikat, laporan, pesan, dan dokumen diganti menjadi "Employee No" (migrasi `training.0002_employee_no_label`). Nama field `Trainee.badge` di kode tidak diubah.
- Istilah "Employee No" diganti menjadi "Emp No." di seluruh antarmuka dan dokumen. Di database: kolom `accounts_user.employee_no` dan `training_trainee.badge` diganti namanya menjadi `emp_no` (migrasi `accounts.0003_rename_employee_no_emp_no` dan `training.0003_rename_badge_emp_no`, data tetap terjaga). Jalankan `python manage.py migrate`.

## 2026-10-29
- AI Parser upload Word: `split_department` menerima variasi penulisan Sect/Dept (`2700 - Haemo`, `2700/Haemo`, `Haemo / 2700`); validasi `2700 / Haemo` tetap ketat.
- Pesan file kosong pada form upload kini "File kosong." (sebelumnya tertimpa pesan bawaan Django).
- Menambah `LOGGING` (logger `ai_parser` ke konsol dan `logs/sta.log`); folder `logs/` masuk `.gitignore`.
- Memperbaiki tes `test_ai_cannot_override_rules_or_reuse_fields` (data AI tiruan tidak konsisten dengan hasil yang diharapkan). Tidak ada migrasi baru.
- Halaman Input Manpower (AI) dan Import Manpower: area drag & drop file Word (.docx) atau PDF digital (maks. 10 MB). File langsung diparsing, lalu preview menampilkan karyawan per section (2700 / Haemo diproses, section lain hanya ditampilkan dan tidak diimpor).
- `ai_parser/pdf_parser.py` (pypdf) baru; `word_parser.build_result` dipakai bersama oleh jalur Word dan PDF (validasi, filter section, duplikasi sama). PDF scan, terenkripsi, atau rusak ditolak dengan pesan jelas. Tidak ada migrasi baru.



## 2026-11-09
- Input Manpower (AI): dokumen Word kini dibaca otomatis lebih andal. `parse_docx` membaca tabel bersarang, header hingga 8 baris pertama (baris judul/logo), dan tabel teks berpemisah tab/`|`. Bila tetap tidak ada tabel, AI (Claude) membaca seluruh isi dokumen (`header_ai.extract_rows_with_ai`) dan hasilnya tetap divalidasi aturan + dikonfirmasi di preview. Tanpa `ANTHROPIC_API_KEY`, pembacaan AI dilewati dan pesan error memberi petunjuk.
- Status dropzone kini "AI membaca ... secara otomatis". Tes baru `AutoReadDocxTests`.

## 2026-11-10
- Perbaikan pembacaan DOC (tanggal masuk karyawan baru): sebelumnya hanya kalimat persis "shall join <Bulan> <tgl> <tahun>" yang dikenali, sehingga "shall join **on** ...", "Date of commencement: 06/08/2026", "Tanggal masuk: 6 Agustus 2026", dll. menghasilkan DOC kosong. Kini `extract_join_date_from_text` membaca banyak frasa dan format (Inggris/Indonesia, angka, ISO), mencari di paragraf dan tabel, mendukung kolom DOC per baris, dan memakai AI (`find_join_date_with_ai`) bila aturan gagal dan `ANTHROPIC_API_KEY` ada.
- DOC otomatis dari keterangan "New Recruitment": jika kalimat join/DOC tidak ada, tanggal diambil dari Subject (mis. "New Recruitment on September 03rd 2026"). Diuji dengan Format_to_Section_03_September_2026.docx.

## 2026-11-18
- `seed_demo` ditulis ulang: data demo lama (8 trainee, capaian, sertifikat, 5 proses `PRC-001..005`, dan Audit Log contoh) dihapus. Kini mengisi akun, master Shift/Lini, **29 master proses** dari `training/seed_data/master_proses.csv` (durasi dalam hari kalender: 2 minggu=14, 1 bulan=30, 2 bulan=60, 3 bulan=90), dan **583 manpower Haemo (2700)** dari `training/seed_data/manpower.csv`.
- Data manpower bawaan dianonimkan (nama, Emp No., supervisor palsu; struktur, shift, status, DOC, remarks tetap) karena repo publik. Opsi baru: `--reset` (hapus data demo lama, Audit Log tidak ikut dihapus) dan `--manpower FILE` (.csv atau .xlsx Manpower Loading, untuk data asli secara lokal), `--proses FILE`.
- `training/factories.py`: `make_shift_lini()` dipisah dari `make_master()` (perilaku `make_master` tidak berubah, dipakai tes). Tes baru `SeedDemoTests`. Tidak ada migrasi baru.
- `seed_demo`: master Shift kini 6 kode sesuai Manpower Loading (`A(3X2)`, `B(3X2)`, `C(3X2)`, `A(7to7)`, `B(7to7)`, `N`) dan master Lini `Line 1-3` + `WIP` (`training/seed_data/master_shift.csv`, `master_lini.csv`). Nilai shift manpower diseragamkan dengan kode itu (halaman Manpower hanya menerima kode master Shift).
- Supervisor manpower disesuaikan dengan supervisor dominan tiap shift (A/B/C/N); baris atasan (Supervisor s.d. Division Head) tidak diubah. Berlaku untuk CSV bawaan maupun file `--manpower` (16 baris diubah pada data contoh).
- Opsi baru `--tanpa-akun`. Akun demo yang sudah ada tidak lagi ditimpa passwordnya saat seed diulang. `--reset` kini juga menghapus Shift dan Lini.

## 2026-11-20
- **AI tanpa API pihak ketiga.** `ai_parser/header_ai.py` (Anthropic API) dihapus. Pemetaan header kolom dokumen recruitment kini memakai model scikit-learn sendiri: `ai_parser/ml/header_dataset.py` (dataset sintetis 4.940 sampel, 10 kelas termasuk `abaikan`) dan `ai_parser/ml/header_model.py` (TF-IDF n-gram karakter 2-4 + Logistic Regression, ambang probabilitas 0,45).
- Perintah baru `python manage.py latih_model_header`: evaluasi per frasa dasar (frasa uji tidak dilihat saat latih), lalu simpan model (`artefak/model_header.joblib`, tidak di-commit), dataset (`dataset_header.csv`), dan laporan (`evaluasi_model_header.md/.json`). Hasil: akurasi 79,6% / F1 makro 0,784 vs baseline kamus alias 35,2% / 0,289.
- Dihapus: pembacaan dokumen tanpa tabel oleh AI, pencarian tanggal DOC oleh AI, dan parsing teks tempel oleh Claude (`training/ai_parser.py` kini aturan saja). `parse_docx` tidak lagi menerima `ai_extractor`/`ai_date`. `ANTHROPIC_API_KEY`/`ANTHROPIC_MODEL` dihapus dari settings.
- `requirements.txt`: tambah `scikit-learn>=1.3`. Tes AI tiruan diganti `HeaderModelTests` (model sungguhan, dipastikan tanpa panggilan jaringan). Tidak ada migrasi baru.

## 2026-11-22
- **Halaman Manpower Loading** (`/manpower/loading/`, menu baru untuk Super Admin & Trainer): tab per lini dan shift, tabel proses/jabatan × slot (Line A/B), ringkasan slot terisi/kosong/perlu dicek, penanda (Emp No tidak dikenal, penempatan ganda, remarks seperti Abscond, shift di Manpower Data berbeda), serta ubah/kosongkan slot dengan audit log.
- Model baru `ai_parser.Penempatan` (tabel `manpower_loading`, migrasi `ai_parser.0002_penempatan_loading`). Parser `ai_parser/loading_parser.py` membaca sheet `LN#n(X3X2)` (Line A/B, sel proses yang di-merge) dan sheet WIP dengan beberapa blok shift bertumpuk; label proses dicocokkan ke master proses, baris jabatan disimpan tanpa proses.
- `seed_demo` memuat `training/seed_data/loading.csv` (760 slot, dianonimkan dengan pemetaan Emp No yang sama seperti `manpower.csv`) atau `--loading <file.xlsx|csv>`; `--reset` ikut menghapus loading. Master shift bertambah `A(5X2)` dan `B(5X2)` (blok WIP 5x2 di file loading).
- Jalankan `python manage.py migrate` lalu `python manage.py seed_demo --tanpa-akun`.
- **Data training sintetis.** Perintah baru `python manage.py buat_capaian_sintetis [--seed 2026] [--anomali 0.008]` (`training/sintetis.py`): mengganti Trainee/ProsesTrainee/Capaian/Sertifikat dengan data sintetis dari Manpower Data (Operator), Manpower Loading (proses saat ini), dan master proses (estimasi hari capai target, jendela kualifikasi, batas reject dari `master_proses.csv`). Hasil contoh: 552 trainee, 957 periode training (853 lulus), sekitar 20.600 capaian harian, 161 salah input berlabel. Median hari sampai lulus sesuai estimasi master (Coiling 44 vs 45 hari).
- Ekspor dataset ke `training/artefak/` (diabaikan git): `capaian_sintetis.csv`, `ringkasan_training.csv`, `label_anomali.csv`, `profil_operator.csv` (kemampuan laten, hanya untuk evaluasi model). Tidak ada migrasi baru.

## 2026-12-20
- Fase 1: deteksi anomali capaian hybrid (fitur histori 5 hari, IsolationForest per proses, aturan pasti), evaluasi offline anomali dan risiko (`train_ai_models --evaluasi`).
- Fase 2: OCR untuk PDF hasil scan (opsional, `requirements-ocr.txt`); kolom No di PDF kini opsional; fallback pemetaan header ML bila urutan kolom tidak standar.
- Fase 3: rekomendasi penempatan Top 3 di profil trainee (Empirical Bayes + penalti beban lini/shift).
- Fase 4: ringkasan insight otomatis di dashboard Super Admin, PDF, dan sheet Ringkasan pada Excel.
- Tidak ada migrasi baru. Dependensi baru: scikit-learn, numpy, joblib.

## 2026-12-22
- Perintah `seed_analitik`: mengisi data dummy untuk semua fitur analitik AI dari Manpower Data (menjalankan `buat_capaian_sintetis` lalu `train_ai_models`) dan menampilkan hasil periksa tiap fitur. Menolak menimpa data yang sudah ada kecuali dengan `--reset`. Tidak ada migrasi baru.
- `seed_analitik` juga menerbitkan sertifikat dummy untuk proses yang lulus sejak tiga bulan lalu (opsi `--sertifikat-sejak`, `--tanpa-sertifikat`).
- `seed_analitik` menyebar data contoh untuk peringatan masa training, early warning risiko (tinggi dan perlu pantauan), dan notifikasi finish kontrak (opsi `--tanpa-peringatan`). Hanya trainee aktif dengan proses terkini yang disesuaikan.

## 2026-12-24
- Master Proses: kolom Cycle Time (detik/unit) di tabel dan form (migrasi `master.0002_proses_cycle_time`). Kosong = dihitung otomatis 8 jam x 3.600 / target harian, mengikuti training log (TARGET TIME/HOUR 8, TARGET OUTPUT). Proses lama terisi otomatis saat `migrate`. Bila target harian diubah, cycle time otomatis ikut dihitung ulang; nilai yang diisi manual tidak ditimpa.
- `master_proses.csv` mendapat kolom `cycle_time_detik`; `seed_demo --proses` menerima file tanpa kolom ini.

