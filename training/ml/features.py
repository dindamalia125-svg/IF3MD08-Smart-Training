"""Ekstraksi fitur & pemuat artefak model scikit-learn untuk analitik training."""
from __future__ import annotations

from pathlib import Path

import joblib
import numpy as np
from django.conf import settings
from django.utils import timezone

from training.models import Capaian

RISK_FEATURE_NAMES = (
    "mean_pct_target",
    "recent_pct_target",
    "slope_pct_target",
    "cv_output",
    "reject_rate",
    "time_ratio",
    "days_count",
)

_ARTIFACT_CACHE: dict[str, tuple[float, object]] = {}


def get_models_dir() -> Path:
    path = Path(getattr(settings, "ML_MODELS_DIR", Path(settings.BASE_DIR) / "ml_models"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_artifact(filename: str, payload: object) -> Path:
    path = get_models_dir() / filename
    joblib.dump(payload, path)
    _ARTIFACT_CACHE.pop(str(path), None)
    return path


def load_artifact(filename: str):
    path = Path(getattr(settings, "ML_MODELS_DIR", Path(settings.BASE_DIR) / "ml_models")) / filename
    if not path.is_file():
        return None
    key = str(path)
    mtime = path.stat().st_mtime
    cached = _ARTIFACT_CACHE.get(key)
    if cached and cached[0] == mtime:
        return cached[1]
    data = joblib.load(path)
    _ARTIFACT_CACHE[key] = (mtime, data)
    return data


def _linear_slope(values: np.ndarray) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    x = np.arange(n, dtype=float)
    x_centered = x - x.mean()
    denom = float(np.dot(x_centered, x_centered))
    if denom == 0.0:
        return 0.0
    return float(np.dot(x_centered, values - values.mean()) / denom)


def fitur_risiko(outputs, rejects, target_harian, lama_hari: int, maks_hari: int) -> dict:
    """Fitur risiko murni dari deret output & reject harian (urut tanggal). Dipakai DB maupun evaluasi CSV."""
    target = max(float(target_harian or 0), 1.0)
    maks_hari = int(maks_hari or 0)
    time_ratio = min(lama_hari / maks_hari, 2.0) if maks_hari > 0 else 0.0
    threshold = float(getattr(settings, "QUALIFY_THRESHOLD", 0.9))
    days_count = len(outputs)

    if not days_count:
        return {
            "days_count": 0, "mean_pct": 0.0, "recent_pct": 0.0, "slope": 0.0, "cv": 0.0,
            "reject_rate": 0.0, "time_ratio": time_ratio, "lama_hari": lama_hari, "maks_hari": maks_hari,
            "eta_hari": None, "vector": [0.0, 0.0, 0.0, 0.0, 0.0, time_ratio, 0.0],
        }

    outs = np.array([float(x) for x in outputs], dtype=float)
    rej = np.array([float(x) for x in rejects], dtype=float)
    pct_series = outs / target

    mean_pct = float(pct_series.mean())
    recent_pct = float(pct_series[-3:].mean())
    slope = _linear_slope(pct_series)
    mean_out = float(outs.mean())
    cv = float(outs.std() / mean_out) if mean_out > 0 else 0.0
    total_units = float(outs.sum() + rej.sum())
    reject_rate = float(rej.sum() / total_units) if total_units > 0 else 0.0

    eta_hari = None
    if recent_pct < threshold and slope > 0.005:
        eta_hari = max(int(round((threshold - recent_pct) / slope)), 1)

    return {
        "days_count": days_count,
        "mean_pct": mean_pct,
        "recent_pct": recent_pct,
        "slope": slope,
        "cv": cv,
        "reject_rate": reject_rate,
        "time_ratio": time_ratio,
        "lama_hari": lama_hari,
        "maks_hari": maks_hari,
        "eta_hari": eta_hari,
        "vector": [mean_pct, recent_pct, slope, cv, reject_rate, time_ratio, float(days_count)],
    }


def extract_risk_features(pt, capaian_rows=None, as_of_date=None) -> dict:
    """Hitung fitur performa (trainee, proses) dari histori Capaian aktif."""
    if capaian_rows is None:
        qs = Capaian.objects.filter(trainee=pt.trainee, proses=pt.proses, aktif=True)
        if as_of_date is not None:
            qs = qs.filter(tanggal__lte=as_of_date)
        rows = list(qs.order_by("tanggal", "dibuat"))
    else:
        rows = sorted(capaian_rows, key=lambda c: (c.tanggal, c.dibuat))
        if as_of_date is not None:
            rows = [c for c in rows if c.tanggal <= as_of_date]

    ref_date = as_of_date or timezone.localdate()
    lama_hari = max((ref_date - pt.mulai).days, 0)
    return fitur_risiko(
        [c.output for c in rows], [c.reject for c in rows],
        pt.proses.target_harian, lama_hari, pt.proses.durasi_maks_hari,
    )
