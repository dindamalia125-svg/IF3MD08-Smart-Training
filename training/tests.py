from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditLog
from training.ai_parser import parse_manpower
from training.factories import add_capaian, make_admin, make_master, make_trainee, make_trainer
from training.ml import check_capaian_anomaly, collect_active_risks, predict_proses_risk, train_anomaly_models, train_risk_model
from training.models import Capaian, ProsesTrainee, Sertifikat, Trainee


class Base(TestCase):
    def setUp(self):
        make_admin()
        self.trainer = make_trainer()
        self.shifts, self.linis, self.proses = make_master()
        self.client.login(username="trainer_dedi", password="trainer12345")


class ParserTests(Base):
    def test_rule_based_parser(self):
        rows = parse_manpower("Andi Pratama - TR-0142 - A\nMaya Putri, TR-0098, b\n1. Rudi Hartono | TR-0177 | 3x2\nSiti ???", ["A", "B", "3x2"])
        self.assertEqual([(r["nama"], r["emp_no"], r["shift"]) for r in rows[:3]],
                         [("Andi Pratama", "TR-0142", "A"), ("Maya Putri", "TR-0098", "B"), ("Rudi Hartono", "TR-0177", "3x2")])
        self.assertEqual(rows[3]["emp_no"], "")


class ManpowerTests(Base):
    def test_empty_text(self):
        r = self.client.post(reverse("training:manpower"), {"action": "proses", "teks": "   "})
        self.assertContains(r, "Teks kosong")

    def test_parse_marks_failed_and_duplicate_rows(self):
        make_trainee("TR-0098", "Maya Lama", self.shifts["B"])
        teks = "Andi Pratama - TR-0142 - A\nMaya Putri - TR-0098 - B\nSiti ???"
        r = self.client.post(reverse("training:manpower"), {"action": "proses", "teks": teks})
        self.assertContains(r, "Emp No. sudah ada (duplikat), baris ditolak")
        self.assertContains(r, "AI gagal memisahkan baris")

    def test_save_only_valid_rows(self):
        make_trainee("TR-0098", "Maya Lama", self.shifts["B"])
        data = {"action": "simpan", "nama": ["Andi Pratama", "Maya Putri", "Rudi", "Dobel"],
                "emp_no": ["TR-0142", "TR-0098", "TR-0177", "TR-0142"], "shift": ["A", "B", "3x2", "A"]}
        r = self.client.post(reverse("training:manpower"), data)
        self.assertContains(r, "2 baris berhasil disimpan, 2 baris ditolak")
        self.assertEqual(Trainee.objects.count(), 3)
        self.assertEqual(Trainee.objects.get(emp_no="TR-0098").nama, "Maya Lama")
        self.assertTrue(AuditLog.objects.filter(aktivitas="Parsing manpower").exists())


class CapaianTests(Base):
    def setUp(self):
        super().setUp()
        self.t = make_trainee(shift=self.shifts["A"], lini=self.linis["Line 2"])
        self.url = reverse("training:capaian")
        self.data = {"trainee": self.t.pk, "proses": self.proses["PRC-001"].pk, "tanggal": "2026-10-10",
                     "output": 118, "reject": 2}

    def test_save_and_audit(self):
        r = self.client.post(self.url, self.data, follow=True)
        self.assertContains(r, "Capaian tersimpan, riwayat sebelumnya tidak dihapus")
        self.assertEqual(Capaian.objects.filter(aktif=True).count(), 1)
        self.assertTrue(ProsesTrainee.objects.filter(trainee=self.t).exists())
        self.assertTrue(AuditLog.objects.filter(aktivitas="Input data", keterangan__contains="output 118").exists())

    def test_negative_and_non_numeric_rejected(self):
        for bad in ({"output": -5}, {"output": "abc"}, {"reject": ""}):
            r = self.client.post(self.url, {**self.data, **bad})
            self.assertContains(r, "Isian wajib berupa angka dan tidak negatif")
        self.assertEqual(Capaian.objects.count(), 0)

    def test_overwrite_requires_confirmation_and_keeps_history(self):
        self.client.post(self.url, self.data)
        r = self.client.post(self.url, {**self.data, "output": 125})
        self.assertContains(r, "sudah ada. Timpa data?")
        self.assertEqual(Capaian.objects.count(), 1)
        self.client.post(self.url, {**self.data, "output": 125, "timpa": "1"})
        self.assertEqual(Capaian.objects.count(), 2)  # riwayat lama tidak dihapus
        self.assertEqual(Capaian.objects.get(aktif=True).output, 125)
        self.assertFalse(Capaian.objects.get(aktif=False).aktif)


class SearchTests(Base):
    def setUp(self):
        super().setUp()
        self.a = make_trainee("TR-0142", "Andi Pratama", self.shifts["A"], self.linis["Line 2"])
        make_trainee("TR-0188", "Andi Saputra", self.shifts["B"])

    def test_not_found(self):
        r = self.client.get(reverse("training:penelusuran"), {"q": "zzz"})
        self.assertContains(r, "Data trainee tidak ditemukan")

    def test_exact_emp_no_goes_to_profile(self):
        r = self.client.get(reverse("training:penelusuran"), {"q": "TR-0142"})
        self.assertEqual(r.status_code, 302)
        r = self.client.get(r["Location"])
        self.assertContains(r, "Riwayat Shift")
        self.assertContains(r, "Andi Pratama")

    def test_multiple_results_list(self):
        r = self.client.get(reverse("training:penelusuran"), {"q": "Andi"})
        self.assertContains(r, "2 trainee cocok")


class EvaluasiTests(Base):
    def setUp(self):
        super().setUp()
        self.t = make_trainee("TR-0142", "Andi Pratama", self.shifts["A"], self.linis["Line 2"])
        add_capaian(self.t, self.proses["PRC-001"], [114] * 5, self.trainer)   # 95% -> qualified
        add_capaian(self.t, self.proses["PRC-003"], [140] * 5, self.trainer)   # 70% -> belum
        self.url = reverse("training:evaluasi", args=[self.t.pk])
        self.pt_ok = ProsesTrainee.objects.get(trainee=self.t, proses=self.proses["PRC-001"])
        self.pt_no = ProsesTrainee.objects.get(trainee=self.t, proses=self.proses["PRC-003"])

    def test_ai_recommendation(self):
        r = self.client.get(self.url)
        self.assertContains(r, "Qualified")
        self.assertContains(r, "Belum qualified")
        self.assertContains(r, "Rekomendasi AI dievaluasi")

    def test_print_when_approved_creates_certificate_and_pdf(self):
        r = self.client.post(self.url, {"action": "cetak", f"verifikasi_{self.pt_ok.pk}": "setuju",
                                        f"verifikasi_{self.pt_no.pk}": "setuju"}, follow=True)
        self.assertContains(r, "Sertifikat berhasil dibuat")
        self.assertEqual(Sertifikat.objects.count(), 1)  # hanya proses qualified
        self.pt_ok.refresh_from_db()
        self.assertEqual(self.pt_ok.status, "QUALIFIED")
        self.assertTrue(AuditLog.objects.filter(aktivitas="Cetak sertifikat").exists())
        cert = Sertifikat.objects.get()
        self.assertTrue(cert.nomor.startswith("CERT-"))
        pdf = self.client.get(reverse("training:sertifikat_pdf"), {"ids": cert.pk})
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(b"".join(pdf.streaming_content).startswith(b"%PDF"))

    def test_not_approved_or_not_qualified_prints_nothing(self):
        r = self.client.post(self.url, {"action": "cetak", f"verifikasi_{self.pt_ok.pk}": "tidak",
                                        f"verifikasi_{self.pt_no.pk}": "setuju"})
        self.assertContains(r, "tombol Cetak Sertifikat dinonaktifkan")
        self.assertEqual(Sertifikat.objects.count(), 0)

    def test_pdf_failure_rolls_back(self):
        with mock.patch("training.views.build_certificates_pdf", side_effect=RuntimeError("boom")):
            r = self.client.post(self.url, {"action": "cetak", f"verifikasi_{self.pt_ok.pk}": "setuju"})
        self.assertContains(r, "Gagal membuat PDF sertifikat. Silakan coba lagi.")
        self.assertEqual(Sertifikat.objects.count(), 0)
        self.pt_ok.refresh_from_db()
        self.assertEqual(self.pt_ok.status, "TRAINING")
        # mencoba lagi berhasil
        r = self.client.post(self.url, {"action": "cetak", f"verifikasi_{self.pt_ok.pk}": "setuju"}, follow=True)
        self.assertContains(r, "Sertifikat berhasil dibuat")


class PenelusuranListTests(Base):
    def setUp(self):
        super().setUp()
        self.a = make_trainee("TR-0142", "Andi Pratama", self.shifts["A"], self.linis["Line 2"])
        self.b = make_trainee("TR-0098", "Maya Putri", self.shifts["B"])

    def test_empty_query_lists_all_trainees(self):
        r = self.client.get(reverse("training:penelusuran"))
        self.assertContains(r, "Seluruh karyawan (2)")
        self.assertContains(r, "Andi Pratama")
        self.assertContains(r, "Maya Putri")

    def test_change_shift_updates_history_and_audit(self):
        r = self.client.post(reverse("training:trainee_shift_update", args=[self.a.pk]),
                             {"shift": self.shifts["C"].pk, "next": reverse("training:penelusuran")}, follow=True)
        self.assertContains(r, "diubah dari A ke C")
        self.a.refresh_from_db()
        self.assertEqual(self.a.shift.kode, "C")
        self.assertEqual(self.a.riwayat_shift.filter(selesai__isnull=True).count(), 1)
        self.assertEqual(self.a.riwayat_shift.count(), 2)
        self.assertTrue(AuditLog.objects.filter(objek="Shift trainee", keterangan__contains="A → C").exists())

    def test_invalid_shift_rejected(self):
        r = self.client.post(reverse("training:trainee_shift_update", args=[self.a.pk]), {"shift": 9999}, follow=True)
        self.assertContains(r, "Pilih shift yang valid")
        self.a.refresh_from_db()
        self.assertEqual(self.a.shift.kode, "A")

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(reverse("training:trainee_shift_update", args=[self.a.pk])).status_code, 405)


class MLRiskTests(Base):
    def test_fallback_risk_and_min_days_guard(self):
        with TemporaryDirectory() as tmp, override_settings(ML_MODELS_DIR=Path(tmp)):
            t_low = make_trainee("TR-301", "Budi Berisiko", self.shifts["A"], self.linis["Line 1"])
            add_capaian(t_low, self.proses["PRC-001"], [55, 62, 70, 75], self.trainer, reject=12)
            pt_low = ProsesTrainee.objects.get(trainee=t_low, proses=self.proses["PRC-001"])

            t_ok = make_trainee("TR-302", "Sari Lancar", self.shifts["A"], self.linis["Line 1"])
            add_capaian(t_ok, self.proses["PRC-001"], [118, 116, 115, 112], self.trainer, reject=1)
            pt_ok = ProsesTrainee.objects.get(trainee=t_ok, proses=self.proses["PRC-001"])

            t_new = make_trainee("TR-303", "Baru Masuk", self.shifts["A"])
            ProsesTrainee.objects.create(trainee=t_new, proses=self.proses["PRC-001"], mulai=timezone.localdate())

            res_low = predict_proses_risk(pt_low)
            res_ok = predict_proses_risk(pt_ok)
            self.assertIsNotNone(res_low)
            self.assertEqual(res_low["sumber"], "statistik")
            self.assertIn(res_low["level"], ("tinggi", "sedang"))
            self.assertEqual(res_ok["level"], "rendah")
            self.assertIsNone(predict_proses_risk(ProsesTrainee.objects.get(trainee=t_new)))

            active_ids = [r["pt"].pk for r in collect_active_risks()]
            self.assertIn(pt_low.pk, active_ids)
            self.assertNotIn(pt_ok.pk, active_ids)

            resp = self.client.get(reverse("training:trainee_profil", args=[t_low.pk]))
            self.assertContains(resp, res_low["label"])

    def test_sklearn_risk_model_trains_and_predicts(self):
        today = timezone.localdate()
        p = self.proses["PRC-001"]  # target 120, maks 14 hari
        for i in range(12):
            t = make_trainee(f"TR-OK-{i}", f"Lulus {i}", self.shifts["A"], self.linis["Line 1"])
            add_capaian(t, p, [118, 116, 115, 112, 110], self.trainer, reject=1)
            pt = ProsesTrainee.objects.get(trainee=t, proses=p)
            pt.mulai = today - timedelta(days=8)
            pt.status = ProsesTrainee.Status.QUALIFIED
            pt.tanggal_qualified = today - timedelta(days=1)
            pt.save()
        for i in range(10):
            t = make_trainee(f"TR-LATE-{i}", f"Telat {i}", self.shifts["B"], self.linis["Line 2"])
            add_capaian(t, p, [55, 58, 62, 65, 68], self.trainer, reject=12)
            pt = ProsesTrainee.objects.get(trainee=t, proses=p)
            pt.mulai = today - timedelta(days=20)
            pt.save()

        with TemporaryDirectory() as tmp, override_settings(ML_MODELS_DIR=Path(tmp)):
            res = train_risk_model(save=True)
            self.assertTrue(res["trained"])
            self.assertEqual(res["samples"], 22)

            probe_bad = make_trainee("TR-PROBE-1", "Uji Berisiko", self.shifts["B"])
            add_capaian(probe_bad, p, [52, 56, 60, 64], self.trainer, reject=14)
            pred_bad = predict_proses_risk(ProsesTrainee.objects.get(trainee=probe_bad, proses=p))

            probe_good = make_trainee("TR-PROBE-2", "Uji Bagus", self.shifts["A"])
            add_capaian(probe_good, p, [119, 117, 115, 113], self.trainer, reject=1)
            pred_good = predict_proses_risk(ProsesTrainee.objects.get(trainee=probe_good, proses=p))

            self.assertEqual(pred_bad["sumber"], "scikit-learn")
            self.assertEqual(pred_good["sumber"], "scikit-learn")
            self.assertGreater(pred_bad["skor"], pred_good["skor"])


class MLAnomalyTests(Base):
    def setUp(self):
        super().setUp()
        self.t = make_trainee("TR-401", "Agus Santoso", self.shifts["A"], self.linis["Line 1"])
        self.p = self.proses["PRC-001"]  # target 120
        add_capaian(self.t, self.p, [118, 120, 116, 121, 119], self.trainer, reject=2)
        self.url = reverse("training:capaian")

    def test_anomaly_confirmation_flow_in_capaian_view(self):
        with TemporaryDirectory() as tmp, override_settings(ML_MODELS_DIR=Path(tmp)):
            payload = {"trainee": self.t.pk, "proses": self.p.pk, "tanggal": "2026-10-15", "output": 950, "reject": 2}
            r = self.client.post(self.url, payload)
            self.assertContains(r, "Anomali Terdeteksi")
            self.assertEqual(Capaian.objects.filter(tanggal="2026-10-15").count(), 0)

            r2 = self.client.post(self.url, {**payload, "konfirmasi_anomali": "1"}, follow=True)
            self.assertContains(r2, "Capaian tersimpan")
            self.assertEqual(Capaian.objects.filter(tanggal="2026-10-15", output=950).count(), 1)
            self.assertTrue(AuditLog.objects.filter(aktivitas="Input data", keterangan__contains="anomali dikonfirmasi").exists())

    def test_isolation_forest_trains_and_flags_outlier(self):
        for i in range(25):
            t_extra = make_trainee(f"TR-AN-{i}", f"Normal {i}", self.shifts["A"])
            add_capaian(t_extra, self.p, [118 + (i % 5)], self.trainer, reject=1 + (i % 2))

        with TemporaryDirectory() as tmp, override_settings(ML_MODELS_DIR=Path(tmp)):
            res = train_anomaly_models(save=True)
            self.assertTrue(res["trained"])
            self.assertGreaterEqual(res["per_proses"], 1)

            self.assertIsNone(check_capaian_anomaly(self.t, self.p, 120, 2))
            outlier = check_capaian_anomaly(self.t, self.p, 40, 25)
            self.assertIsNotNone(outlier)
            self.assertEqual(outlier["sumber"], "scikit-learn")

    def test_train_ai_models_command(self):
        with TemporaryDirectory() as tmp, override_settings(ML_MODELS_DIR=Path(tmp)):
            call_command("train_ai_models")
