"""Satu perintah untuk mengisi data dummy semua fitur analitik AI dari Manpower Data."""
from datetime import timedelta

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from ai_parser.models import Manpower
from master.models import Proses
from reports.insights import hitung_insight
from training.ml import check_capaian_anomaly, collect_active_risks, rekomendasi_untuk
from training.models import Capaian, ProsesTrainee, Trainee


class Command(BaseCommand):
    help = ("Mengisi data untuk semua fitur analitik AI sekaligus: trainee, proses, dan capaian harian dibangkitkan dari "
            "Manpower Data (buat_capaian_sintetis), lalu model risiko, anomali, dan rekomendasi dilatih "
            "(train_ai_models). Prasyarat: python manage.py seed_demo. Data lama diganti hanya bila memakai --reset.")

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true",
                            help="Ganti Trainee, Capaian, dan Sertifikat yang sudah ada dengan data dummy baru.")
        parser.add_argument("--seed", type=int, default=2026, help="Seed acak (hasil sama untuk seed yang sama).")
        parser.add_argument("--anomali", type=float, default=0.008, help="Rasio capaian yang disisipi salah input.")

    def handle(self, *args, **opts):
        if not Manpower.objects.exists() or not Proses.objects.exists():
            raise CommandError("Manpower Data atau master proses masih kosong. Jalankan dulu: python manage.py seed_demo")
        if (Trainee.objects.exists() or Capaian.objects.exists()) and not opts["reset"]:
            raise CommandError("Data trainee/capaian sudah ada, jadi tidak ditimpa. Tambahkan --reset bila ingin "
                               "menggantinya (Trainee, Capaian, dan Sertifikat dihapus lalu dibuat ulang).")

        call_command("buat_capaian_sintetis", seed=opts["seed"], anomali=opts["anomali"],
                     stdout=self.stdout, stderr=self.stderr)
        call_command("train_ai_models", stdout=self.stdout, stderr=self.stderr)
        self.ringkasan()

    def ringkasan(self):
        """Periksa tiap fitur AI dengan fungsi yang dipakai halaman aplikasi, supaya kelihatan ada isinya."""
        today = timezone.localdate()
        self.stdout.write("\nPemeriksaan fitur AI:")

        risiko = collect_active_risks()
        tinggi = sum(1 for r in risiko if r["level"] == "tinggi")
        training = ProsesTrainee.objects.filter(status=ProsesTrainee.Status.TRAINING).count()
        self.stdout.write(f"  Deteksi dini risiko   : {tinggi} risiko tinggi, {len(risiko) - tinggi} perlu pantauan "
                          f"(dari {training} proses yang sedang training) -> dashboard Trainer")

        sampel = (Capaian.objects.filter(aktif=True).select_related("trainee", "proses")
                  .order_by("-tanggal", "-dibuat").first())
        if sampel and Capaian.objects.filter(trainee=sampel.trainee, proses=sampel.proses, aktif=True).count() > 5:
            ketemu = check_capaian_anomaly(sampel.trainee, sampel.proses, sampel.output * 10, sampel.reject)
            self.stdout.write(f"  Deteksi anomali input : output x10 {'terdeteksi' if ketemu else 'TIDAK terdeteksi'} "
                              f"-> halaman Input Capaian")

        trainee = Trainee.objects.filter(aktif=True).first()
        if trainee:
            top = rekomendasi_untuk(trainee)["items"]
            if top:
                self.stdout.write(f"  Rekomendasi penempatan: {len(top)} saran per trainee, mis. {top[0]['proses']} · "
                                  f"{top[0]['lini']} · {top[0]['shift']} -> profil trainee")

        insight = hitung_insight(today.replace(day=1), today)
        self.stdout.write(f"  Ringkasan insight     : {len(insight['narasi'])} kalimat bulan ini "
                          f"({insight['periode_baris']} baris capaian) -> dashboard Super Admin dan laporan")

        batas = today + timedelta(days=settings.CONTRACT_WARNING_DAYS)
        kontrak = Trainee.objects.filter(aktif=True, kontrak_berakhir__range=(today, batas)).count()
        self.stdout.write(f"  Notifikasi kontrak    : {kontrak} trainee berakhir kontrak <= {settings.CONTRACT_WARNING_DAYS} hari")
