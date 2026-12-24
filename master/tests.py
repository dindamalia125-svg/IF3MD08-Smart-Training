from django.test import TestCase
from django.urls import reverse

from accounts.models import AuditLog
from master.models import Lini, Proses, Shift
from training.factories import add_capaian, make_admin, make_master, make_trainee, make_trainer


class MasterTests(TestCase):
    def setUp(self):
        make_admin()
        self.client.login(username="admin", password="admin12345")

    def test_create_proses_and_audit(self):
        r = self.client.post(reverse("master:proses_add"), {"kode": "prc-010", "nama": "Welding",
                                                            "target_harian": 90, "durasi_maks_hari": 12}, follow=True)
        self.assertContains(r, "Data proses berhasil disimpan")
        self.assertTrue(Proses.objects.filter(kode="PRC-010").exists())
        self.assertTrue(AuditLog.objects.filter(objek="Master proses", aktivitas="Tambah data").exists())

    def test_duplicate_kode_and_non_numeric(self):
        Proses.objects.create(kode="PRC-001", nama="A", target_harian=1, durasi_maks_hari=1)
        r = self.client.post(reverse("master:proses_add"), {"kode": "PRC-001", "nama": "B", "target_harian": "x",
                                                            "durasi_maks_hari": ""})
        self.assertContains(r, "Kode proses sudah ada")
        self.assertContains(r, "harus berupa angka")
        self.assertEqual(Proses.objects.count(), 1)

    def test_edit_logs_diff(self):
        p = Proses.objects.create(kode="PRC-003", nama="Inspeksi", target_harian=180, durasi_maks_hari=10)
        self.client.post(reverse("master:proses_edit", args=[p.pk]),
                         {"kode": "PRC-003", "nama": "Inspeksi", "target_harian": 200, "durasi_maks_hari": 10})
        self.assertTrue(AuditLog.objects.filter(keterangan__contains="target harian 180 → 200").exists())

    def test_delete_blocked_when_used(self):
        _, _, proses = make_master()
        t = make_trainee()
        add_capaian(t, proses["PRC-001"], [100])
        r = self.client.post(reverse("master:proses_delete", args=[proses["PRC-001"].pk]), follow=True)
        self.assertContains(r, "tidak dapat dihapus")
        self.assertTrue(Proses.objects.filter(kode="PRC-001").exists())

    def test_shift_and_lini_crud(self):
        r = self.client.post(reverse("master:shift_lini"), {"form_type": "shift", "shift-kode": "D", "shift-nama": "Shift D"}, follow=True)
        self.assertContains(r, "Data berhasil disimpan")
        r = self.client.post(reverse("master:shift_lini"), {"form_type": "shift", "shift-kode": "D", "shift-nama": "Dobel"})
        self.assertContains(r, "Kode shift sudah ada")
        self.client.post(reverse("master:shift_lini"), {"form_type": "lini", "lini-nama": "Line 5", "lini-lokasi": "Gedung C"})
        self.assertTrue(Lini.objects.filter(nama="Line 5").exists())
        self.assertEqual(Shift.objects.filter(kode="D").count(), 1)

    def test_trainer_forbidden(self):
        self.client.logout()
        make_trainer()
        self.client.login(username="trainer_dedi", password="trainer12345")
        r = self.client.get(reverse("master:proses_list"))
        self.assertEqual(r.status_code, 302)


class CycleTimeTests(TestCase):
    def setUp(self):
        make_admin()
        self.client.login(username="admin", password="admin12345")

    def test_rumus_cycle_time(self):
        from decimal import Decimal

        from master.models import hitung_cycle_time

        self.assertEqual(hitung_cycle_time(20000), Decimal("1.44"))  # Packing LN 620: 20.000 pcs per 8 jam
        self.assertEqual(hitung_cycle_time(2500), Decimal("11.52"))
        self.assertIsNone(hitung_cycle_time(0))

    def test_kosong_dihitung_otomatis_dan_tampil_di_tabel(self):
        r = self.client.post(reverse("master:proses_add"), {"kode": "P90", "nama": "Packing LN 620",
                                                            "target_harian": 20000, "durasi_maks_hari": 30}, follow=True)
        self.assertEqual(str(Proses.objects.get(kode="P90").cycle_time_detik), "1.44")
        self.assertContains(r, "1,44 detik/unit")

    def test_diisi_manual_disimpan_apa_adanya(self):
        self.client.post(reverse("master:proses_add"), {"kode": "P91", "nama": "Sealing", "target_harian": 2200,
                                                        "durasi_maks_hari": 14, "cycle_time_detik": "12.5"})
        self.assertEqual(str(Proses.objects.get(kode="P91").cycle_time_detik), "12.50")

    def test_nilai_tidak_valid_ditolak(self):
        r = self.client.post(reverse("master:proses_add"), {"kode": "P92", "nama": "X", "target_harian": 100,
                                                            "durasi_maks_hari": 7, "cycle_time_detik": "0"})
        self.assertContains(r, "Cycle time harus lebih dari 0")
        self.assertFalse(Proses.objects.filter(kode="P92").exists())

    def test_ubah_target_menghitung_ulang_cycle_time_otomatis(self):
        p = Proses.objects.create(kode="P93", nama="Coiling", target_harian=2000, durasi_maks_hari=14)
        self.assertEqual(str(p.cycle_time_detik), "14.40")
        self.client.post(reverse("master:proses_edit", args=[p.pk]),
                         {"kode": "P93", "nama": "Coiling", "target_harian": 4000, "durasi_maks_hari": 14,
                          "cycle_time_detik": "14.40"})
        p.refresh_from_db()
        self.assertEqual(str(p.cycle_time_detik), "7.20")
        self.assertTrue(AuditLog.objects.filter(objek="Master proses", keterangan__contains="cycle time 14.40 → 7.20").exists())

    def test_cycle_time_manual_tidak_ditimpa_saat_target_diubah(self):
        p = Proses.objects.create(kode="P94", nama="Sorting", target_harian=7000, durasi_maks_hari=14,
                                  cycle_time_detik="5.00")
        self.client.post(reverse("master:proses_edit", args=[p.pk]),
                         {"kode": "P94", "nama": "Sorting", "target_harian": 8000, "durasi_maks_hari": 14,
                          "cycle_time_detik": "5.00"})
        p.refresh_from_db()
        self.assertEqual(str(p.cycle_time_detik), "5.00")
