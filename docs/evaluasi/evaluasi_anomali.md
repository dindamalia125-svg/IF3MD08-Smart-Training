# Evaluasi Model Deteksi Anomali Capaian

Dataset sintetis: 21849 baris capaian harian. Pemisahan train/test per trainee (test 25%, seed 42). Test berisi 45 baris salah input.

Fitur: `pct_target`, `reject_rate`, `dev_output_log`, `dev_reject_log`, `sama_kemarin`.

## Perbandingan metode

| Metode | Precision | Recall | F1 | TP | FP | FN |
|---|---|---|---|---|---|---|
| Aturan 150% target | 1.000 | 0.311 | 0.475 | 14 | 0 | 31 |
| Aturan histori (tanpa model) | 0.109 | 0.667 | 0.187 | 30 | 246 | 15 |
| IsolationForest saja | 0.486 | 0.378 | 0.425 | 17 | 18 | 28 |
| Hybrid (dipakai sistem) | 0.682 | 0.667 | 0.674 | 30 | 14 | 15 |
| Random Forest (berlabel, pembanding) | 1.000 | 0.711 | 0.831 | 32 | 0 | 13 |

## Tingkat deteksi per jenis salah input (recall)

| Metode | Output dikali 10 | Dua digit tertukar | Satu digit hilang | Salin data kemarin |
|---|---|---|---|---|
| Aturan 150% target | 1.00 | 0.00 | 0.00 | 0.00 |
| Aturan histori (tanpa model) | 1.00 | 0.00 | 0.78 | 1.00 |
| IsolationForest saja | 0.64 | 0.00 | 0.89 | 0.00 |
| Hybrid (dipakai sistem) | 1.00 | 0.00 | 0.78 | 1.00 |
| Random Forest (berlabel, pembanding) | 1.00 | 0.00 | 1.00 | 1.00 |

## Cara memilih parameter

Kontaminasi IsolationForest (0,005) dan kombinasi aturan hybrid dipilih dengan F1 pada data validasi, yaitu 25% dari bagian train dengan seed berbeda. Test set tidak dipakai untuk memilih. Sembilan varian keputusan diuji pada tiga nilai kontaminasi (0,005; 0,01; 0,02), dan varian terpilih memberi F1 tertinggi pada validasi.

Catatan: jenis `tukar_digit` menghasilkan angka yang hampir sama dengan nilai normal, sehingga sulit dideteksi dari histori saja. Untuk itu sistem menampilkan peringatan dan membiarkan Trainer mengonfirmasi.

Angka ini berasal dari data sintetis yang dibangkitkan dengan aturan yang sama dengan sistem. Hasil di data asli perlu diuji ulang setelah data capaian nyata terkumpul.
