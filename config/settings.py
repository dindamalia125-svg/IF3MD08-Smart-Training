"""Pengaturan Django — Smart Training Analytics Platform (IF3MD08)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-ganti-di-produksi")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "accounts",
    "master",
    "training",
    "dashboard",
    "reports",
    "ai_parser.apps.AiParserConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "accounts.context_processors.navigation",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Database: MySQL/MariaDB (Django 5.1+ butuh MySQL 8.0.11+ atau MariaDB 10.5+).
# Default mengikuti XAMPP/Laragon (root tanpa password di 127.0.0.1:3306); ubah lewat env DB_*.
# Buat database dulu: CREATE DATABASE sta_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": os.environ.get("DB_NAME", "sta_db"),
        "USER": os.environ.get("DB_USER", "root"),
        "PASSWORD": os.environ.get("DB_PASSWORD", ""),
        "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("DB_PORT", "3306"),
        "OPTIONS": {
            "charset": "utf8mb4",
            # XAMPP bawaan tidak mengaktifkan strict mode; Django menyarankan STRICT_TRANS_TABLES.
            "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        },
    }
}

AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "home"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
]

LANGUAGE_CODE = "id"
TIME_ZONE = "Asia/Jakarta"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Modul AI untuk parsing manpower (UC-07). Bila kunci kosong, dipakai parser berbasis aturan (fallback).
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")

# Logging: pesan parser (parsing, panggilan AI, import) tampil di konsol dan disimpan di logs/sta.log.
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"std": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "std"},
        "file": {"class": "logging.handlers.RotatingFileHandler", "formatter": "std",
                 "filename": str(LOG_DIR / "sta.log"), "maxBytes": 1_000_000, "backupCount": 3,
                 "encoding": "utf-8"},
    },
    "loggers": {"ai_parser": {"handlers": ["console", "file"], "level": "INFO", "propagate": False}},
}

# Ambang rekomendasi kualifikasi (UC-10): rata-rata output >= 90% target proses.
QUALIFY_THRESHOLD = float(os.environ.get("QUALIFY_THRESHOLD", "0.9"))
# Peringatan masa training (UC-12): tampil bila lama training >= 90% durasi maksimal.
TRAINING_WARNING_RATIO = float(os.environ.get("TRAINING_WARNING_RATIO", "0.9"))
# Notifikasi finish kontrak (UC-13): kontrak berakhir dalam N hari.
CONTRACT_WARNING_DAYS = int(os.environ.get("CONTRACT_WARNING_DAYS", "30"))

# Direktori penyimpanan model scikit-learn (Fase 1 ML offline).
ML_MODELS_DIR = Path(os.environ.get("ML_MODELS_DIR", BASE_DIR / "ml_models"))
