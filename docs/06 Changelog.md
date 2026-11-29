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

## 2026-11-29
- Perapian struktur proyek, tanpa perubahan perilaku (112 tes tetap lulus, tanpa migrasi baru).
- `AGENTS.md` dan `CLAUDE.md` di root sebelumnya berupa *folder* berisi `AGENTS.md`; kini file biasa (`CLAUDE.md` mengimpor `AGENTS.md`).
- Template app `ai_parser` dipindah dari `ai_parser/templates/ai_parser/` ke `templates/ai_parser/` agar seragam dengan app lain; nama template tidak berubah.
- Dihapus: `training/file_reader.py` (modul mati, tidak diimpor dari mana pun) dan `requirements-parser.txt` (duplikat sebagian `requirements.txt`, tidak dirujuk).
- Dibersihkan: import tak terpakai (`timedelta` di `training/views.py`, `Count` di `dashboard/views.py`) dan duplikat `show_form = show_form =` di `master/views.py`.
- Ditambah `.vscode/settings.json` (menyembunyikan `__pycache__`/`*.pyc` di Explorer).

