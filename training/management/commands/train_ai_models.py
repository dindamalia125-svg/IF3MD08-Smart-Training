"""Latih model scikit-learn offline dan (opsional) evaluasi offline pada data sintetis."""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from training.ml import latih_rekomendasi, train_anomaly_models, train_risk_model


class Command(BaseCommand):
    help = "Melatih ulang model scikit-learn (Early Warning Risiko & Deteksi Anomali Capaian)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--evaluasi", action="store_true",
            help="Evaluasi offline pada data sintetis; laporan .md/.json ditulis ke docs/evaluasi/.",
        )
        parser.add_argument("--folder", default=None, help="Folder data sintetis (default: training/artefak).")
        parser.add_argument("--keluaran", default=None, help="Folder laporan (default: docs/evaluasi).")

    def handle(self, *args, **options):
        risk_res = train_risk_model(save=True)
        if risk_res["trained"]:
            self.stdout.write(self.style.SUCCESS(
                f"[Risk Model] Terlatih ({risk_res['samples']} sampel, {risk_res['positives']} berisiko) -> {risk_res['path']}"
            ))
        else:
            self.stdout.write(self.style.WARNING(f"[Risk Model] {risk_res['reason']}"))

        anom_res = train_anomaly_models(save=True)
        if anom_res["trained"]:
            self.stdout.write(self.style.SUCCESS(
                f"[Anomaly Model] Terlatih ({anom_res['samples']} baris capaian, "
                f"{anom_res['per_proses']} model per proses) -> {anom_res['path']}"
            ))
        else:
            self.stdout.write(self.style.WARNING(f"[Anomaly Model] {anom_res['reason']}"))

        rek_res = latih_rekomendasi(save=True)
        if rek_res["trained"]:
            self.stdout.write(self.style.SUCCESS(
                f"[Rekomendasi] Terlatih ({rek_res['samples']} baris capaian) -> {rek_res['path']}"
            ))
        else:
            self.stdout.write(self.style.WARNING(f"[Rekomendasi] {rek_res['reason']}"))

        if options["evaluasi"]:
            self._evaluasi(options["folder"], options["keluaran"])

    def _evaluasi(self, folder, options_keluaran):
        from training.ml.evaluasi_ml import (
            baca_capaian_csv, baca_maks_proses, baca_periode_csv, baca_target_proses,
            evaluasi_anomali, evaluasi_risiko, tulis_evaluasi, tulis_evaluasi_risiko,
        )

        base = Path(folder) if folder else Path(settings.BASE_DIR) / "training" / "artefak"
        laporan = Path(options_keluaran) if options_keluaran else Path(settings.BASE_DIR) / "docs" / "evaluasi"
        master = Path(settings.BASE_DIR) / "training" / "seed_data" / "master_proses.csv"
        capaian_csv = base / "capaian_sintetis.csv"
        periode_csv = base / "ringkasan_training.csv"
        if not (capaian_csv.is_file() and periode_csv.is_file()):
            raise CommandError(
                f"Data sintetis belum ada di {base}. Jalankan: python manage.py buat_capaian_sintetis"
            )

        capaian = baca_capaian_csv(capaian_csv)
        targets = baca_target_proses(master)
        hasil_anom = evaluasi_anomali(capaian, targets)
        md, _ = tulis_evaluasi(hasil_anom, laporan)
        self.stdout.write(self.style.SUCCESS(f"[Evaluasi Anomali] Tertulis -> {md}"))

        hasil_risk = evaluasi_risiko(capaian, baca_periode_csv(periode_csv), baca_maks_proses(master), targets)
        md, _ = tulis_evaluasi_risiko(hasil_risk, laporan)
        self.stdout.write(self.style.SUCCESS(f"[Evaluasi Risiko] Tertulis -> {md}"))

        from training.ml.recommender import evaluasi_rekomendasi, render_rekomendasi_markdown

        hasil_rek = evaluasi_rekomendasi()
        if hasil_rek is None:
            self.stdout.write(self.style.WARNING("[Evaluasi Rekomendasi] Data database belum cukup; dilewati."))
        else:
            md = laporan / "evaluasi_rekomendasi.md"
            md.write_text(render_rekomendasi_markdown(hasil_rek), encoding="utf-8")
            self.stdout.write(self.style.SUCCESS(f"[Evaluasi Rekomendasi] Tertulis -> {md}"))
