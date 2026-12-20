"""Deteksi anomali input output & reject pada Capaian harian (IsolationForest + fallback statistik)."""
from __future__ import annotations

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from training.models import Capaian

from .features import load_artifact, save_artifact

ANOMALY_MODEL_FILENAME = "anomaly_model.joblib"
MIN_ANOMALY_SAMPLES = 25


def _capaian_vector(output: int, reject: int, target_harian: int) -> list[float]:
    target = max(float(target_harian or 0), 1.0)
    pct_target = float(output) / target
    reject_rate = float(reject) / max(float(output + reject), 1.0)
    return [pct_target, reject_rate]


def train_anomaly_models(save: bool = True) -> dict:
    """Latih model IsolationForest dari data Capaian aktif (per proses & global)."""
    rows = list(Capaian.objects.filter(aktif=True).select_related("proses"))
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

    global_X = np.array([_capaian_vector(c.output, c.reject, c.proses.target_harian) for c in rows], dtype=float)
    global_pipe = Pipeline([
        ("scaler", StandardScaler()),
        ("iso", IsolationForest(contamination=0.05, random_state=42)),
    ])
    global_pipe.fit(global_X)

    by_proses: dict[int, list[list[float]]] = {}
    for c in rows:
        by_proses.setdefault(c.proses_id, []).append(_capaian_vector(c.output, c.reject, c.proses.target_harian))

    proses_models = {}
    for pid, vecs in by_proses.items():
        if len(vecs) >= MIN_ANOMALY_SAMPLES:
            pipe = Pipeline([
                ("scaler", StandardScaler()),
                ("iso", IsolationForest(contamination=0.05, random_state=42)),
            ])
            pipe.fit(np.array(vecs, dtype=float))
            proses_models[pid] = pipe

    path = None
    if save:
        path = str(save_artifact(ANOMALY_MODEL_FILENAME, {
            "global": global_pipe,
            "per_proses": proses_models,
            "samples": len(rows),
        }))
    return {
        "trained": True,
        "samples": len(rows),
        "per_proses": len(proses_models),
        "path": path,
    }


def _stat_reasons(trainee, proses, output: int, reject: int) -> list[str]:
    reasons = []
    target = max(int(proses.target_harian or 0), 1)
    pct = output / target
    reject_rate = reject / max(output + reject, 1)

    hist = list(
        Capaian.objects.filter(trainee=trainee, proses=proses, aktif=True)
        .order_by("-tanggal", "-dibuat")
        .values_list("output", "reject")[:10]
    )
    if len(hist) >= 3:
        hist_out = np.array([h[0] for h in hist], dtype=float)
        hist_rej = np.array([h[1] for h in hist], dtype=float)
        mean_out = float(hist_out.mean())
        std_out = float(hist_out.std())
        if output > max(mean_out + max(3.0 * std_out, mean_out * 0.6), target * 1.6):
            reasons.append(f"Output ({output}) jauh lebih tinggi dari histori rata-rata ({round(mean_out)})")
        elif mean_out >= target * 0.5 and output < min(mean_out * 0.35, target * 0.3):
            reasons.append(f"Output ({output}) turun drastis dibanding rata-rata ({round(mean_out)})")
        mean_rej = float(hist_rej.mean())
        if reject > max(mean_rej * 3.0, 10.0) and reject_rate >= 0.15:
            reasons.append(f"Reject ({reject}) melonjak dibanding rata-rata ({round(mean_rej, 1)})")

    if not reasons:
        if pct >= 2.0:
            reasons.append(f"Output ({output}) mencapai {round(pct * 100)}% dari target harian ({target})")
        elif output == 0 and reject == 0:
            reasons.append("Output dan reject keduanya bernilai 0")
        elif reject >= 5 and reject_rate >= 0.25:
            reasons.append(f"Rasio reject sangat tinggi ({reject_rate * 100:.1f}%)")
    return reasons


def check_capaian_anomaly(trainee, proses, output: int, reject: int) -> dict | None:
    """Periksa apakah input (output, reject) terindikasi anomali/salah ketik."""
    reasons = _stat_reasons(trainee, proses, output, reject)
    sumber = "statistik"

    artifact = load_artifact(ANOMALY_MODEL_FILENAME)
    if artifact is not None and proses.target_harian:
        model = artifact.get("per_proses", {}).get(proses.pk) or artifact.get("global")
        if model is not None:
            vec = np.array([_capaian_vector(output, reject, proses.target_harian)], dtype=float)
            is_outlier = int(model.predict(vec)[0]) == -1
            pct, reject_rate = vec[0]
            # Pastikan bukan variasi normal di sekitar target (0.45..1.55 target & reject < 12%).
            if is_outlier and (pct < 0.45 or pct > 1.55 or reject_rate >= 0.12):
                sumber = "scikit-learn"
                if not reasons:
                    reasons.append(
                        f"Pola output ({output}) / reject ({reject}) menyimpang dari data historis proses {proses.nama}"
                    )

    if not reasons:
        return None
    return {"alasan": reasons[:2], "sumber": sumber}
