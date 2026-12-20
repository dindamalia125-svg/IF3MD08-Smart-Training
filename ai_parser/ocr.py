"""OCR untuk PDF hasil scan (opsional).

Memakai pypdfium2 untuk merender halaman dan RapidOCR (ONNX, berjalan lewat pip tanpa instalasi
Tesseract) untuk membaca teks. Dependensi dimuat secara lazy: bila belum terpasang, jalur ini
nonaktif dan pengguna mendapat pesan yang menjelaskan cara memasangnya (lihat requirements-ocr.txt).
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

MAX_OCR_PAGES = 15
RENDER_SCALE = 3.0  # sekitar 216 dpi; skala 2 melewatkan baris pada uji scan A4
GAP_FACTOR = 1.2  # jarak horizontal lebih dari 1,2 tinggi huruf dianggap batas kolom

_engine = None


def ocr_tersedia() -> bool:
    """True bila pypdfium2 dan rapidocr-onnxruntime sudah terpasang."""
    try:
        import pypdfium2  # noqa: F401
        import rapidocr_onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


def _get_engine():
    global _engine
    if _engine is None:
        from rapidocr_onnxruntime import RapidOCR

        _engine = RapidOCR()
    return _engine


def baris_dari_kotak(hasil) -> list[str]:
    """Gabungkan kotak teks OCR menjadi baris. Jarak besar antar-kotak dibaca sebagai pemisah kolom (dua spasi)."""
    items = []
    for box, text, _score in hasil:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        items.append({
            "x0": min(xs), "x1": max(xs),
            "yc": (min(ys) + max(ys)) / 2, "h": (max(ys) - min(ys)) or 1.0,
            "text": str(text).strip(),
        })
    if not items:
        return []
    tinggi = sorted(i["h"] for i in items)[len(items) // 2]
    items.sort(key=lambda i: i["yc"])

    grup: list[list[dict]] = [[items[0]]]
    for it in items[1:]:
        acuan = sum(g["yc"] for g in grup[-1]) / len(grup[-1])
        if abs(it["yc"] - acuan) <= 0.6 * tinggi:
            grup[-1].append(it)
        else:
            grup.append([it])

    lines = []
    for baris in grup:
        baris.sort(key=lambda i: i["x0"])
        text = baris[0]["text"]
        for prev, cur in zip(baris, baris[1:]):
            pemisah = "  " if cur["x0"] - prev["x1"] > GAP_FACTOR * tinggi else " "
            text += pemisah + cur["text"]
        if text.strip():
            lines.append(text)
    return lines


def ocr_pdf(data: bytes, max_pages: int = MAX_OCR_PAGES) -> tuple[str, dict]:
    """Jalankan OCR pada hingga max_pages halaman. Mengembalikan (teks, info)."""
    import numpy as np
    import pypdfium2 as pdfium

    engine = _get_engine()
    pdf = pdfium.PdfDocument(data)
    lines: list[str] = []
    skor: list[float] = []
    halaman = 0
    try:
        halaman = min(len(pdf), max_pages)
        for i in range(halaman):
            page = pdf[i]
            try:
                img = page.render(scale=RENDER_SCALE).to_pil().convert("RGB")
            finally:
                page.close()
            arr = np.array(img)[:, :, ::-1]  # RGB -> BGR
            result, _elapsed = engine(arr)
            if not result:
                continue
            lines.extend(baris_dari_kotak(result))
            skor.extend(float(r[2]) for r in result)
    finally:
        pdf.close()
    info = {
        "halaman": halaman,
        "baris": len(lines),
        "skor_rata": round(sum(skor) / len(skor), 3) if skor else 0.0,
    }
    logger.info("OCR selesai: %s", info)
    return "\n".join(lines), info
