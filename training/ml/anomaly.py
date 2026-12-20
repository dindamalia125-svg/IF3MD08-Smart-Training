"""Deteksi anomali input output & reject pada Capaian harian.

Hybrid: IsolationForest (scikit-learn, tanpa label) + aturan statistik berbasis histori
trainee (deviasi log terhadap rata-rata 5 hari sebelumnya, nilai identik dengan kemarin,
dan batas 150% target). Fungsi keputusan dipakai bersama oleh pelatihan, input web, dan
evaluasi offline supaya angka evaluasi mencerminkan perilaku sistem yang sebenarnya.
"""
from __future__ import annotations

import math
from collections import defaultdict

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from training.models import Capaian

from .features import load_artifact, save_artifact

ANOMALY_MODEL_FILENAME = "anomaly_model.joblib"
MIN_ANOMALY_SAMPLES = 25
HISTORY_WINDOW = 5
MIN_HISTORY = 3
CONTAMINATION = 0.005  # dipilih dari F1 data validasi (lihat evaluasi_anomali.md)
ANOMALY_FEATURE_NAMES = ("pct_target", "reject_rate", "dev_output_log", "dev_reject_log", "sama_kemarin")

LN_2 = math.log(2.0)
LN_1_5 = math.log(1.5)


def anomaly_vector(output, reject, target_harian, hist_output=(), hist_reject=()) -> list[float]:
    """Vektor fitur satu input. hist_* berisi histori sebelumnya, urut dari yang terlama."""
    target = max(float(target_harian or 0), 1.0)
    out, rej = float(output), float(reject)
    pct = out / target
    reject_rate = rej / max(out + rej, 1.0)
    hist_o = [float(x) for x in hist_output][-HISTORY_WINDOW:]
    hist_r = [float(x) for x in hist_reject][-HISTORY_WINDOW:]
    if len(hist_o) >= MIN_HISTORY:
        dev_o = math.log((out + 1.0) / (float(np.mean(hist_o)) + 1.0))
        dev_r = math.log((rej + 1.0) / (float(np.mean(hist_r)) + 1.0))
        sama = 1.0 if (out, rej) == (hist_o[-1], hist_r[-1]) else 0.0
    else:
        dev_o = dev_r = 0.0
        sama = 0.0
    return [pct, reject_rate, dev_o, dev_r, sama]


def vectors_for_series(series: list[tuple[float, float, float]]) -> list[list[float]]:
    """Vektor untuk setiap baris satu seri (trainee, proses) yang sudah urut tanggal.

    series berisi tuple (output, reject, target_harian). Setiap baris hanya memakai histori sebelumnya.
    """
    vectors = []
    for i, (out, rej, target) in enumerate(series):
        prior = series[max(0, i - HISTORY_WINDOW):i]
        vectors.append(anomaly_vector(out, rej, target, [p[0] for p in prior], [p[1] for p in prior]))
    return vectors


def fit_anomaly_artifact(samples: list[tuple[int, list[float]]]) -> dict:
    """Latih model global dan per proses (>= MIN_ANOMALY_SAMPLES) dari daftar (proses_id, vektor)."""

    def _pipe():
        return Pipeline([
            ("scaler", StandardScaler()),
            ("iso", IsolationForest(n_estimators=200, contamination=CONTAMINATION, random_state=42)),
        ])

    X_all = np.array([v for _, v in samples], dtype=float)
    global_pipe = _pipe().fit(X_all)
    by_proses: dict[int, list[list[float]]] = defaultdict(list)
    for pid, vec in samples:
        by_proses[pid].append(vec)
    per_proses = {}
    for pid, vecs in by_proses.items():
        if len(vecs) >= MIN_ANOMALY_SAMPLES:
            per_proses[pid] = _pipe().fit(np.array(vecs, dtype=float))
    return {"global": global_pipe, "per_proses": per_proses, "samples": len(samples)}


def model_flag(artifact: dict | None, proses_id: int, vec: list[float]) -> bool:
    """True bila IsolationForest menilai vektor sebagai outlier."""
    if artifact is None:
        return False
    model = artifact.get("per_proses", {}).get(proses_id) or artifact.get("global")
    if model is None:
        return False
    return int(model.predict(np.array([vec], dtype=float))[0]) == -1


def aturan_pasti(vec: list[float]) -> bool:
    """Aturan yang hampir tidak pernah keliru: identik dengan hari sebelumnya atau di atas 150% target."""
    pct, _, _, _, sama = vec
    return bool(sama) or pct >= 1.5


def aturan_histori(vec: list[float]) -> bool:
    """Baseline statistik tanpa model: aturan pasti atau deviasi lebih dari 50% dari histori 5 hari."""
    return aturan_pasti(vec) or abs(vec[2]) >= LN_1_5


def keputusan_anomali(vec: list[float], flagged_by_model: bool) -> dict | None:
    """Keputusan hybrid: aturan pasti ATAU (model IsolationForest DAN deviasi >= 50% dari histori)."""
    pct, _, dev_o, _, sama = vec
    dev_flag = abs(dev_o) >= LN_1_5
    alasan: list[str] = []
    if sama:
        alasan.append("Output dan reject identik dengan hari sebelumnya (kemungkinan salin data)")
    if pct >= 1.5:
        alasan.append(f"Output {pct * 100:.0f}% dari target harian (di atas batas 150%)")
    sumber = "statistik"
    if flagged_by_model and dev_flag:
        arah = "lebih tinggi" if dev_o > 0 else "lebih rendah"
        rasio = math.exp(dev_o) if dev_o > 0 else math.exp(-dev_o)
        alasan.append(f"Output {rasio:.1f}x {arah} dari rata-rata 5 hari terakhir")
        sumber = "scikit-learn"
    if not alasan:
        return None
    return {"alasan": alasan[:2], "sumber": sumber}


def model_flags(artifact: dict | None, proses_ids: list[int], vectors: list[list[float]]) -> np.ndarray:
    """Versi batch dari model_flag untuk evaluasi (satu prediksi per proses)."""
    flags = np.zeros(len(vectors), dtype=bool)
    if artifact is None or not vectors:
        return flags
    idx_by_pid: dict[int, list[int]] = defaultdict(list)
    for i, pid in enumerate(proses_ids):
        idx_by_pid[pid].append(i)
    for pid, idxs in idx_by_pid.items():
        model = artifact.get("per_proses", {}).get(pid) or artifact.get("global")
        if model is None:
            continue
        X = np.array([vectors[i] for i in idxs], dtype=float)
        flags[idxs] = model.predict(X) == -1
    return flags


def _history_for(trainee, proses) -> tuple[list[float], list[float]]:
    rows = list(
        Capaian.objects.filter(trainee=trainee, proses=proses, aktif=True)
        .order_by("-tanggal", "-dibuat")
        .values_list("output", "reject")[:HISTORY_WINDOW]
    )
    rows.reverse()
    return [float(o) for o, _ in rows], [float(r) for _, r in rows]


def train_anomaly_models(save: bool = True) -> dict:
    """Latih IsolationForest dari seluruh Capaian aktif, dengan histori per trainee-proses."""
    rows = list(
        Capaian.objects.filter(aktif=True)
        .select_related("proses")
        .order_by("trainee_id", "proses_id", "tanggal", "dibuat")
    )
    if len(rows) < MIN_ANOMALY_SAMPLES:
        return {
            "trained": False,
            "samples": len(rows),
            "per_proses": 0,
            "reason": (
                f"Data capaian belum mencukupi ({len(rows)}/{MIN_ANOMALY_SAMPLES} baris); "
                "fallback statistik tetap aktif."
            ),
        }

    series: dict[tuple[int, int], list] = defaultdict(list)
    for c in rows:
        series[(c.trainee_id, c.proses_id)].append(c)

    samples: list[tuple[int, list[float]]] = []
    for (_, pid), items in series.items():
        seq = [(c.output, c.reject, c.proses.target_harian) for c in items]
        samples.extend(zip([pid] * len(seq), vectors_for_series(seq)))

    artifact = fit_anomaly_artifact(samples)
    path = str(save_artifact(ANOMALY_MODEL_FILENAME, artifact)) if save else None
    return {
        "trained": True,
        "samples": len(rows),
        "per_proses": len(artifact["per_proses"]),
        "path": path,
    }


def check_capaian_anomaly(trainee, proses, output: int, reject: int) -> dict | None:
    """Periksa apakah input (output, reject) terindikasi anomali/salah ketik."""
    hist_o, hist_r = _history_for(trainee, proses)
    vec = anomaly_vector(output, reject, proses.target_harian, hist_o, hist_r)
    artifact = load_artifact(ANOMALY_MODEL_FILENAME)
    flagged = bool(proses.target_harian) and model_flag(artifact, proses.pk, vec)
    return keputusan_anomali(vec, flagged)
