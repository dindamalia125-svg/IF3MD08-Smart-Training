"""Generator data training sintetis (capaian harian) untuk melatih dan menguji model AI.

Data dibangkitkan dari Manpower Data, Manpower Loading, dan master proses, dengan pola yang meniru
training log asli (mis. Coiling: output 5% -> 40% target dalam 3 minggu, reject 24,5% -> 1%):

- Setiap operator punya kemampuan laten (`skill`) dan kecocokan per kategori proses (Assembly,
  Operator Mesin, Inspection, ...). Nilai inilah yang nanti harus "ditebak" model rekomendasi.
- Kurva belajar eksponensial: output = target x (awal + (plateau - awal) x (1 - e^(-k t))), dengan
  t = hari hadir ke-t. k diatur agar target tercapai sekitar `estimasi_hari_capai_target / skill` hari.
- Reject turun eksponensial dari 8-25% menuju sekitar batas reject proses.
- Hari kerja Senin-Jumat; tiap orang punya peluang tidak hadir (hari itu tidak ada capaian).
- Lulus (QUALIFIED) mengikuti aturan form training log: rata-rata output pada jendela kualifikasi
  terakhir (2 hari untuk training <= 2 minggu, 5 hari untuk lainnya) >= target.
- Riwayat: operator lama punya 0-3 proses sebelumnya (semua lulus); karyawan baru masih training di
  proses penempatannya, sebagian gagal di proses pertama lalu dipindah. Karyawan Abscond berhenti
  mendadak setelah beberapa hari mangkir.
- Sebagian kecil capaian disisipi salah input (x10, hilang satu digit, tukar digit, salin hari
  sebelumnya) dan dicatat di file label, untuk menguji model deteksi anomali.

Semua acak memakai `random.Random(seed)`, jadi hasil sama untuk seed dan tanggal yang sama.
"""
import csv
import math
import random
from datetime import date, timedelta
from pathlib import Path

SEED_DATA = Path(__file__).resolve().parent / "seed_data" / "master_proses.csv"
KELUAR = ("abscond", "end contract", "mtl")
JENIS_ANOMALI = ("kali_10", "hilang_digit", "tukar_digit", "salin_kemarin")


def parameter_proses(proses_qs):
    """Kode proses -> parameter simulasi. Kolom tambahan dibaca dari master_proses.csv bila ada."""
    extra = {}
    if SEED_DATA.exists():
        with open(SEED_DATA, newline="", encoding="utf-8-sig") as f:
            extra = {r["kode_proses"]: r for r in csv.DictReader(f)}
    hasil = {}
    for p in proses_qs:
        e = extra.get(p.kode, {})
        durasi = p.durasi_maks_hari
        hasil[p.kode] = {
            "proses": p, "target": p.target_harian, "durasi": durasi,
            "kategori": e.get("kategori") or "Assembly",
            "area": e.get("area") or "Line",
            "estimasi": float(e.get("estimasi_hari_capai_target") or max(3, durasi * 0.35)),
            "jendela": int(e.get("jendela_kualifikasi_hari") or (2 if durasi <= 14 else 5)),
            "max_reject": float(e.get("max_reject_rate_persen") or 2.0) / 100,
        }
    return hasil


def hari_kerja(mulai, sampai):
    d = mulai
    while d <= sampai:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def simulasi(rng, prm, skill, mulai, batas, harus_lulus=False, hadir=0.96, berhenti_setelah=None):
    """Satu periode training. Return (records [(tanggal, output, reject, hari_ke)], tanggal_lulus atau None)."""
    target = prm["target"]
    d_est = max(2.0, prm["estimasi"] / skill)
    k = math.log(20) / d_est
    awal = rng.uniform(0.05, 0.35)
    plateau = min(1.25, max(0.6, rng.gauss(1.05, 0.05) * skill ** 0.8))
    if harus_lulus:
        plateau = max(plateau, 1.04)
    inspeksi = prm["max_reject"] == 0
    r0 = rng.uniform(0.02, 0.05) if inspeksi else rng.uniform(0.08, 0.25)
    r_akhir = 0.002 if inspeksi else max(0.001, prm["max_reject"] * rng.uniform(0.3, 1.1) / skill)
    akhir_durasi = mulai + timedelta(days=prm["durasi"] * (3 if harus_lulus else 1))
    records, t = [], 0
    for d in hari_kerja(mulai, min(batas, akhir_durasi)):
        if rng.random() > hadir:
            continue
        t += 1
        if berhenti_setelah and t > berhenti_setelah:
            break
        frac = awal + (plateau - awal) * (1 - math.exp(-k * t))
        out = max(1, round(target * frac * rng.gauss(1, 0.04)))
        rr = r_akhir + (r0 - r_akhir) * math.exp(-k * 1.2 * t)
        rej = min(out, max(0, round(out * rr * rng.gauss(1, 0.2))))
        records.append((d, out, rej, t))
        jendela = records[-prm["jendela"]:]
        if len(jendela) == prm["jendela"] and sum(r[1] for r in jendela) / len(jendela) >= target:
            return records, d
    return records, None


def kontrak_berakhir(rng, doc, status, today):
    if not doc or "permanent" in (status or "").lower():
        return None
    akhir = doc
    while akhir <= today:
        akhir = date(akhir.year + 1, akhir.month, min(akhir.day, 28))
    return akhir


def bangkitkan(manpower, penempatan, params, today, seed=2026, rasio_anomali=0.008):
    """Bangun rencana data tanpa menyentuh database.

    manpower: list objek Manpower (hanya Operator yang diproses)
    penempatan: dict employee_number -> (kode_proses, lini_id, shift_kode) dari Manpower Loading
    Return dict: trainees, trainings, capaian, anomali, profil."""
    rng = random.Random(seed)
    kemarin = today - timedelta(days=1)
    per_area = {}
    for kode, p in params.items():
        per_area.setdefault(p["area"].split(" ")[0], []).append(kode)
    kategori = sorted({p["kategori"] for p in params.values()})

    trainees, trainings, capaian, anomali, profil = [], [], [], [], []
    for mp in manpower:
        if (mp.position or "").strip().lower() != "operator" or not mp.doc:
            continue
        skill = min(1.6, max(0.55, rng.gauss(1.0, 0.18)))
        cocok = {kat: min(1.4, max(0.7, rng.gauss(1.0, 0.1))) for kat in kategori}
        hadir = min(0.995, max(0.8, rng.gauss(0.96, 0.03)))
        keluar = any(k in (mp.remarks or "").lower() for k in KELUAR)
        kode_now, lini_id, shift_kode = penempatan.get(mp.employee_number, (None, None, None))
        if kode_now not in params:
            area = "WIP" if "WIP" in (mp.position or "") else "Line"
            kode_now = rng.choice(per_area.get(area) or list(params))
        area_now = params[kode_now]["area"].split(" ")[0]
        pilihan = [k for k in per_area.get(area_now, []) if k != kode_now and params[k]["kategori"] != "Pendukung"]
        masa_tahun = (today - mp.doc).days / 365
        n_lalu = 0 if masa_tahun < 0.5 else min(3, int(rng.random() * (1 + masa_tahun / 1.5)))
        riwayat = [(k, True) for k in rng.sample(pilihan, min(n_lalu, len(pilihan)))]
        if masa_tahun < 0.5 and pilihan and rng.random() < 0.15:  # karyawan baru: gagal di proses pertama, dipindah
            riwayat.append((rng.choice(pilihan), False))
        riwayat.append((kode_now, None))

        trainees.append({"mp": mp, "lini_id": lini_id, "shift_kode": shift_kode or mp.shift, "aktif": not keluar,
                         "kontrak": kontrak_berakhir(rng, mp.doc, mp.status, today)})
        profil.append({"emp_no": mp.employee_number, "skill": round(skill, 3), "hadir": round(hadir, 3),
                       **{f"cocok_{k.lower().replace(' ', '_')}": round(v, 3) for k, v in cocok.items()}})
        mulai = mp.doc
        for i, (kode, harus) in enumerate(riwayat):
            prm = params[kode]
            terakhir = i == len(riwayat) - 1
            berhenti = rng.randint(3, 12) if terakhir and "abscond" in (mp.remarks or "").lower() else None
            eff_skill = skill * cocok[prm["kategori"]]
            if harus is False:  # gagal: plateau rendah, berhenti di batas durasi
                eff_skill = min(eff_skill, rng.uniform(0.55, 0.75))
            elif harus is None:  # proses sekarang: yang sudah lama selesai pasti lulus; yang masih berjalan boleh belum
                harus = mulai + timedelta(days=prm["durasi"]) < kemarin and not berhenti
            recs, lulus = simulasi(rng, prm, eff_skill, mulai, kemarin, harus_lulus=bool(harus),
                                   hadir=hadir * (0.85 if berhenti else 1), berhenti_setelah=berhenti)
            if not recs:
                break
            trainings.append({"emp_no": mp.employee_number, "kode": kode, "mulai": recs[0][0], "lulus": lulus,
                              "hari": len(recs), "rata_reject": round(sum(r[2] for r in recs[-5:]) /
                                                                       max(1, sum(r[1] for r in recs[-5:])), 4),
                              "skill_efektif": round(eff_skill, 3), "kategori": prm["kategori"]})
            for d, out, rej, t in recs:
                capaian.append({"emp_no": mp.employee_number, "kode": kode, "tanggal": d, "output": out,
                                "reject": rej, "hari_ke": t, "anomali": ""})
            mulai = (lulus or recs[-1][0]) + timedelta(days=rng.randint(1, 7))
            if mulai > kemarin:
                break

    # sisipkan salah input berlabel
    kandidat = [i for i, c in enumerate(capaian) if c["hari_ke"] > 2]
    for i in rng.sample(kandidat, int(len(capaian) * rasio_anomali)):
        c, jenis = capaian[i], rng.choice(JENIS_ANOMALI)
        asli = c["output"]
        if jenis == "kali_10":
            c["output"] = asli * 10
        elif jenis == "hilang_digit" and asli >= 100:
            c["output"] = asli // 10
        elif jenis == "tukar_digit" and asli >= 100 and str(asli)[-1] != str(asli)[-2]:
            s = str(asli)
            c["output"] = int(s[:-2] + s[-1] + s[-2])
        elif jenis == "salin_kemarin" and capaian[i - 1]["emp_no"] == c["emp_no"] and capaian[i - 1]["kode"] == c["kode"]:
            c["output"], c["reject"] = capaian[i - 1]["output"], capaian[i - 1]["reject"]
        else:
            continue
        c["reject"] = min(c["reject"], c["output"])
        c["anomali"] = jenis
        anomali.append({**{k: c[k] for k in ("emp_no", "kode", "tanggal", "output")}, "output_asli": asli, "jenis": jenis})
    return {"trainees": trainees, "trainings": trainings, "capaian": capaian, "anomali": anomali, "profil": profil}


def ekspor(hasil, folder):
    """Tulis dataset untuk lampiran laporan dan pelatihan model."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    tulis = [
        ("capaian_sintetis.csv", hasil["capaian"], ["emp_no", "kode", "tanggal", "hari_ke", "output", "reject", "anomali"]),
        ("ringkasan_training.csv", hasil["trainings"],
         ["emp_no", "kode", "kategori", "mulai", "hari", "lulus", "rata_reject", "skill_efektif"]),
        ("label_anomali.csv", hasil["anomali"], ["emp_no", "kode", "tanggal", "output", "output_asli", "jenis"]),
        ("profil_operator.csv", hasil["profil"], list(hasil["profil"][0]) if hasil["profil"] else ["emp_no"]),
    ]
    for nama, rows, kolom in tulis:
        with open(folder / nama, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=kolom, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
    return [folder / t[0] for t in tulis]
