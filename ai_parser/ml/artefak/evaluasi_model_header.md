# Evaluasi Model Klasifikasi Header

Metode: TF-IDF n-gram karakter (2-4) + Logistic Regression (scikit-learn).
Data: 4940 sampel sintetis; latih 3692, uji 1248 (dibagi per frasa dasar: frasa uji tidak pernah dilihat saat latih).

| | Akurasi | F1 makro |
|---|---|---|
| Model ML | 0.796 | 0.784 |
| Baseline kamus alias (aturan) | 0.352 | 0.289 |

## Laporan per kelas (model)
```
                 precision    recall  f1-score   support

employee_number       0.99      0.78      0.87       260
  employee_name       0.87      0.99      0.93       156
         gender       1.00      0.67      0.80        78
     department       0.84      0.73      0.78       182
          shift       1.00      1.00      1.00        52
       position       0.81      0.50      0.62        52
         status       1.00      1.00      1.00       130
        remarks       0.44      0.46      0.45        52
            doc       0.65      0.96      0.78        52
        abaikan       0.55      0.72      0.62       234

       accuracy                           0.80      1248
      macro avg       0.81      0.78      0.78      1248
   weighted avg       0.83      0.80      0.80      1248

```

## Confusion matrix (baris = label asli, kolom = prediksi)

| | employee_number | employee_name | gender | department | shift | position | status | remarks | doc | abaikan |
|---|---|---|---|---|---|---|---|---|---|---|
| employee_number | 203 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 57 |
| employee_name | 0 | 155 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 |
| gender | 0 | 0 | 52 | 0 | 0 | 0 | 0 | 0 | 0 | 26 |
| department | 1 | 24 | 0 | 132 | 0 | 0 | 0 | 25 | 0 | 0 |
| shift | 0 | 0 | 0 | 0 | 52 | 0 | 0 | 0 | 0 | 0 |
| position | 0 | 0 | 0 | 0 | 0 | 26 | 0 | 0 | 0 | 26 |
| status | 0 | 0 | 0 | 0 | 0 | 0 | 130 | 0 | 0 | 0 |
| remarks | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 0 | 28 |
| doc | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 50 | 2 |
| abaikan | 2 | 0 | 0 | 26 | 0 | 6 | 0 | 5 | 26 | 169 |
