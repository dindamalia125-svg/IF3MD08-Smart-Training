import csv
import re
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import User
from ai_parser.loading_parser import baca_loading, simpan_loading
from ai_parser.models import Manpower, Penempatan
from master.models import Lini, Proses, Shift, hitung_cycle_time
from training.models import Capaian, ProsesTrainee, RiwayatShift, Sertifikat, Trainee

SEED_DIR = Path(__file__).resolve().parents[2] / "seed_data"


POSISI_ATASAN = {"supervisor", "ass. supervisor", "section head", "division head"}


def kode_shift(teks):
    """'A (7to7) SHIFT' -> 'A(7to7)'; 'N' tetap 'N' (kode di master Shift maks. 10 karakter)."""
    return re.sub(r"\s+", "", re.sub(r"\s*SHIFT\s*$", "", str(teks or ""), flags=re.I))


def sesuaikan_supervisor(rows):
    """Supervisor tiap karyawan mengikuti supervisor shift-nya (A/B/C/N): supervisor yang paling banyak
    memegang shift itu. Baris atasan (Supervisor s.d. Division Head) tidak diubah. Return jumlah baris diubah."""
    hitung = {}
    for r in rows:
        if r["supervisor"] and r["shift"] and r["position"].strip().lower() not in POSISI_ATASAN:
            hitung.setdefault(r["shift"][0].upper(), Counter())[r["supervisor"]] += 1
    diubah = 0
    for r in rows:
        grup = hitung.get(r["shift"][:1].upper())
        if grup and r["position"].strip().lower() not in POSISI_ATASAN:
            spv = grup.most_common(1)[0][0]
            if r["supervisor"] != spv:
                r["supervisor"], diubah = spv, diubah + 1
    return diubah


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
            rows = list(csv.DictReader(f))
        for r in rows:
            r["shift"] = kode_shift(r["shift"])
        return rows
    from openpyxl import load_workbook
    ws = load_workbook(path, data_only=True)["MP"]
    rows = []
    for r in ws.iter_rows(min_row=2, values_only=True):
        if not r[0] or "HAEMO" not in str(r[4] or "").upper():
            continue
        rows.append({"emp_no": str(r[0]).strip(), "nama": r[1], "doc": r[2], "position": r[3] or "",
                     "supervisor": r[5] or "", "shift": kode_shift(r[6]), "status": r[7] or "", "remarks": r[8] or ""})
    return rows


class Command(BaseCommand):
    help = ("Mengisi akun, master proses, dan data manpower. Data bawaan (training/seed_data) sudah dianonimkan. "
            "Aman dijalankan berulang; pakai --reset untuk menghapus data demo lama.")

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true",
                            help="Hapus semua Manpower Loading, Trainee, Capaian, Sertifikat, Manpower, Proses, Shift, dan Lini sebelum "
                                 "mengisi ulang (akun dan Audit Log tidak dihapus).")
        parser.add_argument("--tanpa-akun", action="store_true", help="Jangan membuat akun demo (superadmin, trainer_*).")
        parser.add_argument("--manpower", metavar="FILE",
                            help="Pakai file manpower sendiri (.csv atau .xlsx Manpower Loading), "
                                 "mis. data asli untuk dipakai lokal. Jangan di-commit.")
        parser.add_argument("--proses", metavar="FILE", help="Pakai file master proses (.csv) sendiri.")
        parser.add_argument("--loading", metavar="FILE",
                            help="Pakai file Manpower Loading sendiri (.xlsx asli atau .csv). Jangan di-commit.")

    def handle(self, *args, **opts):
        manpower_file = opts["manpower"] or SEED_DIR / "manpower.csv"
        proses_file = opts["proses"] or SEED_DIR / "master_proses.csv"
        loading_file = opts["loading"] or SEED_DIR / "loading.csv"
        for p in (manpower_file, proses_file, loading_file):
            if not Path(p).exists():
                raise CommandError(f"File tidak ditemukan: {p}")

        with transaction.atomic():
            if opts["reset"]:
                for model in (Penempatan, Sertifikat, Capaian, ProsesTrainee, RiwayatShift, Trainee, Manpower, Proses, Shift, Lini):
                    model.objects.all().delete()
                self.stdout.write("Data demo lama dihapus.")
            if not opts["tanpa_akun"]:
                self.seed_akun()
            n_proses = self.seed_proses(proses_file)
            n_mp, n_spv = self.seed_manpower(manpower_file)
            loading = simpan_loading(baca_loading(loading_file))

        self.stdout.write(self.style.SUCCESS(
            f"Seed selesai: {n_proses} proses, {Shift.objects.count()} shift, {Lini.objects.count()} lini, "
            f"{n_mp} manpower ({n_spv} supervisor disesuaikan dengan shift), "
            f"{loading['slot']} slot loading ({loading['terisi']} terisi, {loading['tidak_dikenal']} Emp No tidak ada "
            "di Manpower Data)."))
        if not opts["tanpa_akun"]:
            self.stdout.write("Akun demo: superadmin / admin12345  |  trainer_dedi / trainer12345")

    def seed_akun(self):
        admin, dibuat = User.objects.get_or_create(username="superadmin", defaults={
            "email": "superadmin@perusahaan.com", "role": User.Role.SUPER_ADMIN, "first_name": "Super Admin",
            "is_staff": True, "is_superuser": True})
        if dibuat:  # akun yang sudah ada (dan passwordnya) tidak ditimpa
            admin.set_password("admin12345")
            admin.save()
        for uname, nama, no in (("trainer_dedi", "Dedi Kurniawan", "EM-0001"), ("trainer_sari", "Sari Utami", "EM-0002"),
                                ("trainer_budi", "Budi Santoso", "EM-0003")):
            u, dibuat = User.objects.get_or_create(username=uname, defaults={
                "email": f"{uname.split('_')[1]}@perusahaan.com", "first_name": nama, "role": User.Role.TRAINER,
                "emp_no": no, "is_active": uname != "trainer_budi"})
            if dibuat:
                u.set_password("trainer12345")
                u.save()

    def seed_proses(self, path):
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        for r in rows:
            target = int(r["target_output_per_hari"])
            ct = (r.get("cycle_time_detik") or "").strip()  # kolom opsional; kosong = dihitung dari target dan jam kerja
            Proses.objects.update_or_create(kode=r["kode_proses"].strip().upper(), defaults={
                "nama": r["nama_proses"].strip(), "target_harian": target,
                "durasi_maks_hari": int(r["durasi_maks_hari"]),
                "cycle_time_detik": Decimal(ct) if ct else hitung_cycle_time(target, int(r.get("jam_kerja_per_hari") or 8))})
        return len(rows)

    def seed_shift_lini(self, kode_dipakai):
        with open(SEED_DIR / "master_shift.csv", newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                Shift.objects.update_or_create(kode=r["kode"], defaults={"nama": r["nama"]})
        for kode in sorted(kode_dipakai):  # shift di data manpower yang belum ada di master
            Shift.objects.get_or_create(kode=kode, defaults={"nama": f"Shift {kode}"})
        with open(SEED_DIR / "master_lini.csv", newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                Lini.objects.update_or_create(nama=r["nama"], defaults={"lokasi": r["lokasi"]})

    def seed_manpower(self, path):
        rows = baca_manpower(path)
        n_spv = sesuaikan_supervisor(rows)
        self.seed_shift_lini({r["shift"] for r in rows if r["shift"]})
        for r in rows:
            Manpower.objects.update_or_create(employee_number=str(r["emp_no"]).strip(), defaults={
                "employee_name": r["nama"], "doc": _tanggal(r["doc"]), "position": r["position"],
                "supervisor": r["supervisor"], "shift": r["shift"], "status": r["status"], "remarks": r["remarks"]})
        return len(rows), n_spv
