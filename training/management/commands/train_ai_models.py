"""Latih model scikit-learn offline (risiko keterlambatan training & deteksi anomali capaian)."""
from django.core.management.base import BaseCommand

from training.ml import train_anomaly_models, train_risk_model


class Command(BaseCommand):
    help = "Melatih ulang model scikit-learn (Early Warning Risiko & Deteksi Anomali Capaian)."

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
