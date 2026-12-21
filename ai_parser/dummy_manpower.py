#!/usr/bin/env python3
"""Pembuat data dummy "MP Loading" (daftar manpower per section).

Struktur kolom dan sebaran kategori meniru file MP Loading asli, tetapi semua nama,
Emp No, dan supervisor adalah karangan. Modul ini hanya memakai Python standar dan
openpyxl, dan tidak membutuhkan file aslinya.

Dua cara memakainya:
  * Ke database: `python manage.py seed_manpower` (lihat ai_parser/management/commands).
  * Ke file Excel (tanpa Django):
        python ai_parser/dummy_manpower.py
        python ai_parser/dummy_manpower.py --rows 300 --seed 7 --out dummy_300.xlsx

Hubungan antar kolom yang dijaga (mengikuti data asli):
  * Supervisor menentukan shift (grup A, B, N, C) dan section yang diawasi.
  * Section WIP A3X2 / B3X2 / C3X2 dan 2700 N memaksa shift yang sesuai.
  * Status berkaitan dengan tahun masuk (DOc): Permanent masuk lama, Contract/AKAD baru.
  * Emp No naik mengikuti DOc (karyawan lebih baru punya nomor lebih besar).
  * Baris Remarks (Abscond, End Contract opr, MTL) diletakkan di akhir, seperti file asli.
"""
import argparse
import calendar
import datetime as dt
import random
from collections import Counter

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

HEADERS = ["Emp No", "Emp Name", "DOc", "Position", "Section", "Supervisor",
           "Shift", "Status", "Remarks", "Last day", "Transfer date"]
COL_WIDTHS = [9.2, 33.2, 16.8, 18.5, 24.5, 29.0, 18.5, 15.3, 26.7, 11.0, 12.5]

# Tanggal masuk terbaru pada data asli; tidak ada DOc setelah tanggal ini.
CUTOFF = dt.date(2026, 10, 27)

# ----------------------------------------------------------------------------
# Sebaran kategori (bobot relatif, dihitung dari data asli)
# ----------------------------------------------------------------------------
POSITION_W = {"Operator": 555, "Sub Leader": 21, "Leader": 5, "Material Handle": 5}

# Status menurut posisi.
STATUS_W = {
    "Operator": {"Contract JMS": 385, "Permanent": 88, "AKAD JMS": 76, "CONTRACT RECALL": 6},
    "Sub Leader": {"Permanent": 1},
    "Leader": {"Permanent": 1},
    "Material Handle": {"Contract JMS": 3, "Permanent": 2},
}

# Grup = satu supervisor beserta anak buahnya.
GROUP_W = {"A": 198, "B": 184, "N": 133, "C": 62, "OFFICE": 3}

L1, L2, L3 = "HAEMO (2700) LINE 1", "HAEMO (2700) LINE 2", "HAEMO (2700) LINE 3"
N2700, WIP = "HAEMO (2700) N", "HAEMO ( WIP )"
WIP_A, WIP_B, WIP_C = "HAEMO (WIP A3X2)", "HAEMO (WIP B3X2)", "HAEMO (WIP C3X2)"
LINE_SECTIONS = {L1, L2, L3}

SECTION_W = {
    "A": {L1: 19, L2: 65, L3: 52, WIP_A: 62, WIP: 1},
    "B": {L1: 21, L2: 63, L3: 40, WIP_B: 61},
    "N": {N2700: 89, L1: 5, L2: 16, L3: 19, WIP: 3},
    "C": {WIP_C: 62},
    "OFFICE": {"OFFICE": 1},
}
# Section yang memaksa shift tertentu.
FORCED_SHIFT = {WIP_A: "A(3X2)SHIFT", WIP_B: "B(3X2)SHIFT", WIP_C: "C(3X2)SHIFT",
                N2700: "N", "OFFICE": "N"}
# Bobot untuk section yang tidak memaksa shift (sudah dikurangi baris WIP yang shift-nya dipaksa).
SHIFT_W = {
    "A": {"A(3X2)SHIFT": 88, "A (7to7) SHIFT": 41, "N": 8},
    "B": {"B(3X2)SHIFT": 71, "B (7to7) SHIFT": 53},
    "N": {"N": 1},
    "C": {"C(3X2)SHIFT": 1},
    "OFFICE": {"N": 1},
}

# Tahun masuk (DOc) menurut status.
YEAR_W = {
    "Permanent": {1994: 1, 1996: 1, 1997: 6, 1998: 2, 1999: 2, 2000: 2, 2001: 9, 2003: 1,
                  2004: 13, 2005: 9, 2006: 4, 2007: 2, 2008: 16, 2009: 27, 2010: 12,
                  2011: 5, 2012: 2, 2013: 3, 2014: 1, 2015: 1, 2016: 2, 2017: 2, 2018: 1},
    "Contract JMS": {2021: 3, 2022: 13, 2023: 10, 2024: 13, 2025: 14, 2026: 337},
    "AKAD JMS": {2022: 18, 2023: 7, 2024: 49, 2025: 2},
    "CONTRACT RECALL": {2025: 6},
}
# Rata-rata jumlah orang per tanggal masuk (kontrak masuk berkelompok, permanen satu-satu).
BATCH_SIZE = {"Permanent": 1.5, "Contract JMS": 16, "AKAD JMS": 16, "CONTRACT RECALL": 16}
# Kontrak 2026 masuk bergelombang pada bulan-bulan tertentu.
MONTH_W_2026 = {1: 1, 2: 15, 5: 18, 6: 75, 7: 8, 8: 68, 9: 72, 10: 80}
# Hari masuk lebih sering Senin, Selasa, dan Kamis (Senin=0).
WEEKDAY_W = {0: 100, 1: 184, 2: 52, 3: 200, 4: 53, 5: 5, 6: 2}
NAME_TOKENS_W = {1: 46, 2: 281, 3: 225, 4: 44}

# ----------------------------------------------------------------------------
# Manajemen (tetap, sepuluh baris): Division Head, Section Head, Supervisor, dst.
# Emp No 10001-10010 sengaja di luar rentang nomor yang dipakai karyawan lain.
# ----------------------------------------------------------------------------
# (emp_no, nama, DOc, posisi, section, shift, status, kunci grup bila jadi supervisor)
MANAGEMENT = [
    ("10001", "BAMBANG HARIYANTO", dt.date(2003, 3, 12), "Division Head", "PCT2-2 STAFF", "N", "Permanent", "DH"),
    ("10002", "DEWI ANGGRAINI PUTRI", dt.date(2005, 8, 1), "Section Head", "PCT2-2 STAFF", "N", "Permanent", None),
    ("10003", "AGUS SALIM HARAHAP", dt.date(2008, 5, 19), "Section Head", "PCT2-2 STAFF", "N", "Permanent", None),
    ("10004", "TOMI RAHARJO SIMBOLON", dt.date(2009, 2, 9), "Supervisor", WIP_A, "A(3X2)SHIFT", "Permanent", "A"),
    ("10005", "NURHAYATI SYAFITRI", dt.date(2010, 6, 21), "Ass. Supervisor", L1, "B (7to7) SHIFT", "Permanent", "B"),
    ("10006", "ARIF BUDIMAN LUBIS", dt.date(2008, 11, 3), "Supervisor", "PCT2-2 STAFF", "N", "Permanent", "N"),
    ("10007", "LINDA MARLINA SARI", dt.date(2011, 1, 17), "Ass. Supervisor", "PCT2-2 STAFF", "C(3X2)SHIFT", "Permanent", "C"),
    ("10008", "RENDI KURNIAWAN", dt.date(2026, 1, 22), "Supervisor", "PCT2-2 STAFF", "N", "Contract JMS", None),
    ("10009", "YOGA PERMANA HUTABARAT", dt.date(2026, 6, 9), "Supervisor", L1, "N", "Contract JMS", None),
    ("10010", "MAYA KARTIKA DEWI", dt.date(2009, 9, 28), "Ass. Supervisor", "PCT2-2 STAFF", "N", "Permanent", None),
]

# ----------------------------------------------------------------------------
# Bank nama karangan (token nama Indonesia yang umum)
# ----------------------------------------------------------------------------
MALE_FIRST = """ADITYA AGUNG AGUS AHMAD ALDI ANDI ANDRE ARDIANSYAH ARIF BAGAS BAYU BUDI CANDRA
DANU DAVID DEDI DIMAS DONI EDI EKO FACHRI FAJAR FARHAN FAUZI GALIH GILANG HADI HAFIZ HENDRA
HENDRI IMAM IRFAN ISMAIL IWAN JOKO JULIAN KEVIN LUKMAN MAULANA MIFTAH NANDA NOVAL OKTA PANDU
RAFLI RAHMAT REZA RIDWAN RIKO RIZKY ROBBY SAIFUL SANDI SURYA TEGUH UMAR WAHYU WAWAN YOGA YUDA
ZAKI ZIKRI""".split()
FEMALE_FIRST = """AINUN ALYA AMELIA ANISA ARUM AYU AZIZAH BELLA CINDY DEVI DEWI ELSA ERNI FARAH FITRI
GITA HANI HESTI INTAN JIHAN KARTIKA KHANSA LESTARI LIA LINDA MAYA MELINDA MIRANTI NADIA NANI
NOVITA NURUL OKTAVIA PUTRI RATIH RINA RISKA SALSA SARI SINTA SRI TIARA TRI ULFA VERA WULAN
YULIA YUNITA ZAHRA ZASKIA""".split()
MID_NAMES = """MUHAMMAD NUR ADI DWI TRI EKA PUTRA SURYA BAYU AJI CAHYA FEBRI INDRA RAHMAT AL""".split()
FEMALE_MID = """NUR SITI DWI TRI EKA AYU DEWI RATNA SRI PUTRI INDAH CAHYA""".split()
SURNAMES = """SAPUTRA PRATAMA WIJAYA KUSUMA HIDAYAT SANTOSO NUGROHO LESTARI RAHAYU SETIAWAN PERMANA
MAHENDRA FIRMANSYAH RAMADHAN ANGGRAINI WIBOWO UTAMA PURNAMA SYAHPUTRA MAULIDA KURNIAWAN HAKIM
SURYADI PANGESTU PUSPITA WULANDARI HANDAYANI MARDIANI FEBRIANTI SAFITRI AMALIA HAYATI MAHARANI
NASUTION LUBIS HARAHAP SIREGAR SINAGA SIMANJUNTAK SITUMORANG HUTAGALUNG NAINGGOLAN PANGGABEAN
MARPAUNG SILALAHI TAMBUNAN MANURUNG SIHOMBING SITORUS PULUNGAN DAULAY SIMBOLON HUTABARAT SIAGIAN
PANJAITAN PRASETYO WIDODO HARTONO SUSANTO SUGIANTO RAHMAN ARIFIN SYAHRIAL MULYADI SUPRIYADI
ANGGORO PANGARIBUAN SEMBIRING GINTING TARIGAN SURBAKTI KARO PERANGIN-ANGIN SIREGAR""".split()
SURNAMES = [s for s in dict.fromkeys(SURNAMES) if "-" not in s]


def wchoice(rng, weights):
    """Pilih satu kunci dari dict {kunci: bobot}."""
    return rng.choices(list(weights), weights=list(weights.values()))[0]


class NameMaker:
    """Membuat nama karangan unik (huruf kapital, seperti file asli)."""

    def __init__(self, rng, used=()):
        self.rng = rng
        self.used = set(used)

    def _one(self):
        r = self.rng
        female = r.random() < 0.5
        first = r.choice(FEMALE_FIRST if female else MALE_FIRST)
        mid = r.choice(FEMALE_MID if female else MID_NAMES)
        given = r.choice(FEMALE_FIRST if female else MALE_FIRST)
        last = r.choice(SURNAMES)
        k = wchoice(r, NAME_TOKENS_W)
        if k == 1:
            parts = [first]
        elif k == 2:
            parts = [first, last if r.random() < 0.6 else given]
        elif k == 3:
            parts = [first, mid if r.random() < 0.6 else given, last]
        else:
            parts = [first, mid, given, last]
        name = " ".join(dict.fromkeys(parts))  # buang token kembar
        return name if len(name) <= 32 else None

    def make(self):
        for _ in range(10000):
            name = self._one()
            if name and name not in self.used:
                self.used.add(name)
                return name
        raise RuntimeError("Bank nama habis; kurangi --rows.")


class DocSampler:
    """Tanggal masuk (DOc) berkelompok per tanggal (proses Chinese-restaurant)."""

    def __init__(self, rng):
        self.rng = rng
        self.pools = {}

    def _new_date(self, status, year):
        r = self.rng
        for _ in range(5000):
            month = wchoice(r, MONTH_W_2026) if (status == "Contract JMS" and year == 2026) else r.randint(1, 12)
            d = dt.date(year, month, r.randint(1, calendar.monthrange(year, month)[1]))
            if d <= CUTOFF and r.random() <= WEEKDAY_W[d.weekday()] / max(WEEKDAY_W.values()):
                return d
        raise RuntimeError("Gagal membuat tanggal masuk.")

    def sample(self, status):
        year = wchoice(self.rng, YEAR_W[status])
        pool = self.pools.setdefault((status, year), Counter())
        if not pool or self.rng.random() < 1 / BATCH_SIZE[status]:
            d = self._new_date(status, year)
        else:
            d = self.rng.choices(list(pool), weights=list(pool.values()))[0]
        pool[d] += 1
        return d


def quota_list(weights, total):
    """Daftar sepanjang `total` dengan jumlah tiap kunci sebanding bobot (metode sisa terbesar)."""
    s = sum(weights.values())
    exact = {k: total * w / s for k, w in weights.items()}
    counts = {k: int(v) for k, v in exact.items()}
    for k in sorted(exact, key=lambda k: exact[k] - counts[k], reverse=True)[: total - sum(counts.values())]:
        counts[k] += 1
    return [k for k, c in counts.items() for _ in range(c)]


def random_date(rng, start, end):
    return start + dt.timedelta(days=rng.randint(0, (end - start).days))


def assign_emp_no(rng, rows):
    """Emp No naik mengikuti DOc. Permanen di rentang 6xxxx, kontrak di 7xxxx."""
    bands = {"perm": ([r for r in rows if r["status"] == "Permanent"], 60001, (1, 2, 3, 4, 6)),
             "contract": ([r for r in rows if r["status"] != "Permanent"], 70001, (1, 1, 1, 2, 3))}
    for group, start, steps in bands.values():
        group.sort(key=lambda r: (r["doc"], rng.random()))
        number = start
        for r in group:
            r["emp_no"] = str(number)
            number += rng.choice(steps)


def generate(n_rows, seed):
    if not 60 <= n_rows <= 3000:
        raise SystemExit("--rows harus antara 60 dan 3000.")
    rng = random.Random(seed)
    names = NameMaker(rng, used=[m[1] for m in MANAGEMENT])
    docs = DocSampler(rng)

    # Label supervisor "NAMA (EMPNO)" untuk tiap grup.
    label = {m[7]: f"{m[1]} ({m[0]})" for m in MANAGEMENT if m[7]}
    dh_label = label["DH"]

    # Posisi memakai kuota tetap (bukan sampling bebas) agar posisi langka seperti Leader tetap muncul.
    n_rest = n_rows - len(MANAGEMENT)
    positions = quota_list(POSITION_W, n_rest)
    rng.shuffle(positions)

    rows = []
    for position in positions:
        group = wchoice(rng, GROUP_W)
        if group == "OFFICE":
            position = "Operator"
        sections = SECTION_W[group]
        if position in ("Leader", "Material Handle"):  # hanya di line 2700
            sections = {s: w for s, w in sections.items() if s in LINE_SECTIONS}
            if not sections:
                position, sections = "Sub Leader", SECTION_W[group]
        section = wchoice(rng, sections)
        shift = FORCED_SHIFT.get(section) or wchoice(rng, SHIFT_W[group])
        status = wchoice(rng, STATUS_W[position])
        rows.append({
            "name": names.make(), "doc": docs.sample(status), "position": position,
            "section": section, "supervisor": dh_label if group == "OFFICE" else label[group],
            "shift": shift, "status": status, "remarks": None, "last_day": None, "transfer": None,
        })
    assign_emp_no(rng, rows)

    # Baris dengan Remarks (jumlah mengikuti skala data asli: 2 Abscond, 10 End Contract, 1 MTL).
    scale = n_rows / 596
    contract_ops = [r for r in rows if r["position"] == "Operator" and r["status"] != "Permanent"]
    abscond_pool = [r for r in contract_ops if r["status"] == "Contract JMS" and r["doc"] <= dt.date(2026, 10, 15)
                    and r["doc"].year == 2026]
    for r in rng.sample(abscond_pool, min(len(abscond_pool), max(1, round(2 * scale)))):
        r["remarks"] = "Abscond"
        r["last_day"] = random_date(rng, max(r["doc"] + dt.timedelta(days=14), dt.date(2026, 11, 1)),
                                    dt.date(2026, 11, 30))
    end_pool = [r for r in contract_ops if r["doc"].year <= 2025 and not r["remarks"]]
    for r in rng.sample(end_pool, min(len(end_pool), max(1, round(10 * scale)))):
        r["remarks"] = "End Contract opr"
    mtl_pool = [r for r in rows if r["position"] == "Sub Leader" and r["status"] == "Permanent"]
    if mtl_pool:
        r = rng.choice(mtl_pool)
        r["remarks"] = "MTL"
        r["transfer"] = random_date(rng, dt.date(2026, 9, 1), dt.date(2026, 9, 30))

    # Gabungkan dengan manajemen. Atasan semua manajemen adalah Division Head.
    for emp_no, name, doc, position, section, shift, status, key in MANAGEMENT:
        rows.append({"emp_no": emp_no, "name": name, "doc": doc, "position": position, "section": section,
                     "supervisor": dh_label, "shift": shift, "status": status,
                     "remarks": None, "last_day": None, "transfer": None})

    # Urutan seperti file asli: baris biasa menurut Emp No, lalu Abscond, End Contract, MTL.
    order = {None: 0, "Abscond": 1, "End Contract opr": 2, "MTL": 3}
    rows.sort(key=lambda r: (order[r["remarks"]], int(r["emp_no"])))
    return rows


def write_xlsx(rows, path):
    wb = Workbook()
    ws = wb.active
    ws.title = "MP"
    font = Font(name="Cambria", size=10)
    ws.append(HEADERS)
    for c in ws[1]:
        c.font = font
        c.alignment = Alignment(horizontal="center")
    for r in rows:
        ws.append([r["emp_no"], r["name"], r["doc"], r["position"], r["section"], r["supervisor"],
                   r["shift"], r["status"], r["remarks"], r["last_day"], r["transfer"]])
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.font = font
        for idx in (2, 9, 10):  # DOc, Last day, Transfer date (indeks nol: kolom C, J, K)
            row[idx].number_format = "d-mmm-yy"
            row[idx].alignment = Alignment(horizontal="right")
    for letter, width in zip("ABCDEFGHIJK", COL_WIDTHS):
        ws.column_dimensions[letter].width = width
    wb.save(path)


def main():
    ap = argparse.ArgumentParser(description="Buat data dummy MP Loading.")
    ap.add_argument("--rows", type=int, default=596, help="jumlah baris data (default 596, sama dengan file asli)")
    ap.add_argument("--seed", type=int, default=2046, help="seed acak agar hasil bisa diulang")
    ap.add_argument("--out", default="MP_Loading_Dummy.xlsx", help="nama file keluaran")
    args = ap.parse_args()

    rows = generate(args.rows, args.seed)
    assert len({r["emp_no"] for r in rows}) == len(rows), "Emp No tidak unik"
    assert len({r["name"] for r in rows}) == len(rows), "Nama tidak unik"
    write_xlsx(rows, args.out)

    print(f"{len(rows)} baris ditulis ke {args.out} (seed={args.seed})")
    for col, title in (("position", "Position"), ("status", "Status"), ("shift", "Shift"), ("section", "Section")):
        print(f"\n{title}:")
        for k, v in Counter(r[col] for r in rows).most_common():
            print(f"  {k:<22}{v:>5}")


if __name__ == "__main__":
    main()
