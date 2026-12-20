# Evaluasi Rekomendasi Penempatan

Pemisahan per trainee: 414 trainee untuk melatih, 138 trainee untuk menguji, seed 42. Kombinasi (proses, lini, shift) dinilai bila memiliki minimal 3 baris capaian; jumlahnya 139 pada test set.

## Pemilihan K (validasi, bukan test)

| K | Spearman validasi | Kombinasi |
|---|---|---|
| 5 | 0.515 | 122 |
| 20 | 0.555 | 122 |
| 50 | 0.576 | 122 |
| 200 | 0.570 | 122 |
| baseline proses | 0.574 | 122 |

K terpilih: **50** (Spearman validasi tertinggi di antara K).

## Hasil pada test set

| Ukuran | Empirical Bayes (K terpilih) | Baseline per proses |
|---|---|---|
| Korelasi Spearman peringkat vs capaian nyata | 0.424 | 0.466 |
| Uplift top-3 vs rata-rata semua kombinasi (poin persen) | 4.58 | 4.58 |

Uplift positif berarti tiga kombinasi teratas menurut peringkat menghasilkan capaian nyata yang lebih tinggi daripada rata-rata semua kombinasi.

## Catatan

- Ridge regression pada fitur one-hot (proses, lini, shift, kombinasi) juga diuji dengan alpha 1 sampai 10.000. Spearman validasinya 0,40 sampai 0,47, di bawah baseline, sehingga tidak dipakai.
- Data sintetis tidak memuat efek lini atau shift. Karena itu hasil ini menunjukkan bahwa rekomendasi mengikuti perbedaan antar proses, dan belum membuktikan keunggulan lini atau shift. Pengujian itu membutuhkan data capaian asli.
- Penalti beban kapasitas tidak diuji, karena histori beban tidak tersimpan.
