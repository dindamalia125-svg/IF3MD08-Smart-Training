"""Early warning risiko gagal / terlambat qualified (scikit-learn + fallback statistik)."""
from __future__ import annotations

import numpy as np
from django.conf import settings
from django.utils import timezone
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from training.models import Capaian, ProsesTrainee

from .features import RISK_FEATURE_NAMES, extract_risk_features, load_artifact, save_artifact

RISK_MODEL_FILENAME = "risk_model.joblib"
MIN_TRAINING_SAMPLES = 20
MIN_DAYS_FOR_PREDICTION = 2


def _collect_training_dataset():
    today = timezone.localdate()
    X, y = [], []
    pts = ProsesTrainee.objects.select_related("trainee", "proses").all()
    for pt in pts:
        maks = int(pt.proses.durasi_maks_hari or 0)
        rows = list(
            Capaian.objects.filter(trainee=pt.trainee, proses=pt.proses, aktif=True)
            .order_by("tanggal", "dibuat")
        )
        if pt.status == ProsesTrainee.Status.QUALIFIED:
            eval_date = pt.tanggal_qualified or today
            eligible_rows = [r for r in rows if r.tanggal <= eval_date]
            if len(eligible_rows) < MIN_DAYS_FOR_PREDICTION:
                continue
            # Ambil 80% hari capaian pertama agar model belajar pola sebelum tanggal lulus.
            n_early = max(MIN_DAYS_FOR_PREDICTION, int(len(eligible_rows) * 0.8))
            sample_rows = eligible_rows[:n_early]
            durasi = max((eval_date - pt.mulai).days, 1)
            late = maks > 0 and durasi > maks
            feat = extract_risk_features(pt, capaian_rows=sample_rows, as_of_date=sample_rows[-1].tanggal)
            X.append(feat["vector"])
            y.append(1 if late else 0)
        elif maks > 0 and pt.lama_hari >= maks:
            if len(rows) < MIN_DAYS_FOR_PREDICTION:
                continue
            n_early = max(MIN_DAYS_FOR_PREDICTION, int(len(rows) * 0.8))
            sample_rows = rows[:n_early]
            feat = extract_risk_features(pt, capaian_rows=sample_rows, as_of_date=sample_rows[-1].tanggal)
            X.append(feat["vector"])
            y.append(1)
    return np.array(X, dtype=float), np.array(y, dtype=int)


def train_risk_model(save: bool = True) -> dict:
    """Latih model klasifikasi risiko training dari data historis ProsesTrainee."""
    X, y = _collect_training_dataset()
    n_samples = int(len(y))
    n_classes = int(len(np.unique(y))) if n_samples else 0
    if n_samples < MIN_TRAINING_SAMPLES or n_classes < 2:
        return {
            "trained": False,
            "samples": n_samples,
            "positives": int(y.sum()) if n_samples else 0,
            "reason": (
                f"Data historis belum mencukupi ({n_samples}/{MIN_TRAINING_SAMPLES} sampel, "
                f"{n_classes} kelas); fallback statistik tetap aktif."
            ),
        }

    pipe = Pipeline([
        ("scaler", StandardScaler()),
        ("clf", LogisticRegression(class_weight="balanced", max_iter=500, random_state=42)),
    ])
    pipe.fit(X, y)
    path = None
    if save:
        path = str(save_artifact(RISK_MODEL_FILENAME, {
            "model": pipe,
            "samples": n_samples,
            "features": RISK_FEATURE_NAMES,
        }))
    return {
        "trained": True,
        "samples": n_samples,
        "positives": int(y.sum()),
        "path": path,
    }


def _heuristic_risk_prob(feat: dict) -> float:
    threshold = float(getattr(settings, "QUALIFY_THRESHOLD", 0.9))
    score = 0.0
    gap = max(threshold - feat["mean_pct"], 0.0)
    score += min(gap / max(threshold, 0.1), 1.0) * 0.50

    if feat["recent_pct"] < threshold:
        if feat["slope"] < 0:
            score += min(abs(feat["slope"]) * 3.0, 0.20)
        elif feat["slope"] < 0.01 and feat["days_count"] >= 3:
            score += 0.10

    if feat["reject_rate"] > 0.05:
        score += min((feat["reject_rate"] - 0.05) * 2.0, 0.20)

    if feat["time_ratio"] >= 0.5 and feat["recent_pct"] < threshold:
        score += min((feat["time_ratio"] - 0.4) * 0.45, 0.25)

    return float(max(0.0, min(score, 0.99)))


def _build_reasons(feat: dict) -> list[str]:
    threshold = float(getattr(settings, "QUALIFY_THRESHOLD", 0.9))
    reasons = []
    if feat["recent_pct"] < threshold:
        reasons.append(f"Capaian terakhir {round(feat['recent_pct'] * 100)}% dari target")
    if feat["slope"] < -0.01:
        reasons.append("Tren output harian menurun")
    elif feat["slope"] < 0.005 and feat["recent_pct"] < threshold and feat["days_count"] >= 3:
        reasons.append("Pertumbuhan output stagnan")
    if feat["reject_rate"] >= 0.05:
        reasons.append(f"Rasio reject tinggi ({feat['reject_rate'] * 100:.1f}%)")
    if feat["maks_hari"] > 0 and feat["time_ratio"] >= 0.6 and feat["recent_pct"] < threshold:
        sisa = max(feat["maks_hari"] - feat["lama_hari"], 0)
        reasons.append(f"Sisa durasi training {sisa} hari")
    if not reasons:
        reasons.append("Performa stabil mendekati target")
    return reasons[:3]


def predict_proses_risk(pt, capaian_rows=None) -> dict | None:
    """Prediksi risiko gagal/terlambat qualified untuk satu ProsesTrainee."""
    feat = extract_risk_features(pt, capaian_rows=capaian_rows)
    if feat["days_count"] < MIN_DAYS_FOR_PREDICTION:
        return None

    artifact = load_artifact(RISK_MODEL_FILENAME)
    if artifact is not None:
        model = artifact["model"]
        prob = float(model.predict_proba([feat["vector"]])[0][1])
        sumber = "scikit-learn"
    else:
        prob = _heuristic_risk_prob(feat)
        sumber = "statistik"

    skor = int(round(prob * 100))
    if skor >= 70:
        level, label = "tinggi", "Risiko Tinggi"
    elif skor >= 45:
        level, label = "sedang", "Perlu Pantauan"
    else:
        level, label = "rendah", "On-Track"

    return {
        "pt": pt,
        "skor": skor,
        "level": level,
        "label": label,
        "alasan": _build_reasons(feat),
        "sumber": sumber,
        "mean_pct": round(feat["mean_pct"] * 100),
        "recent_pct": round(feat["recent_pct"] * 100),
        "reject_pct": round(feat["reject_rate"] * 100, 1),
        "hari": feat["days_count"],
        "eta_hari": feat["eta_hari"],
    }


def collect_active_risks() -> list[dict]:
    """Kumpulkan daftar trainee TRAINING yang terdeteksi berisiko (tinggi/sedang)."""
    pts = list(
        ProsesTrainee.objects.filter(status=ProsesTrainee.Status.TRAINING)
        .select_related("trainee", "trainee__shift", "trainee__lini", "proses")
    )
    if not pts:
        return []
    trainee_ids = {pt.trainee_id for pt in pts}
    proses_ids = {pt.proses_id for pt in pts}
    grouped: dict[tuple[int, int], list] = {}
    for c in Capaian.objects.filter(aktif=True, trainee_id__in=trainee_ids, proses_id__in=proses_ids):
        grouped.setdefault((c.trainee_id, c.proses_id), []).append(c)

    risks = []
    for pt in pts:
        pred = predict_proses_risk(pt, capaian_rows=grouped.get((pt.trainee_id, pt.proses_id), []))
        if pred and pred["level"] in ("tinggi", "sedang"):
            risks.append(pred)
    risks.sort(key=lambda r: (-r["skor"], -r["reject_pct"]))
    return risks
