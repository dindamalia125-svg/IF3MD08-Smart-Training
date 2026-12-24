from django.db import models


class Manpower(models.Model):
    # Use this model only if STA does not already have a Manpower/Employee model.
    employee_number = models.CharField(max_length=30, unique=True, db_index=True)
    employee_name = models.CharField(max_length=180)
    doc = models.DateField(null=True, blank=True)
    position = models.CharField(max_length=120, blank=True)
    section_code = models.CharField(max_length=10, default="2700", editable=False)
    section = models.CharField(max_length=50, default="Haemo", editable=False)
    supervisor = models.CharField(max_length=120, blank=True)
    shift = models.CharField(max_length=50, blank=True, default="Normal")
    status = models.CharField(max_length=80, blank=True)
    remarks = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "manpower"
        ordering = ["employee_number"]

    def __str__(self):
        return f"{self.employee_number} - {self.employee_name}"


class Penempatan(models.Model):
    """Satu slot pada Manpower Loading: lini + shift + proses/jabatan + posisi (Line A/B) + nomor urut (S/N)."""

    lini = models.ForeignKey("master.Lini", on_delete=models.PROTECT, related_name="penempatan")
    shift = models.ForeignKey("master.Shift", on_delete=models.PROTECT, related_name="penempatan")
    posisi = models.CharField(max_length=20, blank=True)  # "Line A", "Line B", atau kosong (WIP)
    urutan = models.PositiveIntegerField("S/N")
    label = models.CharField("Proses / Jabatan", max_length=80)  # teks seperti di file loading
    proses = models.ForeignKey("master.Proses", null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="penempatan")  # None untuk jabatan (Leader, Supervisor, ...)
    manpower = models.ForeignKey(Manpower, null=True, blank=True, on_delete=models.SET_NULL, related_name="penempatan")
    emp_no_tercatat = models.CharField(max_length=30, blank=True)  # Emp No di file yang tidak ada di Manpower
    diperbarui = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "manpower_loading"
        ordering = ["lini__nama", "shift__kode", "urutan", "posisi"]
        constraints = [models.UniqueConstraint(fields=["lini", "shift", "urutan", "posisi"], name="slot_unik")]

    def __str__(self):
        return f"{self.lini} {self.shift} #{self.urutan} {self.posisi} {self.label}"

    @property
    def kosong(self):
        return not self.manpower_id and not self.emp_no_tercatat
