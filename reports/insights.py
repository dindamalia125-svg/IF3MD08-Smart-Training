"""Ringkasan insight otomatis (Fase 4).

Angka dihitung dari data di basis data, lalu dirangkai menjadi kalimat dengan template tetap.
Tidak ada pemanggilan layanan AI eksternal: setiap kalimat bisa ditelusuri ke angka di kolom "angka".
"""
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Sum
from django.utils import timezone

from training.ml import collect_active_risks
from training.models import Capaian, Trainee

MIN_BARIS_PROSES = 5  # di bawah ini, capaian proses dianggap terlalu sedikit untuk dibandingkan
MIN_BARIS_LINI = 20  # di bawah ini, angka reject lini dianggap belum stabil

CATATAN = "Ringkasan dibuat otomatis dari angka data pada periode ini, tanpa layanan AI eksternal."


def _fmt_angka(n) -> str:
    return f"{int(n):,}".replace(",", ".")


def _fmt_persen(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def _total(start, end) -> dict:
    a = Capaian.objects.filter(aktif=True, tanggal__range=(start, end)).aggregate(
        output=Sum("output"), reject=Sum("reject"), baris=Count("id"))
    return {"output": a["output"] or 0, "reject": a["reject"] or 0, "baris": a["baris"] or 0}


def periode_sebelumnya(start, end):
    """Periode pembanding dengan panjang yang sama, tepat sebelum periode utama."""
    panjang = (end - start).days + 1
    akhir = start - timedelta(days=1)
    return akhir - timedelta(days=panjang - 1), akhir


def _proses_terendah(caps) -> dict | None:
    """Proses dengan capaian rata-rata terendah terhadap target harian."""
    kandidat = []
    per = caps.order_by().values("proses_id", "proses__nama", "proses__target_harian").annotate(
        output=Sum("output"), baris=Count("id"))
    for r in per:
        if r["baris"] < MIN_BARIS_PROSES or not r["proses__target_harian"]:
            continue
        pct = r["output"] / (r["proses__target_harian"] * r["baris"]) * 100
        kandidat.append({"nama": r["proses__nama"], "pct": round(pct, 1), "baris": r["baris"]})
    return min(kandidat, key=lambda k: k["pct"]) if kandidat else None


def _lini_reject_tertinggi(caps) -> dict | None:
    """Lini penempatan dengan tingkat reject tertinggi (berdasarkan lini trainee saat ini)."""
    kandidat = []
    per = caps.order_by().filter(trainee__lini__isnull=False).values("trainee__lini__nama").annotate(
        output=Sum("output"), reject=Sum("reject"), baris=Count("id"))
    for r in per:
        if r["baris"] < MIN_BARIS_LINI or (r["output"] + r["reject"]) == 0:
            continue
        rr = r["reject"] / (r["output"] + r["reject"]) * 100
        kandidat.append({"nama": r["trainee__lini__nama"], "reject_pct": round(rr, 1), "baris": r["baris"]})
    return max(kandidat, key=lambda k: k["reject_pct"]) if kandidat else None


def _narasi(d: dict) -> list[str]:
    if d["periode_baris"] == 0:
        return ["Belum ada capaian pada periode ini, sehingga belum ada insight yang bisa dihitung."]

    kalimat = []
    now, prev = d["total"], d["sebelumnya"]
    if d["perubahan_output_pct"] is None:
        kalimat.append(f"Output periode ini {_fmt_angka(now['output'])} unit; belum ada data pembanding dari periode sebelumnya.")
    else:
        arah = "naik" if d["perubahan_output_pct"] >= 0 else "turun"
        kalimat.append(
            f"Output periode ini {_fmt_angka(now['output'])} unit, {arah} {_fmt_persen(abs(d['perubahan_output_pct']))}% "
            f"dibanding periode sebelumnya ({_fmt_angka(prev['output'])} unit)."
        )

    if d["reject_pct"] is not None:
        kalimat.append(f"Tingkat reject periode ini {_fmt_persen(d['reject_pct'])}% dari total output dan reject.")

    if d["lini_reject_tertinggi"]:
        l = d["lini_reject_tertinggi"]
        kalimat.append(
            f"Lini dengan reject tertinggi adalah {l['nama']} ({_fmt_persen(l['reject_pct'])}% dari {_fmt_angka(l['baris'])} baris capaian)."
        )

    if d["proses_terendah"]:
        p = d["proses_terendah"]
        kalimat.append(
            f"Proses dengan capaian terendah terhadap target adalah {p['nama']} ({_fmt_persen(p['pct'])}% dari target)."
        )

    risiko = d["risiko"]
    if risiko["tinggi"] or risiko["sedang"]:
        kalimat.append(
            f"Saat ini {risiko['tinggi']} trainee terdeteksi berisiko tinggi dan {risiko['sedang']} berisiko sedang; "
            "daftarnya ada di dashboard Trainer."
        )
    else:
        kalimat.append("Saat ini tidak ada trainee yang terdeteksi berisiko tinggi atau sedang.")

    if d["kontrak_dekat"]:
        kalimat.append(f"{_fmt_angka(d['kontrak_dekat'])} kontrak trainee berakhir dalam {d['hari_kontrak']} hari ke depan.")

    return kalimat[:5]


def hitung_insight(start, end, hari_ini=None) -> dict:
    """Hitung angka periode, pembanding, dan narasi untuk rentang tanggal [start, end]."""
    hari_ini = hari_ini or timezone.localdate()
    caps = Capaian.objects.filter(aktif=True, tanggal__range=(start, end))
    now = _total(start, end)
    prev = _total(*periode_sebelumnya(start, end))

    perubahan = None
    if prev["output"]:
        perubahan = (now["output"] - prev["output"]) / prev["output"] * 100
    reject_pct = None
    if now["output"] + now["reject"]:
        reject_pct = now["reject"] / (now["output"] + now["reject"]) * 100

    risiko = collect_active_risks()
    tinggi = sum(1 for r in risiko if r["level"] == "tinggi")
    batas = hari_ini + timedelta(days=settings.CONTRACT_WARNING_DAYS)
    kontrak_dekat = Trainee.objects.filter(aktif=True, kontrak_berakhir__range=(hari_ini, batas)).count()

    d = {
        "periode_baris": now["baris"],
        "total": now,
        "sebelumnya": prev,
        "perubahan_output_pct": None if perubahan is None else round(perubahan, 1),
        "reject_pct": None if reject_pct is None else round(reject_pct, 1),
        "proses_terendah": _proses_terendah(caps),
        "lini_reject_tertinggi": _lini_reject_tertinggi(caps),
        "risiko": {"tinggi": tinggi, "sedang": len(risiko) - tinggi},
        "kontrak_dekat": kontrak_dekat,
        "hari_kontrak": settings.CONTRACT_WARNING_DAYS,
    }
    d["narasi"] = _narasi(d)
    d["catatan"] = CATATAN
    return d
