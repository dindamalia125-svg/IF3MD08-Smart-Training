from datetime import date, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditLog
from ai_parser.models import Manpower
from master.models import Lini, Proses, Shift
from training.ai_parser import parse_manpower
from training.factories import add_capaian, make_admin, make_master, make_trainee, make_trainer
from training.ml import check_capaian_anomaly, collect_active_risks, predict_proses_risk, train_anomaly_models, train_risk_model
from training.models import Capaian, ProsesTrainee, Sertifikat, Trainee
from training.pdf import build_certificates_pdf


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



class SeedDemoTests(TestCase):
    def seed(self, *args):
        call_command("seed_demo", *args, stdout=StringIO())

    def test_seed_mengisi_manpower_dan_master_proses(self):
        self.seed()
        self.assertEqual(Proses.objects.count(), 29)
        self.assertEqual(Manpower.objects.count(), 583)
        self.assertEqual(Trainee.objects.count(), 0)
        self.assertEqual(Capaian.objects.count(), 0)
        self.assertEqual(Sertifikat.objects.count(), 0)
        self.assertFalse(Proses.objects.filter(kode__startswith="PRC-").exists())
        self.assertEqual(sorted(Lini.objects.values_list("nama", flat=True)), ["Line 1", "Line 2", "Line 3", "WIP"])
        self.assertEqual(sorted(Shift.objects.values_list("kode", flat=True)),
                         sorted(["A(3X2)", "B(3X2)", "C(3X2)", "A(7to7)", "B(7to7)", "N", "A(5X2)", "B(5X2)"]))
        # shift di manpower harus berupa kode master Shift (halaman Manpower menolak nilai lain)
        self.assertLessEqual(set(Manpower.objects.values_list("shift", flat=True)), set(Shift.objects.values_list("kode", flat=True)))
        from ai_parser.models import Penempatan
        self.assertEqual(Penempatan.objects.count(), 760)
        self.assertEqual(Penempatan.objects.exclude(manpower=None).count(), 568)

    def test_supervisor_mengikuti_shift(self):
        self.seed()
        for huruf in "ABCN":
            spv = set(Manpower.objects.filter(shift__startswith=huruf)
                      .exclude(position__in=["Supervisor", "Ass. Supervisor", "Section Head", "Division Head"])
                      .values_list("supervisor", flat=True))
            self.assertEqual(len(spv), 1, f"shift {huruf} punya lebih dari satu supervisor: {spv}")

    def test_tanpa_akun_dan_akun_lama_tidak_ditimpa(self):
        from accounts.models import User
        User.objects.create_user(username="superadmin", password="rahasia-saya", role=User.Role.SUPER_ADMIN)
        self.seed("--tanpa-akun")
        self.assertFalse(User.objects.filter(username="trainer_dedi").exists())
        self.seed()  # tanpa flag: akun yang sudah ada tidak ditimpa passwordnya
        self.assertTrue(User.objects.get(username="superadmin").check_password("rahasia-saya"))
        coiling = Proses.objects.get(nama="Coiling")
        self.assertEqual((coiling.target_harian, coiling.durasi_maks_hari), (2000, 90))

    def test_seed_aman_diulang(self):
        self.seed()
        self.seed()
        self.assertEqual(Proses.objects.count(), 29)
        self.assertEqual(Manpower.objects.count(), 583)

    def test_reset_menghapus_data_demo_lama(self):
        _, _, proses = make_master()
        t = make_trainee("TR-0142", "Andi Pratama")
        add_capaian(t, proses["PRC-001"], [100])
        self.seed("--reset")
        self.assertEqual(Trainee.objects.count(), 0)
        self.assertEqual(Capaian.objects.count(), 0)
        self.assertEqual(Proses.objects.count(), 29)
        self.assertFalse(Shift.objects.filter(kode="3x2").exists())


class DataSintetisTests(TestCase):
    """Generator data training sintetis (training/sintetis.py, perintah buat_capaian_sintetis)."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=StringIO())
        call_command("buat_capaian_sintetis", stdout=StringIO())

    def test_volume_and_invariants(self):
        from django.db.models import F
        from django.utils import timezone
        self.assertGreater(Trainee.objects.count(), 500)
        self.assertGreater(Capaian.objects.count(), 10000)
        self.assertFalse(Capaian.objects.filter(reject__gt=F("output")).exists())
        self.assertFalse(Capaian.objects.filter(tanggal__gte=timezone.localdate()).exists())
        self.assertTrue(all(d.weekday() < 5 for d in Capaian.objects.values_list("tanggal", flat=True)[:2000]))
        self.assertFalse(ProsesTrainee.objects.filter(status="QUALIFIED", tanggal_qualified=None).exists())

    def test_old_trainings_are_finished(self):
        from datetime import timedelta
        from django.utils import timezone
        batas = timezone.localdate() - timedelta(days=365)
        self.assertFalse(ProsesTrainee.objects.filter(status="TRAINING", mulai__lt=batas).exists())
        self.assertTrue(ProsesTrainee.objects.filter(status="TRAINING").exists())  # karyawan baru masih training

    def test_anomaly_labels_written(self):
        import csv
        from training.management.commands.buat_capaian_sintetis import ARTEFAK
        labels = list(csv.DictReader(open(ARTEFAK / "label_anomali.csv", encoding="utf-8")))
        self.assertGreater(len(labels), 50)
        self.assertTrue({"kali_10", "hilang_digit", "tukar_digit", "salin_kemarin"} >= {r["jenis"] for r in labels})

    def test_deterministic_for_same_seed(self):
        from django.db.models import Sum
        before = (Capaian.objects.count(), Capaian.objects.aggregate(s=Sum("output"))["s"])
        call_command("buat_capaian_sintetis", stdout=StringIO())
        self.assertEqual(before, (Capaian.objects.count(), Capaian.objects.aggregate(s=Sum("output"))["s"]))


class SeedAnalitikTests(TestCase):
    """Perintah seed_analitik: data dummy dan model untuk semua fitur analitik AI dalam satu langkah."""

    @classmethod
    def setUpClass(cls):
        # Harus sebelum super(): setUpTestData berjalan di dalamnya dan sudah melatih model.
        tmp = TemporaryDirectory()  # model hasil latih tidak boleh menimpa ml_models milik developer
        cls.addClassCleanup(tmp.cleanup)
        cls.models_dir = Path(tmp.name)
        override = override_settings(ML_MODELS_DIR=cls.models_dir)
        override.enable()
        cls.addClassCleanup(override.disable)
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=StringIO())
        cls.output = StringIO()
        call_command("seed_analitik", stdout=cls.output)

    def test_mengisi_data_dan_melatih_ketiga_model(self):
        self.assertGreater(Capaian.objects.count(), 10000)
        self.assertTrue(ProsesTrainee.objects.filter(status="TRAINING").exists())
        for nama in ("risk_model.joblib", "anomaly_model.joblib", "rekomendasi_model.joblib"):
            self.assertTrue((self.models_dir / nama).is_file(), nama)

    def test_fitur_ai_bekerja_pada_data_dummy(self):
        from training.ml import rekomendasi_untuk
        cap = Capaian.objects.filter(aktif=True).order_by("-tanggal").first()
        salah_ketik = check_capaian_anomaly(cap.trainee, cap.proses, cap.output * 10, cap.reject)
        self.assertIsNotNone(salah_ketik)
        trainee = Trainee.objects.filter(aktif=True).first()
        self.assertTrue(rekomendasi_untuk(trainee)["items"])
        self.assertIn("Pemeriksaan fitur AI", self.output.getvalue())

    def test_sertifikat_dummy_untuk_proses_yang_lulus_sejak_tiga_bulan_lalu(self):
        hari = timezone.localdate()
        bulan = hari.month - 3
        sejak = date(hari.year - (1 if bulan < 1 else 0), bulan + 12 if bulan < 1 else bulan, 1)
        lulus = ProsesTrainee.objects.filter(status="QUALIFIED", tanggal_qualified__gte=sejak)
        self.assertGreater(lulus.count(), 0)
        self.assertEqual(Sertifikat.objects.count(), lulus.count())
        sert = Sertifikat.objects.select_related("trainee", "proses").first()
        self.assertTrue(lulus.filter(trainee=sert.trainee, proses=sert.proses, tanggal_qualified=sert.tanggal).exists())
        self.assertGreater(sert.rata_output, 0)
        self.assertTrue(sert.nomor.startswith(f"CERT-{sert.tanggal.year}-"))
        self.assertGreater(len(build_certificates_pdf([sert])), 1000)

    def test_dashboard_trainer_punya_contoh_untuk_tiga_peringatan(self):
        self.assertTrue(self.client.login(username="trainer_dedi", password="trainer12345"))  # dibuat oleh seed_demo
        ctx = self.client.get(reverse("dashboard:trainer")).context
        self.assertGreaterEqual(len(ctx["contracts"]), 12)
        self.assertTrue(all(0 <= c["sisa"] <= 30 for c in ctx["contracts"]))
        self.assertGreaterEqual(len({c["sisa"] for c in ctx["contracts"]}), 6)  # tersebar, bukan satu tanggal
        # tabel dashboard berpaginasi 10 baris; periksa semua halaman, bukan hanya halaman pertama
        warnings = ctx["page"].paginator.object_list
        risks = ctx["risks_page"].paginator.object_list
        self.assertTrue(any(w["lewat"] for w in warnings))
        self.assertTrue(any(not w["lewat"] for w in warnings))
        self.assertTrue(any(r["level"] == "sedang" for r in risks))
        self.assertTrue(any(r["level"] == "tinggi" for r in risks))

    def test_tidak_menimpa_data_yang_sudah_ada_tanpa_reset(self):
        jumlah = Capaian.objects.count()
        with self.assertRaisesMessage(CommandError, "--reset"):
            call_command("seed_analitik", stdout=StringIO())
        self.assertEqual(Capaian.objects.count(), jumlah)

    def test_butuh_manpower_data_lebih_dulu(self):
        Manpower.objects.all().delete()
        with self.assertRaisesMessage(CommandError, "seed_demo"):
            call_command("seed_analitik", "--reset", stdout=StringIO())


class SimulasiTests(TestCase):
    def test_must_pass_reaches_target_in_window(self):
        import random
        from datetime import date
        prm = {"target": 2000, "durasi": 90, "estimasi": 45, "jendela": 5, "max_reject": 0.02, "kategori": "Assembly"}
        from training.sintetis import simulasi
        recs, lulus = simulasi(random.Random(1), prm, 1.0, date(2026, 1, 5), date(2026, 12, 31), harus_lulus=True)
        self.assertIsNotNone(lulus)
        self.assertGreaterEqual(sum(r[1] for r in recs[-5:]) / 5, 2000)
        self.assertLess(recs[0][1], recs[-1][1])        # output naik
        self.assertGreater(recs[0][2] / recs[0][1], recs[-1][2] / recs[-1][1])  # reject rate turun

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


class MLEvaluasiTests(Base):
    """Fungsi keputusan anomali dan jalur evaluasi offline (scikit-learn)."""

    @staticmethod
    def _tulis_csv_sintetis(folder):
        cap = ["emp_no,kode,tanggal,hari_ke,output,reject,anomali"]
        for e in range(40):
            for d in range(12):
                out = 100 + (e % 5) * 2 + d
                label = ""
                if e % 9 == 0 and d == 8:
                    out, label = out * 10, "kali_10"
                cap.append(f"{1000 + e},P11,2026-01-{d + 1:02d},{d + 1},{out},3,{label}")
        (folder / "capaian_sintetis.csv").write_text("\n".join(cap) + "\n", encoding="utf-8")
        per = ["emp_no,kode,kategori,mulai,hari,lulus,rata_reject,skill_efektif"]
        for e in range(40):
            lulus = "" if e % 4 == 0 else "2026-01-06"
            hari = 14 if e % 4 == 0 else 5
            per.append(f"{1000 + e},P11,Assembly,2026-01-01,{hari},{lulus},0.03,1.0")
        (folder / "ringkasan_training.csv").write_text("\n".join(per) + "\n", encoding="utf-8")

    def test_vektor_dan_aturan_pasti(self):
        from training.ml.anomaly import aturan_pasti, anomaly_vector, keputusan_anomali

        hist_o, hist_r = [118, 120, 116, 121, 119], [2, 2, 2, 2, 2]
        salin = anomaly_vector(119, 2, 120, hist_o, hist_r)  # sama dengan hari sebelumnya
        self.assertEqual(salin[4], 1.0)
        self.assertTrue(aturan_pasti(salin))
        self.assertIsNotNone(keputusan_anomali(salin, False))

        normal = anomaly_vector(121, 2, 120, hist_o, hist_r)
        self.assertIsNone(keputusan_anomali(normal, False))

        kali10 = anomaly_vector(1200, 2, 120, hist_o, hist_r)
        self.assertGreaterEqual(kali10[0], 1.5)
        self.assertEqual(keputusan_anomali(kali10, False)["sumber"], "statistik")

    def test_model_hanya_menandai_bila_deviasi_besar(self):
        from training.ml.anomaly import anomaly_vector, keputusan_anomali

        hist_o, hist_r = [118, 120, 116, 121, 119], [2, 2, 2, 2, 2]
        turun = anomaly_vector(40, 25, 120, hist_o, hist_r)  # deviasi lebih dari 50% dari histori
        self.assertIsNone(keputusan_anomali(turun, False))  # tanpa model, tidak ditandai
        self.assertEqual(keputusan_anomali(turun, True)["sumber"], "scikit-learn")

        kecil = anomaly_vector(100, 2, 120, hist_o, hist_r)  # deviasi kecil: tetap wajar walau model menandai
        self.assertIsNone(keputusan_anomali(kecil, True))

    def test_evaluasi_anomali_dan_risiko_dari_csv(self):
        from training.ml.evaluasi_ml import (
            baca_capaian_csv, baca_periode_csv, evaluasi_anomali, evaluasi_risiko,
        )

        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self._tulis_csv_sintetis(folder)
            capaian = baca_capaian_csv(folder / "capaian_sintetis.csv")
            targets = {"P11": 100.0}
            hasil = evaluasi_anomali(capaian, targets)
            self.assertEqual(len(hasil["metode"]), 5)
            for m in hasil["metode"]:
                self.assertTrue(0.0 <= m["f1"] <= 1.0)
            risiko = evaluasi_risiko(
                capaian, baca_periode_csv(folder / "ringkasan_training.csv"), {"P11": 14}, targets,
            )
            self.assertEqual(len(risiko["metode"]), 3)
            self.assertGreater(risiko["positif"], 0)

    def test_perintah_evaluasi_gagal_jelas_bila_data_belum_ada(self):
        from django.core.management.base import CommandError

        with TemporaryDirectory() as data, TemporaryDirectory() as keluaran:
            with self.assertRaisesMessage(CommandError, "buat_capaian_sintetis"):
                call_command("train_ai_models", "--evaluasi", "--folder", data, "--keluaran", keluaran)

    def test_perintah_evaluasi_menulis_laporan(self):
        with TemporaryDirectory() as data, TemporaryDirectory() as keluaran, \
                override_settings(ML_MODELS_DIR=Path(data) / "model"):
            self._tulis_csv_sintetis(Path(data))
            call_command("train_ai_models", "--evaluasi", "--folder", data, "--keluaran", keluaran, stdout=StringIO())
            self.assertTrue((Path(keluaran) / "evaluasi_anomali.md").is_file())
            self.assertTrue((Path(keluaran) / "evaluasi_risiko.json").is_file())


class MLRekomendasiTests(Base):
    def setUp(self):
        super().setUp()
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.override = override_settings(ML_MODELS_DIR=Path(self.tmp.name))
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.p1, self.p2 = self.proses["PRC-001"], self.proses["PRC-002"]
        self.line1, self.shift_a = self.linis["Line 1"], self.shifts["A"]

    def test_empirical_bayes_menarik_sampel_kecil_ke_rata_rata_proses(self):
        from training.ml.recommender import fit_rekomendasi

        sampel = [{"trainee_id": 1, "kode": "PRC-001", "lini_id": 1, "shift_id": 1, "pct": 0.5, "rr": 0.0}]
        sampel += [{"trainee_id": 2, "kode": "PRC-001", "lini_id": 2, "shift_id": 1, "pct": 1.0, "rr": 0.0}
                   for _ in range(99)]
        art = fit_rekomendasi(sampel, k=10)
        rata_proses = (0.5 + 99 * 1.0) / 100
        self.assertAlmostEqual(art["proses"]["PRC-001"][0], rata_proses)
        # n=1, K=10: (1 * 0.5 + 10 * 0.995) / 11
        self.assertAlmostEqual(art["kombinasi"]["PRC-001|1|1"]["pct"], (0.5 + 10 * rata_proses) / 11)
        self.assertGreater(art["kombinasi"]["PRC-001|2|1"]["pct"], art["kombinasi"]["PRC-001|1|1"]["pct"])

    def test_proses_dengan_sedikit_data_tidak_otomatis_teratas(self):
        from training.ml.recommender import fit_rekomendasi

        sampel = [{"trainee_id": 1, "kode": "JARANG", "lini_id": 1, "shift_id": 1, "pct": 0.95, "rr": 0.0}
                  for _ in range(5)]
        sampel += [{"trainee_id": 2, "kode": "UMUM", "lini_id": 1, "shift_id": 1, "pct": 0.80, "rr": 0.0}
                   for _ in range(2000)]
        sampel += [{"trainee_id": 3, "kode": "BAGUS", "lini_id": 1, "shift_id": 1, "pct": 0.86, "rr": 0.0}
                   for _ in range(2000)]
        art = fit_rekomendasi(sampel)
        # 5 baris bernilai 95% tidak mengalahkan proses dengan 2.000 baris bernilai 86%
        self.assertLess(art["proses"]["JARANG"][0], art["proses"]["BAGUS"][0])

    def test_top3_berisi_proses_berbeda(self):
        from training.ml import rekomendasi_untuk

        t = make_trainee("TR-511", "Peserta Beda", self.shift_a, self.line1)
        add_capaian(t, self.p1, [118, 120, 119, 121], self.trainer)
        hasil = rekomendasi_untuk(make_trainee("TR-512", "Baru"))
        kode = [i["kode"] for i in hasil["items"]]
        self.assertEqual(len(kode), 3)
        self.assertEqual(len(set(kode)), 3)

    def test_proses_yang_sudah_qualified_tidak_direkomendasikan(self):
        from training.ml import rekomendasi_untuk

        t = make_trainee("TR-501", "Rina Oktavia", self.shift_a, self.line1)
        add_capaian(t, self.p1, [118, 120, 119, 121], self.trainer)
        ProsesTrainee.objects.filter(trainee=t, proses=self.p1).update(status=ProsesTrainee.Status.QUALIFIED)
        other = make_trainee("TR-502", "Tono Wibowo", self.shifts["B"], self.linis["Line 2"])
        add_capaian(other, self.p2, [95, 101, 99, 100], self.trainer)

        hasil = rekomendasi_untuk(t)
        self.assertEqual(len(hasil["items"]), 3)
        self.assertNotIn("PRC-001", [i["kode"] for i in hasil["items"]])
        self.assertTrue(all(i["alasan"] for i in hasil["items"]))

    def test_tanpa_data_historis_memberi_pesan_bukan_error(self):
        from training.ml import rekomendasi_untuk

        t = make_trainee("TR-503", "Sari Lestari")
        hasil = rekomendasi_untuk(t)
        self.assertEqual(hasil["items"], [])
        self.assertIn("Belum ada data historis", hasil["pesan"])

    def test_latih_menunggu_data_cukup_lalu_menyimpan_artefak(self):
        from training.ml import latih_rekomendasi, rekomendasi_untuk
        from training.ml.features import load_artifact
        from training.ml.recommender import REKOMENDASI_FILENAME

        self.assertFalse(latih_rekomendasi()["trained"])

        for i in range(10):
            t = make_trainee(f"TR-6{i:02d}", f"Peserta {i}", self.shift_a, self.line1)
            add_capaian(t, self.p1 if i % 2 else self.p2, [100 + i, 110, 105, 98, 102, 107, 99, 111, 104, 101,
                                                           103, 97, 106, 109, 100, 108, 96, 112, 102, 105], self.trainer)
        res = latih_rekomendasi()
        self.assertTrue(res["trained"])
        self.assertIsNotNone(load_artifact(REKOMENDASI_FILENAME))

        baru = make_trainee("TR-699", "Peserta Baru")
        hasil = rekomendasi_untuk(baru)
        self.assertEqual(hasil["sumber"], "statistik (Empirical Bayes)")
        self.assertEqual(len(hasil["items"]), 3)

    def test_beban_dihitung_per_trainee_bukan_per_pasangan(self):
        from training.ml.recommender import _beban_per_lini_shift

        t1 = make_trainee("TR-701", "Dua Proses", self.shift_a, self.line1)
        ProsesTrainee.objects.create(trainee=t1, proses=self.p1, mulai=timezone.localdate())
        ProsesTrainee.objects.create(trainee=t1, proses=self.p2, mulai=timezone.localdate())
        satu = make_trainee("TR-702", "Satu Proses", self.shift_a, self.line1)
        ProsesTrainee.objects.create(trainee=satu, proses=self.p2, mulai=timezone.localdate())
        selesai = make_trainee("TR-703", "Sudah Qualified", self.shift_a, self.line1)
        ProsesTrainee.objects.create(trainee=selesai, proses=self.p1, mulai=timezone.localdate(),
                                     status=ProsesTrainee.Status.QUALIFIED)

        beban = _beban_per_lini_shift()
        self.assertEqual(beban[(self.line1.pk, self.shift_a.pk)], 2)

    def test_profil_menampilkan_kartu_rekomendasi(self):
        t = make_trainee("TR-801", "Profil Rekomendasi", self.shift_a, self.line1)
        add_capaian(t, self.p1, [118, 120, 119], self.trainer)
        other = make_trainee("TR-802", "Pembanding", self.shifts["B"], self.linis["Line 2"])
        add_capaian(other, self.p2, [95, 101, 99], self.trainer)
        resp = self.client.get(reverse("training:trainee_profil", args=[t.pk]))
        self.assertContains(resp, "Rekomendasi Penempatan Berikutnya")
        self.assertContains(resp, "Perkiraan Capaian")
