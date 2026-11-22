from django.urls import reverse

from django.utils import timezone

SUPER_ADMIN_NAV = [
    ("Dashboard", "dashboard:super_admin", "/dashboard/admin/"),
    ("Manajemen Pengguna", "accounts:user_list", "/pengguna/"),
    ("Manpower Data", "ai_parser:manpower_list", "/manpower/"),
    ("Manpower Loading", "ai_parser:loading", "/manpower/loading/"),
    ("Master Proses", "master:proses_list", "/master/proses/"),
    ("Master Shift & Lini", "master:shift_lini", "/master/shift-lini/"),
    ("Audit Log", "accounts:audit_log", "/audit-log/"),
]
TRAINER_NAV = [
    ("Dashboard", "dashboard:trainer", "/dashboard/trainer/"),
    ("Input Manpower (AI)", "training:manpower", "/trainer/manpower/"),
    ("Manpower Data", "ai_parser:manpower_list", "/manpower/"),
    ("Manpower Loading", "ai_parser:loading", "/manpower/loading/"),
    ("Input Capaian", "training:capaian", "/trainer/capaian/"),
    ("Penelusuran Trainee", "training:penelusuran", "/trainer/penelusuran/"),
    ("Sertifikat", "training:sertifikat", "/trainer/sertifikat/"),
    ("Laporan", "reports:ekspor", "/laporan/"),
]


def navigation(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    items = SUPER_ADMIN_NAV if user.is_super_admin else TRAINER_NAV
    path = request.path
    nav = []
    for label, name, prefix in items:
        # Dashboard dan menu lain dianggap aktif bila path diawali prefix; trainee/profil dianggap "Penelusuran".
        active = path.startswith(prefix)
        if prefix == "/manpower/" and path.startswith("/manpower/loading/"):
            active = False  # Manpower Loading punya menu sendiri
        if prefix == "/trainer/penelusuran/" and path.startswith("/trainer/trainee/") and "evaluasi" not in path:
            active = True
        if prefix == "/trainer/sertifikat/" and "evaluasi" in path:
            active = True
        nav.append({"label": label, "url": reverse(name), "active": active})
    return {"nav_items": nav, "now": timezone.localtime()}
