"""Pembaca file Manpower Loading (.xlsx) per lini, shift, proses, dan slot.

Struktur file yang didukung (sesuai file loading Haemo):
- Sheet line: `LN#1(A3X2)`, `LINE#3 (A3x2)`, ... -> lini "Line <n>", shift dari nama sheet (`A(3X2)`).
  Kolom slot: "LINE A" dan "LINE B", masing-masing EMP. NO / NAME / DOJ.
- Sheet WIP: `WIP A(3X2)`, `WIP (5X2)` -> lini "WIP". Satu sheet bisa berisi beberapa blok bertumpuk;
  shift diambil dari judul blok ("... SHIFT B (3 X 2)" -> `B(3X2)`, "NORMAL SHIFT" -> `N`).
- Sel PROCESS yang di-merge menandai beberapa slot untuk satu proses.
- Baris jabatan (Leader, Supervisor, Material Handle, ...) ikut dibaca; `cocokkan_proses` mengembalikan
  None untuk baris itu karena bukan proses training.
Sheet lain (MP, OFFICE, daftar Out Manpower) dilewati.
"""
import re

LINE_SHEET_RE = re.compile(r"^(?:LN|LINE)\s*#?\s*(\d+)\s*\(?\s*([ABC])\s*3\s*X\s*2", re.I)
BLOK_RE = re.compile(r"SHIFT\s+([ABC])\s*\(\s*(\d)\s*X\s*(\d)\s*\)", re.I)

# label proses di file -> nama proses di master (training/seed_data/master_proses.csv)
ALIAS_PROSES = {
    "vacuum mc": "Vacuum MC (Stasiun #1-#6)",
    "ass tube cap double": "Ass. Tube Cap Double",
    "ass tube cap single": "Ass. Tube Cap Single",
    "omo": "OMO",
    "jms pack": "JMS Pack",
    "packing boy": "Packing Boy",
    "auto dpm machine": "Auto DPM Machine",
    "manual dpm": "Manual DPM",
    "sorting blood": "Sorting Blood",
    "auto pump tube mc": "Auto Pump Tube MC (#1-#2)",
    "capping b": "Capping B (Assy. Bowl w/Cover)",
    "auto sp needle": "Auto SP & Needle",
    "logistic": "Logistic",
    "assembly sp": "Assembly SP",
    "assembly pump stopper": "Assembly Pump Stopper",
    "assembly needle": "Assembly Needle",
    "assembly chamber": "Assembly Chamber",
    "assembly dpm": "Assembly DPM",
    "1 st inspection": "1st Inspection",
    "1st inspection": "1st Inspection",
    "2nd inspection": "2nd Inspection",
    "coiling": "Coiling",
    "sealing": "Sealing",
    "final inspection": "Final Inspection",
    "packing": "Packing",
    "vacuum chamber": "Vacuum Chamber",
    "rolling blood filter": "Rolling Blood Filter",
    "inspect 1st station": "Inspect 1st Station",
    "inspect 2st station": "Inspect 2nd Station",
    "inspect 2nd station": "Inspect 2nd Station",
}


def _norm(teks):
    teks = re.sub(r"#\s*\d+", " ", str(teks or "").lower())  # nomor stasiun mesin: "Vacuum MC # 6"
    teks = re.sub(r"[^a-z0-9 ]+", " ", teks)
    return re.sub(r"\s+", " ", teks).strip()


def cocokkan_proses(label, lini_nama=""):
    """Label proses di file -> nama proses master, atau None (jabatan / tidak dikenal)."""
    kunci = _norm(label)
    if kunci == "inspection":
        return "Inspection (WIP)"
    for alias in sorted(ALIAS_PROSES, key=len, reverse=True):  # alias terpanjang dulu
        if kunci == alias or (alias == "vacuum mc" and kunci.startswith(alias)) or \
                (alias == "auto pump tube mc" and kunci.startswith(alias)):
            return ALIAS_PROSES[alias]
    return None


def _emp_no(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    return s if re.fullmatch(r"[A-Za-z0-9\-]{3,30}", s) and any(c.isdigit() for c in s) else ""


def _label_rows(ws):
    """baris -> teks proses dari kolom B, termasuk baris di dalam sel yang di-merge."""
    label = {}
    for rng in ws.merged_cells.ranges:
        if rng.min_col <= 2 <= rng.max_col and rng.min_col == 2:
            top = ws.cell(rng.min_row, 2).value
            for r in range(rng.min_row, rng.max_row + 1):
                label[r] = top
    return label


def parse_sheet(ws, lini, shift_default=None):
    rows = []
    merged = _label_rows(ws)
    shift = shift_default
    emp_cols = {}  # kolom EMP. NO -> nama posisi
    posisi_baris = {}
    last_label = ""
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row):
        r = row[0].row
        first = row[0].value
        if isinstance(first, str) and "LOADING" in first.upper():  # judul blok WIP
            m = BLOK_RE.search(first)
            shift = f"{m.group(1).upper()}({m.group(2)}X{m.group(3)})" if m else ("N" if "NORMAL" in first.upper() else shift)
            emp_cols, last_label = {}, ""
            continue
        texts = {c.column: str(c.value).strip().upper() for c in row if isinstance(c.value, str)}
        if any(t in ("LINE A", "LINE B", "WIP PROCESS ASSEMBLY") for t in texts.values()):
            posisi_baris = {col: ("" if t == "WIP PROCESS ASSEMBLY" else t.title()) for col, t in texts.items()
                            if t in ("LINE A", "LINE B", "WIP PROCESS ASSEMBLY")}
            continue
        if any(t.startswith("EMP") for t in texts.values()):
            cols = sorted(col for col, t in texts.items() if t.startswith("EMP"))
            starts = sorted(posisi_baris)
            emp_cols = {}
            for col in cols:  # posisi = judul grup terdekat di kiri kolom EMP. NO
                owner = max((s for s in starts if s <= col), default=None)
                emp_cols[col] = posisi_baris.get(owner, "")
            continue
        if not emp_cols or not shift or not isinstance(first, (int, float)) or isinstance(first, bool):
            continue
        label = merged.get(r, ws.cell(r, 2).value)
        label = (str(label).strip() if label else "") or last_label
        if not label:
            continue
        last_label = label
        for col, posisi in emp_cols.items():
            rows.append({"lini": lini, "shift": shift, "posisi": posisi, "urutan": int(first),
                         "label": " ".join(label.split()), "emp_no": _emp_no(ws.cell(r, col).value)})
    return rows


def parse_loading_xlsx(path):
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True)
    rows = []
    for ws in wb.worksheets:
        name = ws.title.strip()
        m = LINE_SHEET_RE.match(name)
        if m:
            rows += parse_sheet(ws, f"Line {m.group(1)}", f"{m.group(2).upper()}(3X2)")
        elif name.upper().startswith("WIP"):
            rows += parse_sheet(ws, "WIP")
    return rows


def baca_loading(path):
    """File loading: .xlsx (format asli) atau .csv (kolom lini, shift, posisi, urutan, label, emp_no)."""
    from pathlib import Path
    if Path(path).suffix.lower() == ".xlsx":
        return parse_loading_xlsx(path)
    import csv
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{**r, "urutan": int(r["urutan"])} for r in csv.DictReader(f)]


def simpan_loading(rows):
    """Ganti seluruh isi Manpower Loading dengan `rows`. Lini/shift yang belum ada dibuat, proses dicocokkan
    ke master, dan Emp No dihubungkan ke Manpower Data. Return ringkasan jumlah."""
    from master.models import Lini, Proses, Shift

    from .models import Manpower, Penempatan

    Penempatan.objects.all().delete()
    lini = {}
    shift = {}
    proses = {p.nama: p for p in Proses.objects.all()}
    manpower = {m.employee_number: m for m in Manpower.objects.all()}
    objs = []
    for r in rows:
        if r["lini"] not in lini:
            lini[r["lini"]] = Lini.objects.get_or_create(nama=r["lini"], defaults={"lokasi": "Haemo (2700)"})[0]
        if r["shift"] not in shift:
            shift[r["shift"]] = Shift.objects.get_or_create(kode=r["shift"], defaults={"nama": f"Shift {r['shift']}"})[0]
        emp = (r.get("emp_no") or "").strip()
        mp = manpower.get(emp)
        objs.append(Penempatan(
            lini=lini[r["lini"]], shift=shift[r["shift"]], posisi=r.get("posisi") or "", urutan=int(r["urutan"]),
            label=r["label"][:80], proses=proses.get(cocokkan_proses(r["label"])), manpower=mp,
            emp_no_tercatat="" if mp else emp))
    Penempatan.objects.bulk_create(objs)
    return {"slot": len(objs), "terisi": sum(1 for o in objs if not o.kosong),
            "tersambung": sum(1 for o in objs if o.manpower), "tidak_dikenal": sum(1 for o in objs if o.emp_no_tercatat)}
