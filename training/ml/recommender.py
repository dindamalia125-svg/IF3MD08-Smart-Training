"""Rekomendasi penempatan proses, lini, dan shift untuk trainee (Empirical Bayes + penalti beban).

Capaian rata-rata tiap kombinasi (proses, lini, shift) ditarik ke rata-rata proses dengan bobot K pengamatan:
    estimasi = (n x rata-rata kombinasi + K x rata-rata proses) / (n + K)
Kombinasi yang datanya sedikit dekat dengan rata-rata proses; kombinasi yang datanya banyak mengikuti data.
Rata-rata proses sendiri juga ditarik ke rata-rata global dengan bobot K_PROSES, agar proses yang jarang dilatih
tidak otomatis menempati peringkat atas.

Nilai K dipilih dari korelasi Spearman pada data validasi (lihat docs/evaluasi/evaluasi_rekomendasi.md).
Ridge regression juga diuji dan tidak dipakai karena hasil validasinya lebih rendah.

Skor = estimasi capaian - BOBOT_REJECT x estimasi reject - PENALTI_BEBAN x beban. Beban adalah jumlah
trainee aktif yang sedang training di lini dan shift yang sama (aspek kapasitas, bukan aturan keras).
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np
from scipy.stats import spearmanr
from sklearn.model_selection import GroupShuffleSplit

from master.models import Lini, Proses, Shift
from training.models import ProsesTrainee, RiwayatShift, Trainee, Capaian

from .features import load_artifact, save_artifact

REKOMENDASI_FILENAME = "rekomendasi_model.joblib"
MIN_BARIS_MODEL = 200  # baris capaian minimal sebelum artefak dilatih
K_BAYES = 200  # dipilih dari validasi (Spearman tertinggi)
K_PROSES = 200  # rata-rata proses dengan sedikit data ditarik ke rata-rata global (mis. proses yang jarang dilatih)
K_KANDIDAT = (5, 20, 50, 200)
K_PROSES_SAJA = 1e12  # K sangat besar berarti hanya rata-rata proses (baseline)
PCT_CAP = 2.0  # capaian dipotong di 200% agar satu salah input tidak mendominasi
BOBOT_REJECT = 0.5
PENALTI_BEBAN = 0.02
BEBAN_MAKS = 5


def _kunci(kode: str, lini_id: int, shift_id: int) -> str:
    return f"{kode}|{lini_id}|{shift_id}"


def _pecah(kunci: str) -> tuple[str, int, int]:
    kode, lini, shift = kunci.split("|")
    return kode, int(lini), int(shift)


def _lokasi_pada(riwayat: list, tanggal, trainee) -> tuple[int | None, int | None]:
    """Shift dan lini trainee pada tanggal tertentu dari RiwayatShift; cadangan ke penempatan saat ini."""
    for rs in riwayat:
        if rs.mulai <= tanggal and (rs.selesai is None or tanggal <= rs.selesai):
            return rs.shift_id, rs.lini_id
    if trainee is None:
        return None, None
    return trainee.shift_id, trainee.lini_id


def kumpulkan_sampel() -> list[dict]:
    """Satu sampel per baris Capaian aktif yang lokasi kerjanya diketahui."""
    riwayat: dict[int, list] = defaultdict(list)
    for rs in RiwayatShift.objects.order_by("mulai"):
        riwayat[rs.trainee_id].append(rs)
    trainees = {t.pk: t for t in Trainee.objects.all()}

    sampel = []
    for c in Capaian.objects.filter(aktif=True).select_related("proses"):
        shift_id, lini_id = _lokasi_pada(riwayat.get(c.trainee_id, []), c.tanggal, trainees.get(c.trainee_id))
        if shift_id is None:
            continue
        target = max(float(c.proses.target_harian or 0), 1.0)
        sampel.append({
            "trainee_id": c.trainee_id,
            "kode": c.proses.kode,
            "lini_id": lini_id or 0,
            "shift_id": shift_id,
            "pct": min(float(c.output) / target, PCT_CAP),
            "rr": float(c.reject) / max(float(c.output + c.reject), 1.0),
        })
    return sampel


def _rata(nilai: list[tuple[float, float]]) -> tuple[float, float]:
    return float(np.mean([v[0] for v in nilai])), float(np.mean([v[1] for v in nilai]))


def fit_rekomendasi(sampel: list[dict], k: float = K_BAYES) -> dict:
    """Estimasi Empirical Bayes per kombinasi, rata-rata per proses, dan rata-rata global."""
    per_proses: dict[str, list[tuple[float, float]]] = defaultdict(list)
    per_kombinasi: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for s in sampel:
        nilai = (s["pct"], s["rr"])
        per_proses[s["kode"]].append(nilai)
        per_kombinasi[_kunci(s["kode"], s["lini_id"], s["shift_id"])].append(nilai)

    global_ = _rata([(s["pct"], s["rr"]) for s in sampel]) if sampel else (0.0, 0.0)
    proses = {}
    for kode, vals in per_proses.items():
        n, (mp, mr) = len(vals), _rata(vals)
        proses[kode] = ((n * mp + K_PROSES * global_[0]) / (n + K_PROSES),
                        (n * mr + K_PROSES * global_[1]) / (n + K_PROSES))
    kombinasi = {}
    for key, vals in per_kombinasi.items():
        pm, pr = proses[_pecah(key)[0]]
        n = len(vals)
        mp, mr = _rata(vals)
        kombinasi[key] = {
            "pct": (n * mp + k * pm) / (n + k),
            "rr": (n * mr + k * pr) / (n + k),
            "n": n,
        }
    return {"kombinasi": kombinasi, "proses": proses, "global": global_, "k": k, "samples": len(sampel)}


def _tebak(artifact: dict, kode: str, lini_id: int, shift_id: int) -> tuple[float, float, int]:
    st = artifact["kombinasi"].get(_kunci(kode, lini_id, shift_id))
    if st:
        return st["pct"], st["rr"], st["n"]
    if kode in artifact["proses"]:
        pm, pr = artifact["proses"][kode]
        return pm, pr, 0
    gm, gr = artifact["global"]
    return gm, gr, 0


def latih_rekomendasi(save: bool = True) -> dict:
    sampel = kumpulkan_sampel()
    if len(sampel) < MIN_BARIS_MODEL:
        return {
            "trained": False,
            "samples": len(sampel),
            "reason": (
                f"Data historis belum mencukupi ({len(sampel)}/{MIN_BARIS_MODEL} baris); "
                "rekomendasi dihitung langsung dari data yang ada."
            ),
        }
    artifact = fit_rekomendasi(sampel)
    path = str(save_artifact(REKOMENDASI_FILENAME, artifact)) if save else None
    return {"trained": True, "samples": len(sampel), "path": path}


def _beban_per_lini_shift() -> dict[tuple[int, int], int]:
    beban: dict[tuple[int, int], int] = defaultdict(int)
    # distinct pada (pk, lini, shift) agar satu trainee dengan dua proses aktif tetap dihitung sekali
    pasangan = (
        Trainee.objects.filter(aktif=True, proses_list__status=ProsesTrainee.Status.TRAINING)
        .values_list("pk", "lini_id", "shift_id").distinct()
    )
    for _, lini_id, shift_id in pasangan:
        if lini_id and shift_id:
            beban[(lini_id, shift_id)] += 1
    return dict(beban)


def rekomendasi_untuk(trainee, top_n: int = 3) -> dict:
    """Top-N proses berbeda untuk satu trainee, masing-masing dengan lini dan shift terbaiknya, beserta alasan."""
    dikuasai = set(
        ProsesTrainee.objects.filter(trainee=trainee, status=ProsesTrainee.Status.QUALIFIED)
        .values_list("proses_id", flat=True)
    )
    kandidat_proses = list(Proses.objects.exclude(pk__in=dikuasai).order_by("kode"))
    linis = list(Lini.objects.order_by("nama"))
    shifts = list(Shift.objects.order_by("kode"))
    if not kandidat_proses or not linis or not shifts:
        return {"items": [], "sumber": None, "pesan": "Semua proses sudah dikuasai atau master belum lengkap."}

    artifact = load_artifact(REKOMENDASI_FILENAME)
    if artifact is None:
        sampel = kumpulkan_sampel()
        if not sampel:
            return {"items": [], "sumber": None, "pesan": "Belum ada data historis untuk memberi rekomendasi."}
        artifact = fit_rekomendasi(sampel)
        sumber = "statistik (dihitung langsung)"
    else:
        sumber = "statistik (Empirical Bayes)"

    beban = _beban_per_lini_shift()
    info_l = {l.pk: l for l in linis}
    info_s = {s.pk: s for s in shifts}
    hasil = []
    for p in kandidat_proses:
        for l in linis:
            for s in shifts:
                pct, rr, n = _tebak(artifact, p.kode, l.pk, s.pk)
                pct = min(max(pct, 0.0), PCT_CAP)
                rr = min(max(rr, 0.0), 1.0)
                b = beban.get((l.pk, s.pk), 0)
                skor = pct - BOBOT_REJECT * rr - PENALTI_BEBAN * min(b, BEBAN_MAKS)
                hasil.append((skor, p, l, s, pct, rr, n, b))

    hasil.sort(key=lambda h: h[0], reverse=True)
    # satu kombinasi terbaik per proses, agar Top-N berisi proses yang berbeda
    terpilih, sudah = [], set()
    for h in hasil:
        if h[1].pk not in sudah:
            terpilih.append(h)
            sudah.add(h[1].pk)
        if len(terpilih) == top_n:
            break
    items = []
    for skor, p, l, s, pct, rr, n, b in terpilih:
        alasan = [f"Capaian diperkirakan {pct * 100:.0f}% dari target", f"Reject diperkirakan {rr * 100:.1f}%"]
        if n:
            alasan.append(f"Berdasarkan {n} baris capaian pada kombinasi ini")
        else:
            alasan.append("Belum ada data kombinasi ini; memakai rata-rata proses")
        if b:
            alasan.append(f"{b} trainee aktif sudah training di lini dan shift ini")
        items.append({
            "proses": p.nama,
            "kode": p.kode,
            "lini": info_l[l.pk].nama,
            "shift": info_s[s.pk].kode,
            "skor": round(skor * 100, 1),
            "capaian_pct": round(pct * 100),
            "reject_pct": round(rr * 100, 1),
            "alasan": alasan,
        })
    return {"items": items, "sumber": sumber, "pesan": ""}


def _kelompokkan(uji: list[dict]) -> dict[str, list[float]]:
    kelompok: dict[str, list[float]] = defaultdict(list)
    for s in uji:
        kelompok[_kunci(s["kode"], s["lini_id"], s["shift_id"])].append(s["pct"])
    return kelompok


def _spearman_validasi(artifact: dict, uji: list[dict], min_baris: int) -> tuple[float, int]:
    kelompok = _kelompokkan(uji)
    keys = [k for k, v in kelompok.items() if len(v) >= min_baris]
    if len(keys) < 4:
        return float("nan"), len(keys)
    nyata = np.array([np.mean(kelompok[k]) for k in keys])
    prediksi = [_tebak(artifact, *_pecah(k))[0] for k in keys]
    return float(spearmanr(prediksi, nyata).statistic), len(keys)


def evaluasi_rekomendasi(seed: int = 42, min_baris: int = 3) -> dict | None:
    """Pilih K dari validasi, lalu ukur peringkat pada test set (pemisahan per trainee).

    Ukuran: korelasi Spearman antara peringkat prediksi dan capaian nyata per kombinasi, serta uplift top-3
    (rata-rata capaian nyata tiga kombinasi teratas dikurangi rata-rata semua kombinasi).
    """
    sampel = kumpulkan_sampel()
    if len(sampel) < MIN_BARIS_MODEL:
        return None
    groups = np.array([s["trainee_id"] for s in sampel])
    idx = np.arange(len(sampel))
    tr, te = next(GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=seed).split(idx, groups=groups))
    fit_rel, val_rel = next(
        GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=seed + 1).split(tr, groups=groups[tr])
    )
    fit_s = [sampel[i] for i in tr[fit_rel]]
    val_s = [sampel[i] for i in tr[val_rel]]

    tabel = []
    for k in (*K_KANDIDAT, K_PROSES_SAJA):
        rho, jumlah = _spearman_validasi(fit_rekomendasi(fit_s, k), val_s, min_baris)
        tabel.append({
            "k": "baseline proses" if k == K_PROSES_SAJA else k,
            "spearman_validasi": round(rho, 3),
            "kombinasi": jumlah,
            "_k": k,
        })
    kandidat = [t for t in tabel if t["k"] != "baseline proses" and not np.isnan(t["spearman_validasi"])]
    k_terpilih = max(kandidat, key=lambda t: t["spearman_validasi"])["_k"]
    for t in tabel:
        t.pop("_k")

    train_s = [sampel[i] for i in tr]
    test_s = [sampel[i] for i in te]
    art = fit_rekomendasi(train_s, k_terpilih)
    base = fit_rekomendasi(train_s, K_PROSES_SAJA)

    kelompok = _kelompokkan(test_s)
    keys = [k for k, v in kelompok.items() if len(v) >= min_baris]
    nyata = np.array([np.mean(kelompok[k]) for k in keys])
    pred_m = np.array([_tebak(art, *_pecah(k))[0] for k in keys])
    pred_b = np.array([_tebak(base, *_pecah(k))[0] for k in keys])
    semua = float(nyata.mean())
    top_m = np.argsort(pred_m)[::-1][:3]
    top_b = np.argsort(pred_b)[::-1][:3]

    return {
        "trainee_train": int(len(set(groups[tr]))),
        "trainee_uji": int(len(set(groups[te]))),
        "kombinasi_uji": len(keys),
        "tabel_validasi": tabel,
        "k_terpilih": k_terpilih,
        "rho_model": round(float(spearmanr(pred_m, nyata).statistic), 3),
        "rho_baseline": round(float(spearmanr(pred_b, nyata).statistic), 3),
        "uplift_model": round((float(nyata[top_m].mean()) - semua) * 100, 2),
        "uplift_baseline": round((float(nyata[top_b].mean()) - semua) * 100, 2),
        "seed": seed,
        "min_baris": min_baris,
    }


def render_rekomendasi_markdown(hasil: dict) -> str:
    lines = [
        "# Evaluasi Rekomendasi Penempatan",
        "",
        f"Pemisahan per trainee: {hasil['trainee_train']} trainee untuk melatih, {hasil['trainee_uji']} trainee untuk "
        f"menguji, seed {hasil['seed']}. Kombinasi (proses, lini, shift) dinilai bila memiliki minimal "
        f"{hasil['min_baris']} baris capaian; jumlahnya {hasil['kombinasi_uji']} pada test set.",
        "",
        "## Pemilihan K (validasi, bukan test)",
        "",
        "| K | Spearman validasi | Kombinasi |",
        "|---|---|---|",
    ]
    for t in hasil["tabel_validasi"]:
        lines.append(f"| {t['k']} | {t['spearman_validasi']:.3f} | {t['kombinasi']} |")
    lines += [
        "",
        f"K terpilih: **{hasil['k_terpilih']}** (Spearman validasi tertinggi di antara K).",
        "",
        "## Hasil pada test set",
        "",
        "| Ukuran | Empirical Bayes (K terpilih) | Baseline per proses |",
        "|---|---|---|",
        f"| Korelasi Spearman peringkat vs capaian nyata | {hasil['rho_model']:.3f} | {hasil['rho_baseline']:.3f} |",
        f"| Uplift top-3 vs rata-rata semua kombinasi (poin persen) | {hasil['uplift_model']:.2f} | {hasil['uplift_baseline']:.2f} |",
        "",
        "Uplift positif berarti tiga kombinasi teratas menurut peringkat menghasilkan capaian nyata yang lebih tinggi "
        "daripada rata-rata semua kombinasi.",
        "",
        "## Catatan",
        "",
        "- Ridge regression pada fitur one-hot (proses, lini, shift, kombinasi) juga diuji dengan alpha 1 sampai 10.000. "
        "Spearman validasinya 0,40 sampai 0,47, di bawah baseline, sehingga tidak dipakai.",
        "- Data sintetis tidak memuat efek lini atau shift. Karena itu hasil ini menunjukkan bahwa rekomendasi "
        "mengikuti perbedaan antar proses, dan belum membuktikan keunggulan lini atau shift. Pengujian itu membutuhkan "
        "data capaian asli.",
        "- Rata-rata proses ditarik ke rata-rata global (K_PROSES = 200), dan Top 3 di profil berisi tiga proses "
        "berbeda. Sebelumnya proses dengan sedikit data (Packing Boy, 23 baris) memenuhi ketiga posisi teratas.",
        "- Rekomendasi belum memakai riwayat pribadi trainee, sehingga trainee dengan proses qualified yang sama "
        "mendapat urutan yang sama.",
        "- Penalti beban kapasitas tidak diuji, karena histori beban tidak tersimpan.",
        "",
    ]
    return "\n".join(lines)
