from decimal import ROUND_HALF_UP, Decimal

from django.db import models

JAM_KERJA_PER_HARI = 8  # jam efektif per shift, sama dengan "TARGET TIME/HOUR" pada training log


def hitung_cycle_time(target_harian, jam_kerja=JAM_KERJA_PER_HARI):
    """Cycle time (detik per unit) = jam kerja x 3600 / target output harian."""
    if not target_harian:
        return None
    return (Decimal(jam_kerja * 3600) / Decimal(target_harian)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class Proses(models.Model):
    """Master proses kerja (UC-03): acuan target harian & durasi maksimal training."""

    kode = models.CharField("Kode Proses", max_length=20, unique=True)
    nama = models.CharField("Nama Proses", max_length=100)
    target_harian = models.PositiveIntegerField("Target Harian")
    durasi_maks_hari = models.PositiveIntegerField("Durasi Maks. Training (hari)")
    cycle_time_detik = models.DecimalField("Cycle Time (detik/unit)", max_digits=8, decimal_places=2,
                                           null=True, blank=True,
                                           help_text="Waktu standar mengerjakan satu unit. Kosong = dihitung dari target harian.")

    class Meta:
        ordering = ["kode"]
        verbose_name_plural = "proses"

    def __str__(self):
        return f"{self.kode} - {self.nama}"

    def save(self, *args, **kwargs):
        if self.cycle_time_detik is None:
            self.cycle_time_detik = hitung_cycle_time(self.target_harian)
        super().save(*args, **kwargs)


class Shift(models.Model):
    """Master shift (UC-04): 3x2, A, B, C."""

    kode = models.CharField("Kode Shift", max_length=10, unique=True)
    nama = models.CharField("Nama Shift", max_length=60)

    class Meta:
        ordering = ["kode"]

    def __str__(self):
        return self.kode


class Lini(models.Model):
    """Master lini kerja / lokasi lini produksi (UC-04)."""

    nama = models.CharField("Nama Lini", max_length=60, unique=True)
    lokasi = models.CharField("Lokasi Produksi", max_length=120)

    class Meta:
        ordering = ["nama"]
        verbose_name_plural = "lini"

    def __str__(self):
        return self.nama

    @property
    def lokasi_lengkap(self):
        return f"{self.nama} · {self.lokasi}"
