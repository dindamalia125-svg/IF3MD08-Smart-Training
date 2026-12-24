"""Model klasifikasi header kolom (scikit-learn), pengganti pemetaan header oleh API AI.

Metode: teks header -> preprocessing (huruf kecil, buang tanda baca berlebih) -> TF-IDF n-gram
karakter (2-4, `char_wb`) -> Logistic Regression multikelas. N-gram karakter dipilih karena header
sangat pendek dan sering disingkat atau salah ketik ("Emp.No", "Employe Nmae"), sehingga potongan
huruf lebih informatif daripada kata utuh.

Pemakaian di parser: `map_headers(labels)` -> {indeks: field}. Hanya prediksi dengan probabilitas
>= AMBANG yang dipakai, kelas `abaikan` dibuang, dan satu field hanya untuk satu kolom (probabilitas
tertinggi). Semua keputusan data tetap dibuat aturan di word_parser dan dikonfirmasi pengguna.

Model dilatih ulang dengan `python manage.py latih_model_header` (menyimpan model, dataset, dan
laporan evaluasi). Bila file model tidak ada atau tidak cocok dengan versi scikit-learn, model
dilatih otomatis di memori dari dataset sintetis (deterministik, < 2 detik).
"""
import logging
import re
from functools import lru_cache
from pathlib import Path

from .header_dataset import ABAIKAN, FIELDS, build_dataset

logger = logging.getLogger(__name__)

ARTEFAK_DIR = Path(__file__).resolve().parent / "artefak"
MODEL_PATH = ARTEFAK_DIR / "model_header.joblib"
AMBANG = 0.45  # probabilitas minimum agar prediksi dipakai


def normalisasi(teks):
    teks = str(teks or "").lower().replace("\n", " ")
    teks = re.sub(r"[^a-z0-9/#]+", " ", teks)
    return re.sub(r"\s+", " ", teks).strip()


def build_pipeline():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline

    return Pipeline([
        ("tfidf", TfidfVectorizer(preprocessor=normalisasi, analyzer="char_wb", ngram_range=(2, 4), sublinear_tf=True)),
        ("clf", LogisticRegression(C=10, max_iter=2000, class_weight="balanced")),
    ])


def latih(rows=None):
    rows = rows if rows is not None else build_dataset()
    model = build_pipeline()
    model.fit([r[0] for r in rows], [r[1] for r in rows])
    return model


def _baseline(teks):
    """Baseline pembanding: kamus alias persis milik word_parser (tanpa ML)."""
    from ai_parser.word_parser import ALIASES, canonical
    return ALIASES.get(canonical(teks), ABAIKAN)


def evaluasi(rows=None, test_size=0.25, seed=2026):
    """Bagi data per frasa dasar (frasa uji tidak pernah dilihat saat latih), latih, lalu bandingkan
    model dengan baseline kamus alias. Mengembalikan dict metrik + laporan per kelas."""
    from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
    from sklearn.model_selection import GroupShuffleSplit

    rows = rows if rows is not None else build_dataset()
    X = [r[0] for r in rows]
    y = [r[1] for r in rows]
    groups = [r[2] for r in rows]
    tr, te = next(GroupShuffleSplit(n_splits=1, test_size=test_size, random_state=seed).split(X, y, groups))
    model = latih([rows[i] for i in tr])
    X_te, y_te = [X[i] for i in te], [y[i] for i in te]
    pred = list(model.predict(X_te))
    base = [_baseline(t) for t in X_te]
    labels = list(FIELDS) + [ABAIKAN]
    return {
        "jumlah_data": len(rows), "jumlah_latih": len(tr), "jumlah_uji": len(te),
        "frasa_uji": sorted({groups[i] for i in te}),
        "model": {"akurasi": accuracy_score(y_te, pred), "f1_makro": f1_score(y_te, pred, average="macro")},
        "baseline_aturan": {"akurasi": accuracy_score(y_te, base), "f1_makro": f1_score(y_te, base, average="macro")},
        "laporan_kelas": classification_report(y_te, pred, labels=labels, zero_division=0),
        "label": labels,
        "confusion_matrix": confusion_matrix(y_te, pred, labels=labels).tolist(),
    }


@lru_cache(maxsize=1)
def get_model():
    if MODEL_PATH.exists():
        try:
            import warnings

            import joblib
            from sklearn.exceptions import InconsistentVersionWarning
            with warnings.catch_warnings():
                warnings.simplefilter("error", InconsistentVersionWarning)
                return joblib.load(MODEL_PATH)
        except Exception as exc:  # versi scikit-learn berbeda / file rusak -> latih ulang di memori
            logger.warning("Model header di %s tidak bisa dimuat (%s); melatih ulang di memori.", MODEL_PATH, exc)
    return latih()


def prediksi(labels):
    """list teks -> list (field, probabilitas) per teks."""
    model = get_model()
    proba = model.predict_proba([str(t) for t in labels])
    kelas = list(model.classes_)
    return [(str(kelas[row.argmax()]), float(row.max())) for row in proba]


def map_headers(labels, ambang=AMBANG):
    """list teks header -> {indeks: field}. Kosong bila tidak ada prediksi yang cukup yakin."""
    kandidat = {}
    for i, (field, p) in enumerate(prediksi(labels)):
        if field == ABAIKAN or p < ambang or not normalisasi(labels[i]):
            continue
        if field not in kandidat or p > kandidat[field][1]:  # satu field untuk satu kolom
            kandidat[field] = (i, p)
    return {i: field for field, (i, _) in kandidat.items()}
