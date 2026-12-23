"""Satu perintah untuk mengisi data dummy semua fitur analitik AI dari Manpower Data."""
import random
from datetime import date, timedelta
from math import ceil

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Avg
from django.utils import timezone

from ai_parser.models import Manpower
from master.models import Proses
from reports.insights import hitung_insight
from training.ml import check_capaian_anomaly, collect_active_risks, predict_proses_risk, rekomendasi_untuk
from accounts.models import User
from training.models import Capaian, ProsesTrainee, Sertifikat, Trainee


class Command(BaseCommand):
    help = ("Mengisi data untuk semua fitur analitik AI sekaligus: trainee, proses, dan capaian harian dibangkitkan dari "
            "Manpower Data (buat_capaian_sintetis), lalu model risiko, anomali, dan rekomendasi dilatih "
            "(train_ai_models). Prasyarat: python manage.py seed_demo. Data lama diganti hanya bila memakai --reset.")

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true",
                            help="Ganti Trainee, Capaian, dan Sertifikat yang sudah ada dengan data dummy baru.")
        parser.add_argument("--seed", type=int, default=2026, help="Seed acak (hasil sama untuk seed yang sama).")
        parser.add_argument("--anomali", type=float, default=0.008, help="Rasio capaian yang disisipi salah input.")
        parser.add_argument("--sertifikat-sejak", metavar="YYYY-MM-DD",
                            help="Terbitkan sertifikat dummy untuk proses yang lulus sejak tanggal ini "
                                 "(bawaan: tanggal 1, tiga bulan sebelum bulan ini).")
        parser.add_argument("--tanpa-sertifikat", action="store_true", help="Jangan membuat sertifikat dummy.")
        parser.add_argument("--tanpa-peringatan", action="store_true",
                            help="Jangan menyebar data untuk peringatan masa training, early warning risiko, dan kontrak.")

    def handle(self, *args, **opts):
        if not Manpower.objects.exists() or not Proses.objects.exists():
            raise CommandError("Manpower Data atau master proses masih kosong. Jalankan dulu: python manage.py seed_demo")
        if (Trainee.objects.exists() or Capaian.objects.exists()) and not opts["reset"]:
            raise CommandError("Data trainee/capaian sudah ada, jadi tidak ditimpa. Tambahkan --reset bila ingin "
                               "menggantinya (Trainee, Capaian, dan Sertifikat dihapus lalu dibuat ulang).")

        call_command("buat_capaian_sintetis", seed=opts["seed"], anomali=opts["anomali"],
                     stdout=self.stdout, stderr=self.stderr)
        call_command("train_ai_models", stdout=self.stdout, stderr=self.stderr)
        if not opts["tanpa_sertifikat"]:
            self.buat_sertifikat(opts["sertifikat_sejak"])
        if not opts["tanpa_peringatan"]:
            self.siapkan_peringatan(random.Random(opts["seed"]))
        self.ringkasan()

    # Sebaran data demo untuk tiga peringatan di dashboard Trainer ------------------------------------------------
    MIN_LEWAT, MIN_DEKAT, MIN_SEDANG, KONTRAK_TARGET = 3, 5, 4, 12
    OFFSET_KONTRAK = (1, 2, 4, 6, 8, 11, 14, 17, 20, 23, 26, 29, 30)

    def siapkan_peringatan(self, rng):
        """Pastikan tiap peringatan punya beberapa contoh yang beragam, tanpa mengubah data lain secara berarti.

        Hanya trainee aktif dengan proses terkini (belum pindah ke proses yang lebih baru) yang disesuaikan:
        tanggal mulai digeser paling jauh 15 hari, output beberapa hari terakhir dinaikkan seperlunya, dan
        tanggal akhir kontrak diatur ulang. Data percobaan lama yang sudah ditinggalkan trainee tidak disentuh.
        """
        today = timezone.localdate()
        baris = []
        for pt in ProsesTrainee.objects.filter(status=ProsesTrainee.Status.TRAINING, trainee__aktif=True,
                                               proses__durasi_maks_hari__gt=0).select_related("trainee", "proses"):
            if not ProsesTrainee.objects.filter(trainee=pt.trainee, mulai__gt=pt.mulai).exists():
                baris.append(pt)
        baris.sort(key=lambda pt: (-pt.lama_hari / pt.proses.durasi_maks_hari, pt.trainee.emp_no))

        # 1) Peringatan masa training: cukup banyak yang sudah lewat batas dan yang hampir mencapainya.
        rasio = lambda pt: pt.lama_hari / pt.proses.durasi_maks_hari
        ambang = settings.TRAINING_WARNING_RATIO
        digeser = 0
        for batas_bawah, batas_atas, jumlah, target in ((1.0, 99, self.MIN_LEWAT, (1.30, 1.12, 1.02)),
                                                         (ambang, 1.0, self.MIN_DEKAT, (0.99, 0.97, 0.95, 0.93, 0.91))):
            ada = sum(1 for pt in baris if batas_bawah <= rasio(pt) < batas_atas)
            kandidat = [pt for pt in baris if rasio(pt) < batas_bawah]
            for pt in kandidat:
                if ada >= jumlah:
                    break
                sasaran = ceil(target[min(ada, len(target) - 1)] * pt.proses.durasi_maks_hari)
                geser = sasaran - pt.lama_hari
                if 0 < geser <= 15:
                    pt.mulai = today - timedelta(days=sasaran)
                    pt.save(update_fields=["mulai"])
                    ada += 1
                    digeser += 1
        # 2) Early warning risiko: sisakan beberapa "perlu pantauan" di antara yang berisiko tinggi.
        sedang = sum(1 for r in collect_active_risks() if r["level"] == "sedang" and r["pt"] in baris)
        dinaikkan = 0
        for pt in sorted(baris, key=rasio):  # yang waktunya paling longgar paling mudah turun ke "perlu pantauan"
            if sedang >= self.MIN_SEDANG:
                break
            rows = list(Capaian.objects.filter(trainee=pt.trainee, proses=pt.proses, aktif=True).order_by("tanggal"))
            pred = predict_proses_risk(pt, capaian_rows=rows)
            if not pred or pred["level"] != "tinggi" or len(rows) < 6:
                continue
            asli = [c.output for c in rows[-6:]]
            for faktor in (1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.8, 2.0, 2.5):
                for c, o in zip(rows[-6:], asli):
                    c.output = round(o * faktor)
                if (predict_proses_risk(pt, capaian_rows=rows) or {}).get("level") == "sedang":
                    Capaian.objects.bulk_update(rows[-6:], ["output"])
                    sedang += 1
                    dinaikkan += 1
                    break
        # 3) Notifikasi finish kontrak: sebar tanggal akhir kontrak dalam batas peringatan.
        batas = today + timedelta(days=settings.CONTRACT_WARNING_DAYS)
        aktif = Trainee.objects.filter(aktif=True, kontrak_berakhir__isnull=False)
        ada = aktif.filter(kontrak_berakhir__range=(today, batas)).count()
        kontrak_diatur = 0
        if ada < self.KONTRAK_TARGET:
            lain = list(aktif.exclude(kontrak_berakhir__range=(today, batas)).order_by("emp_no"))
            rng.shuffle(lain)
            terpakai = set(aktif.filter(kontrak_berakhir__range=(today, batas)).values_list("kontrak_berakhir", flat=True))
            offset = [today + timedelta(days=d) for d in self.OFFSET_KONTRAK
                      if today + timedelta(days=d) <= batas and today + timedelta(days=d) not in terpakai]
            for t, tanggal in zip(lain[:self.KONTRAK_TARGET - ada], offset + offset):
                t.kontrak_berakhir = tanggal
                t.save(update_fields=["kontrak_berakhir"])
                kontrak_diatur += 1
        self.stdout.write(f"Data peringatan: {digeser} tanggal mulai training digeser, {dinaikkan} trainee risiko tinggi dinaikkan "
                          f"ke perlu pantauan, {kontrak_diatur} tanggal akhir kontrak diatur ulang.")

    def buat_sertifikat(self, sejak):
        """Satu sertifikat untuk tiap proses yang lulus sejak tanggal tertentu, bernomor urut per tahun menurut tanggal lulus."""
        today = timezone.localdate()
        if sejak:
            try:
                sejak = date.fromisoformat(sejak)
            except ValueError:
                raise CommandError("--sertifikat-sejak harus berformat YYYY-MM-DD, mis. 2026-09-01")
        else:
            bulan = today.month - 3
            sejak = date(today.year - (1 if bulan < 1 else 0), bulan + 12 if bulan < 1 else bulan, 1)
        trainer = User.objects.filter(role=User.Role.TRAINER, is_active=True).order_by("id").first()
        lulus = (ProsesTrainee.objects.filter(status=ProsesTrainee.Status.QUALIFIED, tanggal_qualified__gte=sejak)
                 .select_related("trainee", "proses").order_by("tanggal_qualified", "id"))
        with transaction.atomic():
            for pt in lulus:
                rata = (Capaian.objects.filter(trainee=pt.trainee, proses=pt.proses, aktif=True,
                                               tanggal__lte=pt.tanggal_qualified).aggregate(r=Avg("output"))["r"] or 0)
                Sertifikat.objects.create(
                    nomor=Sertifikat.nomor_berikutnya(pt.tanggal_qualified.year), trainee=pt.trainee, proses=pt.proses,
                    tanggal=pt.tanggal_qualified, dicetak_oleh=trainer, rata_output=round(rata))
        self.stdout.write(f"Sertifikat dummy: {lulus.count()} sertifikat untuk proses yang lulus sejak {sejak:%d-%m-%Y}.")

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

        sert = Sertifikat.objects.count()
        self.stdout.write(f"  Sertifikat            : {sert} sertifikat -> dashboard dan halaman evaluasi trainee")
        batas = today + timedelta(days=settings.CONTRACT_WARNING_DAYS)
        kontrak = Trainee.objects.filter(aktif=True, kontrak_berakhir__range=(today, batas)).count()
        self.stdout.write(f"  Notifikasi kontrak    : {kontrak} trainee berakhir kontrak <= {settings.CONTRACT_WARNING_DAYS} hari")
