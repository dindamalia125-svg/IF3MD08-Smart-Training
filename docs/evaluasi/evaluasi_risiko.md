# Evaluasi Model Risiko Gagal / Terlambat Qualified

Prediksi dibuat dari 30% awal masa training (minimal 3 hari). Sampel: 976 periode, 67 di antaranya berisiko. Validasi StratifiedGroupKFold 5-fold per trainee (seed 42), sehingga setiap periode diprediksi saat menjadi data uji.

Label berisiko: belum lulus, atau lulus setelah durasi maksimal proses.

| Metode | Precision | Recall | F1 | ROC-AUC |
|---|---|---|---|---|
| Aturan dashboard (lama >= 90% durasi) | 0.000 | 0.000 | 0.000 | - |
| Statistik (heuristik) | 1.000 | 0.015 | 0.029 | 0.864 |
| Regresi logistik (scikit-learn) | 0.219 | 0.806 | 0.344 | 0.869 |

Aturan dashboard saat ini hanya aktif ketika trainee sudah menjalani 90% durasi maksimal, sehingga pada 30% awal ia tidak pernah memberi peringatan. Kolom ROC-AUC tidak tersedia untuk aturan ini karena keluarannya biner.

Jumlah positif kecil, sehingga F1 dan precision sangat sensitif terhadap satu-dua kasus. Baca bersama ROC-AUC. Angka ini berasal dari data sintetis. Batas probabilitas 0,5 dipakai untuk semua metode agar perbandingannya adil.
