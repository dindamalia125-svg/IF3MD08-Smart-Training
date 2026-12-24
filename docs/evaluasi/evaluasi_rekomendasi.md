# Evaluasi Rekomendasi Penempatan

Pemisahan per trainee: 414 trainee untuk melatih, 138 trainee untuk menguji, seed 42. Kombinasi (proses, lini, shift) dinilai bila memiliki minimal 3 baris capaian; jumlahnya 139 pada test set.

## Pemilihan K (validasi, bukan test)

| K | Spearman validasi | Kombinasi |
|---|---|---|
| 5 | 0.464 | 122 |
| 20 | 0.494 | 122 |
| 50 | 0.528 | 122 |
| 200 | 0.544 | 122 |
| baseline proses | 0.542 | 122 |

K terpilih: **200** (Spearman validasi tertinggi di antara K).

## Hasil pada test set

| Ukuran | Empirical Bayes (K terpilih) | Baseline per proses |
|---|---|---|
| Korelasi Spearman peringkat vs capaian nyata | 0.421 | 0.441 |
| Uplift top-3 vs rata-rata semua kombinasi (poin persen) | 3.62 | 3.62 |

Uplift positif berarti tiga kombinasi teratas menurut peringkat menghasilkan capaian nyata yang lebih tinggi daripada rata-rata semua kombinasi.

## Catatan

- Ridge regression pada fitur one-hot (proses, lini, shift, kombinasi) juga diuji dengan alpha 1 sampai 10.000. Spearman validasinya 0,40 sampai 0,47, di bawah baseline, sehingga tidak dipakai.
- Data sintetis tidak memuat efek lini atau shift. Karena itu hasil ini menunjukkan bahwa rekomendasi mengikuti perbedaan antar proses, dan belum membuktikan keunggulan lini atau shift. Pengujian itu membutuhkan data capaian asli.
- Rata-rata proses ditarik ke rata-rata global (K_PROSES = 200), dan Top 3 di profil berisi tiga proses berbeda. Sebelumnya proses dengan sedikit data (Packing Boy, 23 baris) memenuhi ketiga posisi teratas.
- Rekomendasi belum memakai riwayat pribadi trainee, sehingga trainee dengan proses qualified yang sama mendapat urutan yang sama.
- Penalti beban kapasitas tidak diuji, karena histori beban tidak tersimpan.
