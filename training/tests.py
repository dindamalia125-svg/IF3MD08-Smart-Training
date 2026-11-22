from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from accounts.models import AuditLog
from ai_parser.models import Manpower
from master.models import Lini, Proses, Shift
from training.ai_parser import parse_manpower
from training.factories import add_capaian, make_admin, make_master, make_trainee, make_trainer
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
