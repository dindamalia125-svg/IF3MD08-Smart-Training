from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from training.factories import add_capaian, make_admin, make_master, make_trainee, make_trainer
from training.models import ProsesTrainee


class SuperAdminDashboardTests(TestCase):
    def setUp(self):
        make_admin()
        self.client.login(username="admin", password="admin12345")

    def test_empty_dashboard(self):
        r = self.client.get(reverse("dashboard:super_admin"))
        self.assertContains(r, "Belum ada data pelatihan")

    def test_dashboard_with_data(self):
        shifts, linis, proses = make_master()
        t = make_trainee(shift=shifts["A"])
        add_capaian(t, proses["PRC-001"], [100, 110, 120])
        r = self.client.get(reverse("dashboard:super_admin"))
        self.assertContains(r, "Total Trainee")
        self.assertContains(r, "chartHarian")
        self.assertEqual(r.context["kpi"]["total"], 1)

    def test_trainer_cannot_open(self):
        make_trainer()
        self.client.logout()
        self.client.login(username="trainer_dedi", password="trainer12345")
        self.assertEqual(self.client.get(reverse("dashboard:super_admin")).status_code, 302)


class TrainerDashboardTests(TestCase):
    def setUp(self):
        make_trainer()
        self.client.login(username="trainer_dedi", password="trainer12345")
        self.shifts, self.linis, self.proses = make_master()

    def test_empty_shows_no_notifications(self):
        r = self.client.get(reverse("dashboard:trainer"))
        self.assertContains(r, "Tidak ada peringatan")
        self.assertContains(r, "Tidak ada notifikasi")
        self.assertEqual(r.context["bell"], 0)

    def test_training_warning_near_limit_only(self):
        today = timezone.localdate()
        near = make_trainee("TR-1", "Dekat", self.shifts["A"])
        far = make_trainee("TR-2", "Jauh", self.shifts["A"])
        ProsesTrainee.objects.create(trainee=near, proses=self.proses["PRC-001"], mulai=today - timedelta(days=13))  # 13/14
        ProsesTrainee.objects.create(trainee=far, proses=self.proses["PRC-001"], mulai=today - timedelta(days=3))
        r = self.client.get(reverse("dashboard:trainer"))
        self.assertContains(r, "Dekat")
        self.assertNotContains(r, "Jauh")
        self.assertContains(r, "93% · hampir batas")

    def test_contract_notification_30_days(self):
        today = timezone.localdate()
        make_trainee("EM-1", "Segera Habis", self.shifts["A"], self.linis["Line 2"], kontrak_berakhir=today + timedelta(days=10))
        make_trainee("EM-2", "Masih Lama", self.shifts["A"], kontrak_berakhir=today + timedelta(days=90))
        r = self.client.get(reverse("dashboard:trainer"))
        self.assertContains(r, "Segera Habis")
        self.assertNotContains(r, "Masih Lama")
        self.assertContains(r, "Line 2 · Gedung A Lt.2")

    def test_ai_early_warning_panel(self):
        with TemporaryDirectory() as tmp, override_settings(ML_MODELS_DIR=Path(tmp)):
            risk_t = make_trainee("TR-RISK", "Operator Berisiko", self.shifts["A"], self.linis["Line 1"])
            add_capaian(risk_t, self.proses["PRC-001"], [55, 60, 68, 74], reject=12)
            r = self.client.get(reverse("dashboard:trainer"))
            self.assertContains(r, "Early Warning Risiko Training (AI)")
            self.assertContains(r, "Operator Berisiko")
            self.assertEqual(r.context["bell"], 0)

    def test_peringatan_masa_training_10_per_halaman(self):
        today = timezone.localdate()
        for i in range(12):
            t = make_trainee(f"TR-W{i:02d}", f"Peringatan {i:02d}", self.shifts["A"])
            ProsesTrainee.objects.create(trainee=t, proses=self.proses["PRC-001"], mulai=today - timedelta(days=13))
        r = self.client.get(reverse("dashboard:trainer"))
        self.assertEqual(len(r.context["warnings"]), 10)
        self.assertContains(r, "Perhatian: 12 operator")
        self.assertContains(r, "Menampilkan 1–10 dari 12 peringatan")
        self.assertContains(r, 'href="?page_risiko=1&page=2#masa-training"')
        self.assertEqual(r.context["kpi"]["dekat_batas"], 12)

        r2 = self.client.get(reverse("dashboard:trainer"), {"page": 2})
        self.assertEqual(len(r2.context["warnings"]), 2)
        self.assertContains(r2, "Menampilkan 11–12 dari 12 peringatan")

    def test_early_warning_risiko_10_per_halaman_terpisah(self):
        with TemporaryDirectory() as tmp, override_settings(ML_MODELS_DIR=Path(tmp)):
            for i in range(12):
                t = make_trainee(f"TR-R{i:02d}", f"Berisiko {i:02d}", self.shifts["A"], self.linis["Line 1"])
                add_capaian(t, self.proses["PRC-001"], [55, 60, 68, 74], reject=12)
            r = self.client.get(reverse("dashboard:trainer"))
            self.assertEqual(len(r.context["ai_risks"]), 10)
            self.assertContains(r, "Deteksi dini: 12 trainee")
            self.assertContains(r, "Menampilkan 1–10 dari 12 trainee berisiko")
            self.assertContains(r, 'href="?page=1&page_risiko=2#risiko-training"')

            r2 = self.client.get(reverse("dashboard:trainer"), {"page_risiko": 2})
            self.assertEqual(len(r2.context["ai_risks"]), 2)
            self.assertEqual(r2.context["page"].number, 1)  # tabel peringatan tidak ikut pindah halaman
