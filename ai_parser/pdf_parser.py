"""Parser dokumen recruitment PDF (digital) untuk Manpower.

PDF digital dibaca dengan pypdf: satu baris tabel = satu karyawan. Baris dikenali dari pola
`[No] <Emp No> <Nama> [Gender] <Kode / Section> <Shift> <Position> <Status> <Replacement>`.
Hasilnya diteruskan ke `build_result` yang sama dengan jalur Word, sehingga filter 2700 / Haemo,
validasi, dan duplikasi memakai aturan deterministik yang sama.

PDF hasil scan (gambar) dibaca dengan OCR (ai_parser/ocr.py) bila dependensinya terpasang. Hasil OCR
selalu diberi peringatan agar pengguna memeriksa ejaan nama dan Emp No. pada preview.

Bila urutan kolom tabel tidak sesuai pola baris standar, header dipetakan oleh model scikit-learn
(ai_parser/ml/header_model.py) sebagai fallback. Tidak ada pemanggilan API pihak ketiga.
"""
from __future__ import annotations

import logging
import re

from pypdf import PdfReader

from .ml.header_model import map_headers
from .ocr import MAX_OCR_PAGES, ocr_pdf, ocr_tersedia
from .word_parser import REQUIRED_HEADERS, build_result, clean, extract_join_date_from_text

logger = logging.getLogger(__name__)

MAX_PAGES = 50
MIN_CHARS_PER_PAGE = 80  # di bawah ini dianggap hasil scan dan dibaca dengan OCR
HEADER_SPLIT_RE = re.compile(r"\s{2,}|\t")
GENDER = r"(?:Male|Female|Pria|Wanita|Laki-laki|Perempuan)"
# Sect/Dept: kode angka + pemisah + nama satu kata, mis. "2700 / Haemo", "1340 / Tech4"
DEPT_TOKEN = r"\d{3,5}\s*[/\-–—:|]\s*[A-Za-z][A-Za-z0-9]*"
# Kolom No bersifat opsional: OCR sering tidak membaca nomor urut yang pendek.
ROW_START_RE = re.compile(r"^\s*(?:\d{1,4}\s+)?[A-Za-z]{0,3}\d{4,8}\s+\S")
ROW_RE = re.compile(
    rf"^\s*(?:(?P<no>\d{{1,4}})\s+)?(?P<emp>[A-Za-z]{{0,3}}\d{{4,8}})\s+(?P<name>.+?)\s+"
    rf"(?:(?P<gender>{GENDER})\s+)?(?P<dept>{DEPT_TOKEN})\s*(?P<rest>.*)$",
    re.I,
)
SHIFT_RE = re.compile(r"^(Normal|Non-?\s?shift|[A-C]|\d+\s?x\s?\d+)\b\s*", re.I)
STATUS_RE = re.compile(r"\b(Contract|Permanent|Kontrak|Tetap|Probation|Trainee|Outsourcing|Magang)\b", re.I)


def _split_rest(rest: str):
    """'Normal Operator Contract Additional' -> (shift, position, status, remarks)."""
    rest = clean(rest)
    shift = position = status = remarks = ""
    match = SHIFT_RE.match(rest)
    if match:
        shift, rest = clean(match.group(1)), rest[match.end():]
    match = STATUS_RE.search(rest)
    if match:
        position, status, remarks = clean(rest[:match.start()]), match.group(1), clean(rest[match.end():])
    else:
        position = clean(rest)
    return shift, position, status, remarks


def _logical_rows(lines: list[str]) -> list[str]:
    """Gabungkan baris tabel yang terpotong ke baris berikutnya (mis. nama panjang)."""
    rows: list[str] = []
    current = None
    for line in lines:
        if ROW_START_RE.match(line):
            if current is not None:
                rows.append(current)
            current = line.strip()
        elif current is not None and not re.search(DEPT_TOKEN, current):
            current += " " + line.strip()  # lanjutan baris yang belum memuat Sect/Dept
        else:
            if current is not None:
                rows.append(current)
                current = None
    if current is not None:
        rows.append(current)
    return rows


def _baca_bytes(file) -> bytes:
    if hasattr(file, "seek"):
        file.seek(0)
    data = file.read()
    if hasattr(file, "seek"):
        file.seek(0)
    return data


def baca_pdf_teks(file) -> tuple[str, str, dict]:
    """Ambil teks PDF. Mengembalikan (teks, sumber, info): sumber 'digital' atau 'ocr'."""
    try:
        reader = PdfReader(file)
        if reader.is_encrypted:
            raise ValueError("PDF dilindungi kata sandi. Buka proteksinya lalu unggah ulang.")
        if len(reader.pages) > MAX_PAGES:
            raise ValueError(f"PDF terlalu panjang (maks. {MAX_PAGES} halaman).")
        jumlah_halaman = len(reader.pages)
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    except ValueError:
        raise
    except Exception as exc:  # PdfReadError, EOFError, dll.
        logger.warning("PDF tidak dapat dibaca: %s: %s", type(exc).__name__, exc)
        raise ValueError("File PDF rusak atau tidak dapat dibaca.") from exc

    if len(text.strip()) >= MIN_CHARS_PER_PAGE * max(jumlah_halaman, 1):
        return text, "digital", {}

    if not ocr_tersedia():
        raise ValueError(
            "PDF tidak berisi teks (hasil scan). Pasang dukungan OCR dengan "
            "`pip install -r requirements-ocr.txt`, atau gunakan PDF digital / dokumen Word (.docx)."
        )
    try:
        text, info = ocr_pdf(_baca_bytes(file), max_pages=MAX_OCR_PAGES)
    except Exception as exc:  # model OCR gagal dimuat atau dokumen tidak dapat dirender
        logger.exception("OCR gagal")
        raise ValueError("PDF hasil scan tidak dapat dibaca dengan OCR. Gunakan PDF digital atau dokumen Word.") from exc
    if not text.strip():
        raise ValueError("OCR tidak menemukan teks pada PDF. Pastikan scan cukup jelas.")
    return text, "ocr", info


def extract_pdf_text(file) -> str:
    """Kompatibilitas: hanya teks. Lihat baca_pdf_teks untuk sumber dan info OCR."""
    text, _sumber, _info = baca_pdf_teks(file)
    return text


def _cells(line: str) -> list[str]:
    return [clean(c) for c in HEADER_SPLIT_RE.split(line.strip()) if clean(c)]


def _baris_standar(lines: list[str]) -> list[dict]:
    raw_rows = []
    for urutan, line in enumerate(_logical_rows(lines), start=1):
        match = ROW_RE.match(clean(line))
        if not match:
            logger.info("Baris PDF tidak dikenali dan dilewati: %.80s", line)
            continue
        shift, position, status, remarks = _split_rest(match.group("rest"))
        raw_rows.append({
            "employee_number": match.group("emp"),
            "employee_name": clean(match.group("name")),
            "gender": clean(match.group("gender") or ""),
            "department": clean(match.group("dept")),
            "shift": shift, "position": position, "status": status, "remarks": remarks,
            "source_row": int(match.group("no")) if match.group("no") else urutan,
        })
    return raw_rows


def _baris_dengan_model_header(lines: list[str]) -> list[dict]:
    """Fallback: cari baris header yang dipetakan model ML, lalu baca baris di bawahnya sesuai pemetaan."""
    for idx, line in enumerate(lines):
        header = _cells(line)
        if len(header) < 3:
            continue
        mapping = map_headers(header)
        if not REQUIRED_HEADERS <= set(mapping.values()):
            continue
        raw_rows = []
        for nomor, body in enumerate(lines[idx + 1:], start=1):
            parts = _cells(body)
            if len(parts) != len(header):
                continue
            rec = {field: parts[i] for i, field in mapping.items()}
            if not rec.get("employee_number") or not rec.get("employee_name"):
                continue
            raw_rows.append({
                "employee_number": rec.get("employee_number", ""),
                "employee_name": rec.get("employee_name", ""),
                "gender": rec.get("gender", ""),
                "department": rec.get("department", ""),
                "shift": rec.get("shift", ""),
                "position": rec.get("position", ""),
                "status": rec.get("status", ""),
                "remarks": rec.get("remarks", ""),
                "source_row": nomor,
            })
        if raw_rows:
            return raw_rows
    return []


def parse_pdf(file) -> dict:
    text, sumber, _info = baca_pdf_teks(file)
    lines = text.splitlines()
    raw_rows = _baris_standar(lines)
    header_source = "aturan"
    if not raw_rows:
        raw_rows = _baris_dengan_model_header(lines)
        header_source = "AI" if raw_rows else "aturan"
    if not raw_rows:
        raise ValueError(
            "Baris karyawan tidak ditemukan pada PDF. Pastikan tabel berisi No, Emp. No, nama, dan Sect/Dept "
            "dalam satu baris, atau gunakan dokumen Word (.docx)."
        )
    warnings = []
    if sumber == "ocr":
        warnings.append("Dokumen dibaca lewat OCR (hasil scan). Periksa ejaan nama dan Emp No. pada preview.")
    if header_source == "AI":
        warnings.append("Urutan kolom PDF tidak standar; header dikenali oleh model ML. Periksa kolom pada preview.")
    return build_result(raw_rows, extract_join_date_from_text(text), header_source, warnings)
