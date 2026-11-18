import csv
from datetime import date, datetime
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import User
from ai_parser.models import Manpower
from master.models import Proses
from training.factories import make_shift_lini
from training.models import Capaian, ProsesTrainee, RiwayatShift, Sertifikat, Trainee

SEED_DIR = Path(__file__).resolve().parents[2] / "seed_data"


def _tanggal(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(v) if v else None


def baca_manpower(path):
    """CSV (kolom emp_no, nama, doc, position, supervisor, shift, status, remarks) atau
    .xlsx dengan sheet 'MP' (format file Manpower Loading). Hanya section Haemo (2700)."""
    path = Path(path)
    if path.suffix.lower() != ".xlsx":
        with open(path, newline="", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    from openpyxl import load_workbook
    ws = load_workbook(path, data_only=True)["MP"]
    rows = []
    for r in ws.iter_rows(min_row=2, values_only=True):
        if not r[0] or "HAEMO" not in str(r[4] or "").upper():
            continue
        rows.append({"emp_no": str(r[0]).strip(), "nama": r[1], "doc": r[2], "position": r[3] or "",
                     "supervisor": r[5] or "", "shift": r[6] or "", "status": r[7] or "", "remarks": r[8] or ""})
    return rows


class Command(BaseCommand):
    help = ("Mengisi akun, master proses, dan data manpower. Data bawaan (training/seed_data) sudah dianonimkan. "
            "Aman dijalankan berulang; pakai --reset untuk menghapus data demo lama.")

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true",
                            help="Hapus semua Trainee, Capaian, Sertifikat, Manpower, dan Proses sebelum mengisi ulang "
                                 "(Audit Log tidak dihapus).")
        parser.add_argument("--manpower", metavar="FILE",
                            help="Pakai file manpower sendiri (.csv atau .xlsx Manpower Loading), "
                                 "mis. data asli untuk dipakai lokal. Jangan di-commit.")
        parser.add_argument("--proses", metavar="FILE", help="Pakai file master proses (.csv) sendiri.")

    def handle(self, *args, **opts):
        manpower_file = opts["manpower"] or SEED_DIR / "manpower.csv"
        proses_file = opts["proses"] or SEED_DIR / "master_proses.csv"
        for p in (manpower_file, proses_file):
            if not Path(p).exists():
                raise CommandError(f"File tidak ditemukan: {p}")

        with transaction.atomic():
            if opts["reset"]:
                for model in (Sertifikat, Capaian, ProsesTrainee, RiwayatShift, Trainee, Manpower, Proses):
                    model.objects.all().delete()
                self.stdout.write("Data demo lama dihapus.")
            self.seed_akun()
            make_shift_lini()
            n_proses = self.seed_proses(proses_file)
            n_mp = self.seed_manpower(manpower_file)

        self.stdout.write(self.style.SUCCESS(
            f"Seed selesai: {n_proses} proses, {n_mp} manpower. "
            "Login: superadmin / admin12345  |  trainer_dedi / trainer12345"))

    def seed_akun(self):
        admin, _ = User.objects.get_or_create(username="superadmin", defaults={
            "email": "superadmin@perusahaan.com", "role": User.Role.SUPER_ADMIN, "first_name": "Super Admin",
            "is_staff": True, "is_superuser": True})
        admin.set_password("admin12345")
        admin.save()
        for uname, nama, no in (("trainer_dedi", "Dedi Kurniawan", "EM-0001"), ("trainer_sari", "Sari Utami", "EM-0002"),
                                ("trainer_budi", "Budi Santoso", "EM-0003")):
            u, _ = User.objects.get_or_create(username=uname, defaults={
                "email": f"{uname.split('_')[1]}@perusahaan.com", "first_name": nama, "role": User.Role.TRAINER,
                "emp_no": no, "is_active": uname != "trainer_budi"})
            u.set_password("trainer12345")
            u.save()

    def seed_proses(self, path):
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        for r in rows:
            Proses.objects.update_or_create(kode=r["kode_proses"].strip().upper(), defaults={
                "nama": r["nama_proses"].strip(), "target_harian": int(r["target_output_per_hari"]),
                "durasi_maks_hari": int(r["durasi_maks_hari"])})
        return len(rows)

    def seed_manpower(self, path):
        rows = baca_manpower(path)
        for r in rows:
            Manpower.objects.update_or_create(employee_number=str(r["emp_no"]).strip(), defaults={
                "employee_name": r["nama"], "doc": _tanggal(r["doc"]), "position": r["position"],
                "supervisor": r["supervisor"], "shift": r["shift"], "status": r["status"], "remarks": r["remarks"]})
        return len(rows)
