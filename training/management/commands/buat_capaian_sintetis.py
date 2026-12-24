from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from ai_parser.models import Manpower, Penempatan
from master.models import Proses, Shift
from training.models import Capaian, ProsesTrainee, RiwayatShift, Sertifikat, Trainee
from training.sintetis import bangkitkan, ekspor, parameter_proses

ARTEFAK = Path(__file__).resolve().parents[2] / "artefak"


class Command(BaseCommand):
    help = ("Membangkitkan data training sintetis (trainee, proses, capaian harian) dari Manpower Data, "
            "Manpower Loading, dan master proses, lalu mengekspor dataset CSV ke training/artefak/. "
            "Menghapus seluruh Trainee, Capaian, dan Sertifikat yang ada.")

    def add_arguments(self, parser):
        parser.add_argument("--seed", type=int, default=2026, help="Seed acak (hasil sama untuk seed yang sama).")
        parser.add_argument("--anomali", type=float, default=0.008, help="Rasio capaian yang disisipi salah input.")

    def handle(self, *args, **opts):
        today = timezone.localdate()
        params = parameter_proses(Proses.objects.all())
        if not params:
            self.stderr.write("Master proses kosong. Jalankan seed_demo dulu.")
            return
        penempatan = {}
        for p in Penempatan.objects.filter(manpower__isnull=False, proses__isnull=False).select_related(
                "manpower", "proses", "shift"):
            penempatan.setdefault(p.manpower.employee_number, (p.proses.kode, p.lini_id, p.shift.kode))
        manpower = list(Manpower.objects.order_by("employee_number"))
        hasil = bangkitkan(manpower, penempatan, params, today, seed=opts["seed"], rasio_anomali=opts["anomali"])

        trainers = list(User.objects.filter(role=User.Role.TRAINER, is_active=True))
        shifts = {s.kode: s for s in Shift.objects.all()}
        with transaction.atomic():
            for model in (Sertifikat, Capaian, ProsesTrainee, RiwayatShift, Trainee):
                model.objects.all().delete()
            trainee = {}
            for t in hasil["trainees"]:
                mp, shift = t["mp"], shifts.get(t["shift_kode"])
                trainee[mp.employee_number] = obj = Trainee.objects.create(
                    emp_no=mp.employee_number, nama=mp.employee_name, shift=shift, lini_id=t["lini_id"],
                    kontrak_berakhir=t["kontrak"], mulai_training=mp.doc, aktif=t["aktif"])
                if shift:
                    RiwayatShift.objects.create(trainee=obj, shift=shift, lini_id=t["lini_id"], mulai=mp.doc)
            pts = {}
            for tr in hasil["trainings"]:
                key = (tr["emp_no"], tr["kode"])
                if key in pts:
                    continue
                pts[key] = ProsesTrainee(
                    trainee=trainee[tr["emp_no"]], proses=params[tr["kode"]]["proses"], mulai=tr["mulai"],
                    status=ProsesTrainee.Status.QUALIFIED if tr["lulus"] else ProsesTrainee.Status.TRAINING,
                    tanggal_qualified=tr["lulus"])
            ProsesTrainee.objects.bulk_create(pts.values())
            Capaian.objects.bulk_create([
                Capaian(trainee=trainee[c["emp_no"]], proses=params[c["kode"]]["proses"], tanggal=c["tanggal"],
                        output=c["output"], reject=c["reject"],
                        dicatat_oleh=trainers[i % len(trainers)] if trainers else None)
                for i, c in enumerate(hasil["capaian"])], batch_size=2000)

        files = ekspor(hasil, ARTEFAK)
        lulus = sum(1 for t in hasil["trainings"] if t["lulus"])
        self.stdout.write(self.style.SUCCESS(
            f"Data sintetis: {len(hasil['trainees'])} trainee, {len(hasil['trainings'])} periode training "
            f"({lulus} lulus), {len(hasil['capaian'])} capaian harian, {len(hasil['anomali'])} salah input berlabel."))
        self.stdout.write("Dataset: " + ", ".join(str(f) for f in files))
