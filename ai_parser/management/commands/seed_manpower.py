"""Mengisi tabel Manpower (Haemo 2700) dengan data dummy bergaya file Excel MP Loading."""
from django.core.management.base import BaseCommand

from ai_parser.dummy_manpower import generate
from ai_parser.models import Manpower
from ai_parser.word_parser import TARGET_DEPT_CODE
from master.models import Shift

# Shift pada Excel -> pilihan shift di aplikasi (Normal, Non-shift, dan kode master Shift).
# Huruf grup dipertahankan karena menentukan supervisor; pola 3X2 / 7to7 tidak dibedakan.
SHIFT_MAP = {
    "N": "Normal",
    "A(3X2)SHIFT": "A", "B(3X2)SHIFT": "B", "C(3X2)SHIFT": "C",
    "A (7to7) SHIFT": "A", "B (7to7) SHIFT": "B",
}
# Master shift yang dibutuhkan agar dropdown di halaman Manpower Data bisa memilih nilai tersebut.
MASTER_SHIFTS = {"A": "Shift A (pagi)", "B": "Shift B (siang)", "C": "Shift C (malam)"}


class Command(BaseCommand):
    help = ("Mengisi tabel Manpower (Haemo 2700) dengan data dummy sesuai struktur file Excel MP Loading. "
            "Emp No yang sudah ada dilewati, jadi aman dijalankan berulang.")

    def add_arguments(self, parser):
        parser.add_argument("--rows", type=int, default=596,
                            help="jumlah baris sebelum disaring ke section Haemo (default 596, seperti file Excel)")
        parser.add_argument("--seed", type=int, default=2046, help="seed acak agar hasil bisa diulang")

    def handle(self, *args, **opts):
        rows = generate(opts["rows"], opts["seed"])
        haemo = [r for r in rows if r["section"].startswith("HAEMO")]  # departemen lain tidak diimpor aplikasi

        for kode, nama in MASTER_SHIFTS.items():
            Shift.objects.get_or_create(kode=kode, defaults={"nama": nama})

        existing = set(Manpower.objects.filter(employee_number__in=[r["emp_no"] for r in haemo])
                       .values_list("employee_number", flat=True))
        new = [
            Manpower(
                employee_number=r["emp_no"], employee_name=r["name"], doc=r["doc"], position=r["position"],
                section_code=TARGET_DEPT_CODE, section="Haemo", supervisor=r["supervisor"],
                shift=SHIFT_MAP[r["shift"]], status=r["status"], remarks=r["remarks"] or "",
            )
            for r in haemo if r["emp_no"] not in existing
        ]
        Manpower.objects.bulk_create(new, batch_size=500)

        self.stdout.write(self.style.SUCCESS(
            f"{len(new)} baris Manpower ditambahkan, {len(existing)} sudah ada (dilewati), "
            f"{len(rows) - len(haemo)} baris staf/office dari Excel tidak dimasukkan."))
