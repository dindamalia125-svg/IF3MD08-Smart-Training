from io import BytesIO

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from accounts.models import AuditLog
from training.factories import add_capaian, make_master, make_trainee, make_trainer


class ExportTests(TestCase):
    def setUp(self):
        self.trainer = make_trainer()
        self.client.login(username="trainer_dedi", password="trainer12345")
        shifts, _, self.proses = make_master()
        t = make_trainee(shift=shifts["A"])
        add_capaian(t, self.proses["PRC-001"], [118], self.trainer)  # kemarin
        self.kemarin = (timezone.localdate() - timezone.timedelta(days=1)).isoformat()

    def test_no_data_shows_error(self):
        r = self.client.post(reverse("reports:ekspor"), {"jenis": "harian", "periode_harian": "2020-01-01", "format": "xlsx"})
        self.assertContains(r, "Periode belum dipilih / tidak ada data pada periode ini")

    def test_empty_period_shows_error(self):
        r = self.client.post(reverse("reports:ekspor"), {"jenis": "harian", "periode_harian": "", "format": "xlsx"})
        self.assertContains(r, "Periode belum dipilih")

    def test_xlsx_flow(self):
        data = {"jenis": "harian", "periode_harian": self.kemarin, "format": "xlsx"}
        r = self.client.post(reverse("reports:ekspor"), data, follow=True)
        self.assertContains(r, "Laporan siap diunduh")
        self.assertContains(r, f"rekap_training_{self.kemarin}.xlsx")
        f = self.client.get(reverse("reports:unduh"), {"jenis": "harian", "periode_harian": self.kemarin, "format": "xlsx"})
        ws = load_workbook(BytesIO(f.content)).active
        self.assertEqual([c.value for c in ws[3]], ["Emp No.", "Nama", "Proses", "Output", "Reject", "% Target"])
        self.assertEqual(ws["D4"].value, 118)
        self.assertAlmostEqual(ws["F4"].value, 118 / 120, places=2)
        self.assertTrue(AuditLog.objects.filter(aktivitas="Ekspor laporan").exists())

    def test_pdf_monthly(self):
        periode = self.kemarin[:7]
        f = self.client.get(reverse("reports:unduh"), {"jenis": "bulanan", "periode_bulanan": periode, "format": "pdf"})
        self.assertEqual(f["Content-Type"], "application/pdf")
        self.assertTrue(f.content.startswith(b"%PDF"))


class InsightTests(TestCase):
    def setUp(self):
        from datetime import timedelta

        from training.factories import make_admin
        from training.models import Capaian

        self.admin = make_admin()
        self.trainer = make_trainer()
        shifts, linis, self.proses = make_master()
        t1 = make_trainee("TR-901", "Satu", shifts["A"], linis["Line 1"])
        t2 = make_trainee("TR-902", "Dua", shifts["B"], linis["Line 2"])
        today = timezone.localdate()
        self.start, self.end = today - timedelta(days=9), today
        p1, p2, p3 = self.proses["PRC-001"], self.proses["PRC-002"], self.proses["PRC-003"]

        def catat(trainee, proses, dari, n, output, reject):
            for i in range(n):
                Capaian.objects.create(trainee=trainee, proses=proses, tanggal=dari + timedelta(days=i),
                                       output=output, reject=reject, dicatat_oleh=self.trainer)

        catat(t1, p1, self.start - timedelta(days=10), 10, 60, 5)  # periode pembanding
        catat(t1, p1, self.start, 10, 100, 10)
        catat(t1, p3, self.start, 10, 100, 10)
        catat(t2, p2, self.start, 10, 90, 10)
        catat(t2, p3, self.start, 10, 180, 30)
        self.Capaian = Capaian

    def test_angka_periode_dan_pembanding(self):
        from reports.insights import hitung_insight

        ins = hitung_insight(self.start, self.end)
        self.assertEqual(ins["total"]["baris"], 40)
        self.assertEqual(ins["sebelumnya"]["output"], 600)
        self.assertGreater(ins["perubahan_output_pct"], 0)
        self.assertEqual(ins["proses_terendah"]["nama"], "Inspeksi")  # gabungan 2.800 / (200 x 20) = 70%
        self.assertEqual(ins["lini_reject_tertinggi"]["nama"], "Line 2")
        self.assertTrue(3 <= len(ins["narasi"]) <= 5)
        self.assertTrue(ins["narasi"][0].startswith("Output periode ini"))
        self.assertIn("naik", ins["narasi"][0])
        self.assertIn("Lini dengan reject tertinggi adalah Line 2", " ".join(ins["narasi"]))

    def test_periode_sebelumnya_sepanjang_periode_utama(self):
        from datetime import date

        from reports.insights import periode_sebelumnya

        self.assertEqual(periode_sebelumnya(date(2026, 3, 1), date(2026, 3, 31)),
                         (date(2026, 1, 29), date(2026, 2, 28)))

    def test_tanpa_data_satu_kalimat(self):
        from datetime import date

        from reports.insights import hitung_insight

        ins = hitung_insight(date(2020, 1, 1), date(2020, 1, 10))
        self.assertEqual(len(ins["narasi"]), 1)
        self.assertIn("Belum ada capaian", ins["narasi"][0])

    def test_ekspor_menyertakan_ringkasan(self):
        from reports.services import build_pdf, build_xlsx

        wb = load_workbook(BytesIO(build_xlsx([], "Uji", ["kalimat satu", "kalimat dua"])))
        self.assertIn("Ringkasan", wb.sheetnames)
        self.assertEqual(wb["Ringkasan"]["A2"].value, "kalimat satu")
        self.assertTrue(build_pdf([], "Uji", ["kalimat satu"]).startswith(b"%PDF"))
        self.assertNotIn("Ringkasan", load_workbook(BytesIO(build_xlsx([], "Uji"))).sheetnames)

    def test_dashboard_admin_menampilkan_insight(self):
        self.client.login(username="admin", password="admin12345")
        r = self.client.get(reverse("dashboard:super_admin"), {"periode": self.end.strftime("%Y-%m")})
        self.assertContains(r, "Ringkasan Insight")
