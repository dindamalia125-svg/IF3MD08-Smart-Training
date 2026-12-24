"""Modul parsing manpower (UC-07).

Teks dari HR dipisah menjadi Nama, Emp No., dan Kode Shift dengan parser berbasis aturan (regex),
tanpa layanan AI pihak ketiga. Hasil selalu berupa REKOMENDASI yang dapat diperbaiki Trainer sebelum disimpan.
"""
import re

EMP_NO_RE = re.compile(r"\b([A-Za-z]{1,4}-?\d{2,6})\b")
SPLIT_RE = re.compile(r"\s*(?:[-–—,;|\t]|\s{2,})\s*")
MAX_CHARS = 20000

def _rule_based(text, shift_codes):
    rows = []
    for raw in text.splitlines():
        line = raw.strip().strip("•*").strip()
        line = re.sub(r"^\d+[.)]\s+", "", line)  # buang penomoran "1. "
        if not line or line == "...":
            continue
        emp_no = nama = shift = ""
        m = EMP_NO_RE.search(line)
        if m:
            emp_no = m.group(1).upper()
        parts = [p.strip() for p in SPLIT_RE.split(line) if p.strip()]
        for p in parts:
            if p.upper() == emp_no:
                continue
            if p.upper() in shift_codes or p in shift_codes:
                shift = next((c for c in shift_codes if c.upper() == p.upper()), p)
            elif not nama and re.search(r"[A-Za-z]", p) and "?" not in p:
                nama = p
        rows.append({"nama": nama, "emp_no": emp_no, "shift": shift, "raw": raw.strip()})
    return rows


def parse_manpower(text, shift_codes):
    """Kembalikan list baris {nama, emp_no, shift, raw, sumber}."""
    rows = _rule_based(text, list(shift_codes))
    for r in rows:
        r["sumber"] = "aturan"
    return rows
