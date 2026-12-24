"""Evaluasi offline model scikit-learn pada data sintetis (pemisahan per trainee, tanpa kebocoran)."""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupShuffleSplit, StratifiedGroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .features import RISK_FEATURE_NAMES
from .anomaly import (
    ANOMALY_FEATURE_NAMES,
    aturan_histori,
    fit_anomaly_artifact,
    keputusan_anomali,
    model_flags,
    vectors_for_series,
)

JENIS_LABEL = {
    "kali_10": "Output dikali 10",
    "tukar_digit": "Dua digit tertukar",
    "hilang_digit": "Satu digit hilang",
    "salin_kemarin": "Salin data kemarin",
}


def _metrik(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    tp = int(np.sum((y_true == 1) & (y_pred == 1)))
    fp = int(np.sum((y_true == 0) & (y_pred == 1)))
    fn = int(np.sum((y_true == 1) & (y_pred == 0)))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def baca_capaian_csv(path: Path) -> list[dict]:
    """Baca capaian_sintetis.csv. Kolom anomali berisi jenis salah input atau kosong."""
    with Path(path).open(encoding="utf-8") as fh:
        return [
            {
                "emp_no": r["emp_no"],
                "kode": r["kode"],
                "tanggal": r["tanggal"],
                "output": float(r["output"]),
                "reject": float(r["reject"]),
                "jenis": r.get("anomali", "") or "",
            }
            for r in csv.DictReader(fh)
        ]


def baca_target_proses(path: Path) -> dict[str, float]:
    """Target output harian per kode proses dari master_proses.csv."""
    with Path(path).open(encoding="utf-8") as fh:
        return {r["kode_proses"]: float(r["target_output_per_hari"] or 0) for r in csv.DictReader(fh)}


def evaluasi_anomali(rows: list[dict], target_by_kode: dict[str, float], seed: int = 42) -> dict:
    """Bandingkan metode deteksi anomali pada test set trainee yang tidak dipakai melatih."""
    kode_ids = {k: i + 1 for i, k in enumerate(sorted(target_by_kode))}
    series: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        series[(r["emp_no"], r["kode"])].append(r)

    records = []  # (emp_no, proses_id, vektor, label 0/1, jenis)
    for (emp, kode), items in series.items():
        items.sort(key=lambda r: r["tanggal"])
        seq = [(r["output"], r["reject"], target_by_kode.get(kode, 0.0)) for r in items]
        for r, vec in zip(items, vectors_for_series(seq)):
            records.append((emp, kode_ids.get(kode, 0), vec, 1 if r["jenis"] else 0, r["jenis"]))

    X = np.array([rec[2] for rec in records], dtype=float)
    y = np.array([rec[3] for rec in records], dtype=int)
    groups = np.array([rec[0] for rec in records])
    tr, te = next(GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=seed).split(X, y, groups))

    artifact = fit_anomaly_artifact([(records[i][1], records[i][2]) for i in tr])
    rf = RandomForestClassifier(
        n_estimators=300, min_samples_leaf=3, class_weight="balanced", random_state=seed, n_jobs=-1
    ).fit(X[tr], y[tr])

    y_te = y[te]
    te_idx = te.tolist()
    proses_te = [records[i][1] for i in te_idx]
    vec_te = [records[i][2] for i in te_idx]
    flag_model = model_flags(artifact, proses_te, vec_te)
    hybrid = np.array([keputusan_anomali(v, bool(f)) is not None for v, f in zip(vec_te, flag_model)])

    prediksi = {
        "Aturan 150% target": (X[te, 0] >= 1.5).astype(int),
        "Aturan histori (tanpa model)": np.array([int(aturan_histori(v)) for v in vec_te]),
        "IsolationForest saja": flag_model.astype(int),
        "Hybrid (dipakai sistem)": hybrid.astype(int),
        "Random Forest (berlabel, pembanding)": rf.predict(X[te]).astype(int),
    }

    metode = []
    for nama, pred in prediksi.items():
        m = _metrik(y_te, pred)
        per_jenis = {}
        for jenis in JENIS_LABEL:
            mask = np.array([rec == jenis for rec in (records[i][4] for i in te_idx)])
            per_jenis[jenis] = round(float(pred[mask].mean()), 3) if mask.any() else None
        metode.append({"nama": nama, **{k: (round(v, 3) if isinstance(v, float) else v) for k, v in m.items()},
                       "deteksi_per_jenis": per_jenis})

    return {
        "fitur": list(ANOMALY_FEATURE_NAMES),
        "jumlah_baris": len(records),
        "jumlah_train": int(len(tr)),
        "jumlah_test": int(len(te)),
        "anomali_test": int(y_te.sum()),
        "jenis_test": dict(Counter(records[i][4] for i in te_idx if records[i][4])),
        "metode": metode,
        "seed": seed,
    }


def render_markdown(hasil: dict) -> str:
    lines = [
        "# Evaluasi Model Deteksi Anomali Capaian",
        "",
        f"Dataset sintetis: {hasil['jumlah_baris']} baris capaian harian. Pemisahan train/test per trainee "
        f"(test 25%, seed {hasil['seed']}). Test berisi {hasil['anomali_test']} baris salah input.",
        "",
        "Fitur: " + ", ".join(f"`{f}`" for f in hasil["fitur"]) + ".",
        "",
        "## Perbandingan metode",
        "",
        "| Metode | Precision | Recall | F1 | TP | FP | FN |",
        "|---|---|---|---|---|---|---|",
    ]
    for m in hasil["metode"]:
        lines.append(f"| {m['nama']} | {m['precision']:.3f} | {m['recall']:.3f} | {m['f1']:.3f} | {m['tp']} | {m['fp']} | {m['fn']} |")
    lines += ["", "## Tingkat deteksi per jenis salah input (recall)", ""]
    jenis = list(JENIS_LABEL)
    lines.append("| Metode | " + " | ".join(JENIS_LABEL[j] for j in jenis) + " |")
    lines.append("|---|" + "---|" * len(jenis))
    for m in hasil["metode"]:
        cells = [f"{m['deteksi_per_jenis'][j]:.2f}" if m["deteksi_per_jenis"][j] is not None else "-" for j in jenis]
        lines.append(f"| {m['nama']} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "## Cara memilih parameter",
        "",
        "Kontaminasi IsolationForest (0,005) dan kombinasi aturan hybrid dipilih dengan F1 pada data validasi, "
        "yaitu 25% dari bagian train dengan seed berbeda. Test set tidak dipakai untuk memilih. Sembilan varian keputusan "
        "diuji pada tiga nilai kontaminasi (0,005; 0,01; 0,02), dan varian terpilih memberi F1 tertinggi pada validasi.",
        "",
        "Catatan: jenis `tukar_digit` menghasilkan angka yang hampir sama dengan nilai normal, sehingga sulit dideteksi "
        "dari histori saja. Untuk itu sistem menampilkan peringatan dan membiarkan Trainer mengonfirmasi.",
        "",
        "Angka ini berasal dari data sintetis yang dibangkitkan dengan aturan yang sama dengan sistem. Hasil di data "
        "asli perlu diuji ulang setelah data capaian nyata terkumpul.",
        "",
    ]
    return "\n".join(lines)


def tulis_evaluasi(hasil: dict, folder: Path) -> tuple[Path, Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    md = folder / "evaluasi_anomali.md"
    js = folder / "evaluasi_anomali.json"
    md.write_text(render_markdown(hasil), encoding="utf-8")
    js.write_text(json.dumps(hasil, ensure_ascii=False, indent=2), encoding="utf-8")
    return md, js


# ---------------------------------------------------------------------------
# Evaluasi risiko gagal / terlambat qualified (Fase 1A)
# ---------------------------------------------------------------------------

def baca_periode_csv(path: Path) -> list[dict]:
    """Baca ringkasan_training.csv: satu baris per periode training (emp_no, kode, mulai, hari, lulus)."""
    with Path(path).open(encoding="utf-8") as fh:
        return [
            {
                "emp_no": r["emp_no"],
                "kode": r["kode"],
                "mulai": date.fromisoformat(r["mulai"]),
                "hari": int(float(r["hari"] or 0)),
                "lulus": r["lulus"] or "",
            }
            for r in csv.DictReader(fh)
        ]


def baca_maks_proses(path: Path) -> dict[str, int]:
    with Path(path).open(encoding="utf-8") as fh:
        return {r["kode_proses"]: int(float(r["durasi_maks_hari"] or 0)) for r in csv.DictReader(fh)}


def evaluasi_risiko(
    capaian_rows: list[dict],
    periode_rows: list[dict],
    maks_by_kode: dict[str, int],
    target_by_kode: dict[str, float],
    seed: int = 42,
    porsi_awal: float = 0.3,
    min_hari: int = 3,
) -> dict:
    """Prediksi dini dari porsi awal masa training. Label: tidak lulus atau lulus melewati durasi maksimal."""
    from .features import fitur_risiko
    from .risk_model import _heuristic_risk_prob

    series: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in capaian_rows:
        series[(r["emp_no"], r["kode"])].append(r)
    for items in series.values():
        items.sort(key=lambda r: r["tanggal"])

    samples = []  # (emp_no, feat, label)
    for p in periode_rows:
        maks = maks_by_kode.get(p["kode"], 0)
        if maks <= 0:
            continue
        k = max(min_hari, round(porsi_awal * maks))
        mulai = p["mulai"]
        cut = mulai + timedelta(days=k)
        rows = [r for r in series.get((p["emp_no"], p["kode"]), []) if mulai <= date.fromisoformat(r["tanggal"]) < cut]
        if len(rows) < 2:
            continue
        feat = fitur_risiko(
            [r["output"] for r in rows], [r["reject"] for r in rows],
            target_by_kode.get(p["kode"], 0.0), k, maks,
        )
        label = 1 if (not p["lulus"] or p["hari"] > maks) else 0
        samples.append((p["emp_no"], feat, label))

    X = np.array([s[1]["vector"] for s in samples], dtype=float)
    y = np.array([s[2] for s in samples], dtype=int)
    groups = np.array([s[0] for s in samples])
    feat_all = [s[1] for s in samples]

    # Positif sangat jarang, jadi dipakai 5-fold per trainee: setiap sampel diprediksi saat menjadi data uji.
    skor_model = np.zeros(len(y))
    skor_heur = np.array([_heuristic_risk_prob(f) for f in feat_all])
    for tr, te in StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=seed).split(X, y, groups):
        model = Pipeline([
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(class_weight="balanced", max_iter=500, random_state=seed)),
        ]).fit(X[tr], y[tr])
        skor_model[te] = model.predict_proba(X[te])[:, 1]
    aturan_dashboard = np.array([int(f["time_ratio"] >= 0.9) for f in feat_all])  # aturan saat ini (lama >= 90%)
    y_te = y

    def _ringkas(nama, pred=None, skor=None):
        out = {"nama": nama}
        if pred is not None:
            m = _metrik(y_te, pred.astype(int))
            out.update({k: (round(v, 3) if isinstance(v, float) else v) for k, v in m.items()})
        if skor is not None:
            out["roc_auc"] = round(float(roc_auc_score(y_te, skor)), 3) if len(set(y_te)) > 1 else None
        return out

    metode = [
        _ringkas("Aturan dashboard (lama >= 90% durasi)", pred=aturan_dashboard, skor=None),
        _ringkas("Statistik (heuristik)", pred=(skor_heur >= 0.5), skor=skor_heur),
        _ringkas("Regresi logistik (scikit-learn)", pred=(skor_model >= 0.5), skor=skor_model),
    ]
    return {
        "porsi_awal": porsi_awal,
        "min_hari": min_hari,
        "jumlah_sampel": int(len(y)),
        "positif": int(y.sum()),
        "validasi": "StratifiedGroupKFold 5-fold per trainee",
        "fitur": list(RISK_FEATURE_NAMES),
        "metode": metode,
        "seed": seed,
    }


def render_risiko_markdown(hasil: dict) -> str:
    lines = [
        "# Evaluasi Model Risiko Gagal / Terlambat Qualified",
        "",
        f"Prediksi dibuat dari {round(hasil['porsi_awal'] * 100)}% awal masa training (minimal {hasil['min_hari']} hari). "
        f"Sampel: {hasil['jumlah_sampel']} periode, {hasil['positif']} di antaranya berisiko. "
        f"Validasi {hasil['validasi']} (seed {hasil['seed']}), sehingga setiap periode diprediksi saat menjadi data uji.",
        "",
        "Label berisiko: belum lulus, atau lulus setelah durasi maksimal proses.",
        "",
        "| Metode | Precision | Recall | F1 | ROC-AUC |",
        "|---|---|---|---|---|",
    ]
    for m in hasil["metode"]:
        f = lambda k: f"{m[k]:.3f}" if k in m and m[k] is not None else "-"  # noqa: E731
        lines.append(f"| {m['nama']} | {f('precision')} | {f('recall')} | {f('f1')} | {f('roc_auc')} |")
    lines += [
        "",
        "Aturan dashboard saat ini hanya aktif ketika trainee sudah menjalani 90% durasi maksimal, sehingga pada "
        "30% awal ia tidak pernah memberi peringatan. Kolom ROC-AUC tidak tersedia untuk aturan ini karena keluarannya biner.",
        "",
        "Jumlah positif kecil, sehingga F1 dan precision sangat sensitif terhadap satu-dua kasus. Baca bersama ROC-AUC. "
        "Angka ini berasal dari data sintetis. Batas probabilitas 0,5 dipakai untuk semua metode agar perbandingannya adil.",
        "",
    ]
    return "\n".join(lines)


def tulis_evaluasi_risiko(hasil: dict, folder: Path) -> tuple[Path, Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    md = folder / "evaluasi_risiko.md"
    js = folder / "evaluasi_risiko.json"
    md.write_text(render_risiko_markdown(hasil), encoding="utf-8")
    js.write_text(json.dumps(hasil, ensure_ascii=False, indent=2), encoding="utf-8")
    return md, js
