import csv
import json

from django.core.management.base import BaseCommand

from ai_parser.ml import header_model
from ai_parser.ml.header_dataset import build_dataset


class Command(BaseCommand):
    help = ("Melatih model klasifikasi header (scikit-learn), mengevaluasi dengan frasa yang tidak dilihat "
            "saat latih, lalu menyimpan model, dataset, dan laporan evaluasi ke ai_parser/ml/artefak/.")

    def handle(self, *args, **opts):
        import joblib

        out = header_model.ARTEFAK_DIR
        out.mkdir(parents=True, exist_ok=True)
        rows = build_dataset()
        with open(out / "dataset_header.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["teks_header", "label", "frasa_dasar"])
            w.writerows(rows)

        hasil = header_model.evaluasi(rows)
        m, b = hasil["model"], hasil["baseline_aturan"]
        laporan = [
            "# Evaluasi Model Klasifikasi Header", "",
            "Metode: TF-IDF n-gram karakter (2-4) + Logistic Regression (scikit-learn).",
            f"Data: {hasil['jumlah_data']} sampel sintetis; latih {hasil['jumlah_latih']}, uji {hasil['jumlah_uji']} "
            "(dibagi per frasa dasar: frasa uji tidak pernah dilihat saat latih).", "",
            "| | Akurasi | F1 makro |", "|---|---|---|",
            f"| Model ML | {m['akurasi']:.3f} | {m['f1_makro']:.3f} |",
            f"| Baseline kamus alias (aturan) | {b['akurasi']:.3f} | {b['f1_makro']:.3f} |", "",
            "## Laporan per kelas (model)", "```", hasil["laporan_kelas"], "```", "",
            "## Confusion matrix (baris = label asli, kolom = prediksi)", "",
            "| | " + " | ".join(hasil["label"]) + " |", "|---" * (len(hasil["label"]) + 1) + "|",
            *[f"| {lab} | " + " | ".join(str(v) for v in row) + " |" for lab, row in zip(hasil["label"], hasil["confusion_matrix"])],
        ]
        (out / "evaluasi_model_header.md").write_text("\n".join(laporan) + "\n", encoding="utf-8")
        (out / "evaluasi_model_header.json").write_text(json.dumps(hasil, indent=2, ensure_ascii=False), encoding="utf-8")

        model = header_model.latih(rows)  # model final dilatih dengan seluruh data
        joblib.dump(model, header_model.MODEL_PATH)
        header_model.get_model.cache_clear()
        self.stdout.write(self.style.SUCCESS(
            f"Model disimpan ke {header_model.MODEL_PATH}. Akurasi uji {m['akurasi']:.1%} "
            f"(baseline aturan {b['akurasi']:.1%}). Laporan: {out / 'evaluasi_model_header.md'}"))
