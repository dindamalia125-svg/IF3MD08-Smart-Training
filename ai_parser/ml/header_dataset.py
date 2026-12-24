"""Dataset sintetis header kolom dokumen recruitment (Pengumpulan Data).

Setiap kolom standar punya daftar frasa dasar (Inggris & Indonesia, singkatan, istilah HR) yang
diambil dari variasi header dokumen HR. Tiap frasa diperbanyak (augmentasi) dengan variasi huruf
besar/kecil, pemisah, tanda baca, dan salah ketik, sehingga model belajar mengenali header yang
belum pernah dilihat persis. Kelas `abaikan` berisi header yang bukan data karyawan (No, Tanda tangan, ...).

`group` = frasa dasar asal sampel. Evaluasi membagi data per group, sehingga data uji berisi
frasa yang TIDAK ada di data latih (menguji kemampuan generalisasi, bukan hafalan).
"""
import random

ABAIKAN = "abaikan"

FRASA = {
    "employee_number": [
        "emp no", "emp. no", "employee no", "employee number", "emp number", "empl no", "staff no",
        "staff id", "employee id", "emp id", "badge no", "badge number", "no badge", "nik",
        "no induk karyawan", "nomor induk karyawan", "nomor karyawan", "no karyawan", "nomor pegawai",
        "no pegawai", "id karyawan", "personnel no", "pers no", "worker id", "clock no", "emp code",
        "employee code", "nrp", "nomor id", "employee no.", "id number", "no. induk",
    ],
    "employee_name": [
        "employee name", "emp name", "name", "full name", "nama", "nama karyawan", "nama lengkap",
        "nama pegawai", "staff name", "worker name", "name of employee", "candidate name",
        "nama calon karyawan", "new hire name", "personnel name", "nama operator", "operator name",
        "employee full name", "nama peserta", "trainee name",
    ],
    "gender": ["gender", "sex", "jenis kelamin", "jk", "l/p", "m/f", "kelamin", "male/female", "gender (m/f)"],
    "department": [
        "sect/dept", "section/department", "section", "department", "dept", "sect", "dept/section",
        "departemen", "bagian", "seksi", "divisi", "unit kerja", "section code", "dept code",
        "kode section", "cost center", "area kerja", "sect / dept", "section-dept", "dept. / sect.",
        "department/section", "kode bagian", "nama section",
    ],
    "shift": ["shift", "work shift", "shift kerja", "jadwal shift", "grup shift", "shift group",
              "kelompok kerja", "regu", "shift pattern", "pola shift"],
    "position": ["position", "jabatan", "designation", "job title", "title", "posisi", "job position",
                 "role", "grade", "level jabatan", "posisi kerja", "job"],
    "status": ["employment status", "status", "emp status", "status karyawan", "status kepegawaian",
               "contract type", "tipe kontrak", "jenis kontrak", "status kerja", "employment type",
               "type of employment", "status pegawai"],
    "remarks": ["remarks", "remark", "keterangan", "replacement", "notes", "note", "catatan", "pengganti",
                "replace", "ket", "comment", "replacement for", "additional info", "info"],
    "doc": ["doc", "date of commencement", "commencement date", "join date", "joining date", "date joined",
            "tanggal masuk", "tgl masuk", "tanggal bergabung", "start date", "tanggal mulai kerja",
            "date of joining", "doj", "effective date", "hire date", "tgl join", "tanggal mulai",
            "first working day"],
    ABAIKAN: ["no", "no.", "s/n", "sn", "#", "nomor urut", "urut", "signature", "tanda tangan", "photo", "foto",
              "age", "umur", "usia", "address", "alamat", "phone", "no hp", "telepon", "email",
              "date of birth", "tanggal lahir", "tempat lahir", "dob", "education", "pendidikan",
              "approved by", "checked by", "total", "kolom a", "kolom b", "kolom c", "item", "qty",
              "nationality", "kebangsaan", "hobby", "page", "halaman", "description"],
}

FIELDS = tuple(k for k in FRASA if k != ABAIKAN)


def _typo(text, rng):
    """Satu salah ketik acak: hapus, tukar, atau gandakan satu huruf."""
    letters = [i for i, c in enumerate(text) if c.isalpha()]
    if len(letters) < 4:
        return text
    i = rng.choice(letters[1:-1])
    kind = rng.randrange(3)
    if kind == 0:
        return text[:i] + text[i + 1:]
    if kind == 1 and i + 1 < len(text):
        return text[:i] + text[i + 1] + text[i] + text[i + 2:]
    return text[:i] + text[i] + text[i:]


def augment(frasa, rng, n=25):
    """Buat `n` variasi dari satu frasa dasar."""
    hasil = {frasa}
    while len(hasil) < n + 1:
        t = frasa
        sep = rng.choice([" ", " ", ".", "_", "-", "", " / "])
        t = t.replace(" ", sep) if sep.strip() or sep == "" else t
        if rng.random() < 0.35:
            t = _typo(t, rng)
        t = rng.choice([t.upper(), t.title(), t.lower(), t.capitalize()])
        if rng.random() < 0.3:
            t += rng.choice([":", ".", " :", " *", "."])
        if rng.random() < 0.15:
            t = rng.choice(["  ", " ", "\t"]) + t + rng.choice(["  ", " "])
        hasil.add(t)
        if len(hasil) > 5 * n:  # frasa sangat pendek ("no", "#") tidak punya banyak variasi
            break
    return sorted(hasil)[: n + 1]


def build_dataset(seed=2026, n_per_frasa=25):
    """List of (teks_header, label, group). Deterministik untuk seed yang sama."""
    rng = random.Random(seed)
    rows = []
    for label, daftar in FRASA.items():
        for frasa in daftar:
            group = f"{label}:{frasa}"
            for teks in augment(frasa, rng, n_per_frasa):
                rows.append((teks, label, group))
    return rows
