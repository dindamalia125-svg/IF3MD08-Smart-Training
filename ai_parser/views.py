import json
import logging
from datetime import date
from zipfile import BadZipFile

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from docx.opc.exceptions import PackageNotFoundError

from accounts.audit import log
from accounts.decorators import role_required
from master.models import Shift
from training.models import RiwayatShift, Trainee

from .forms import DocumentUploadForm
from .models import Manpower, Penempatan
from .pdf_parser import parse_pdf
from .word_parser import TARGET_DEPT_CODE, split_department, parse_docx, validate_record

logger = logging.getLogger(__name__)

# Halaman Manpower hanya untuk Super Admin dan Trainer.
staff_required = role_required("SUPER_ADMIN", "TRAINER")
MAX_ROWS = 2000
EXTRA_SHIFTS = ("Normal", "Non-shift")  # dipakai dokumen HR; tidak ada di master Shift


def shift_options():
    return list(EXTRA_SHIFTS) + list(Shift.objects.values_list("kode", flat=True))


def _create_trainee(rec, doc_date):
    """Buat Trainee + RiwayatShift dari data impor. Return True bila dibuat."""
    emp_no = rec["employee_number"].strip().upper()
    if Trainee.objects.filter(emp_no__iexact=emp_no).exists():
        return False
    shift = Shift.objects.filter(kode__iexact=(rec.get("shift") or "").strip()).first()
    mulai = doc_date or timezone.localdate()
    trainee = Trainee.objects.create(emp_no=emp_no, nama=rec["employee_name"], shift=shift, mulai_training=mulai)
    if shift:
        RiwayatShift.objects.create(trainee=trainee, shift=shift, mulai=mulai)
    return True


def _sync_trainee_shift(emp_no, kode):
    """Samakan shift Trainee dengan perubahan shift di Manpower (riwayat shift ikut dicatat)."""
    trainee = Trainee.objects.filter(emp_no__iexact=emp_no).first()
    shift = Shift.objects.filter(kode__iexact=kode).first()
    if not trainee or not shift or trainee.shift_id == shift.pk:
        return
    today = timezone.localdate()
    with transaction.atomic():
        trainee.riwayat_shift.filter(selesai__isnull=True).update(selesai=today)
        RiwayatShift.objects.create(trainee=trainee, shift=shift, lini=trainee.lini, mulai=today)
        trainee.shift = shift
        trainee.save(update_fields=["shift"])


@staff_required
def manpower_list(request):
    query = request.GET.get("q", "").strip()
    manpower = Manpower.objects.filter(section_code=TARGET_DEPT_CODE)
    if query:
        manpower = manpower.filter(Q(employee_number__icontains=query) | Q(employee_name__icontains=query))
    supervisors = (
        Manpower.objects.exclude(supervisor="").order_by("supervisor")
        .values_list("supervisor", flat=True).distinct()
    )
    return render(request, "ai_parser/manpower_list.html", {
        "manpower": manpower,
        "query": query,
        "total": manpower.count(),
        "shift_options": shift_options(),
        "supervisor_options": list(supervisors),
    })


@staff_required
def upload_document(request):
    if request.method == "POST":
        form = DocumentUploadForm(request.POST, request.FILES)
        if form.is_valid():
            uploaded = form.cleaned_data["document"]
            try:
                uploaded.seek(0)
                is_pdf = uploaded.name.lower().endswith(".pdf")
                result = parse_pdf(uploaded) if is_pdf else parse_docx(uploaded)
                # Hasil parsing hanya disimpan di sesi; belum masuk database sebelum dikonfirmasi.
                request.session["manpower_import_preview"] = result
                return redirect("ai_parser:preview_import")
            except ValueError as exc:  # tabel/header tidak ditemukan
                form.add_error("document", str(exc))
            except (PackageNotFoundError, BadZipFile):
                form.add_error("document", "File rusak atau bukan dokumen Word (.docx) yang valid.")
            except Exception:
                logger.exception("Gagal memproses upload dokumen: %s", uploaded.name)
                form.add_error("document", "Dokumen gagal diproses. Periksa isi file atau hubungi admin.")
    else:
        form = DocumentUploadForm()
    return render(request, "ai_parser/upload.html", {"form": form})


@staff_required
def preview_import(request):
    result = request.session.get("manpower_import_preview")
    if not result:
        messages.warning(request, "Tidak ada hasil parsing. Silakan upload dokumen.")
        return redirect("ai_parser:upload_document")

    # Satu tabel yang dapat diedit: baris valid dan baris yang perlu diperbaiki.
    rows = [{"record": r, "reason": ""} for r in result["accepted"]] + result["needs_review"]
    rows.sort(key=lambda item: item["record"].get("source_row") or 0)
    existing = set(
        Manpower.objects.filter(employee_number__in=[i["record"]["employee_number"] for i in rows])
        .values_list("employee_number", flat=True)
    )
    existing |= {  # Emp No yang sudah menjadi Trainee juga ditandai duplikat
        e.upper() for e in Trainee.objects.filter(
            emp_no__in=[i["record"]["employee_number"] for i in rows]).values_list("emp_no", flat=True)
    }
    for item in rows:
        item["already_exists"] = item["record"]["employee_number"].upper() in existing
        item["checked"] = not item["reason"] and not item["already_exists"]
    return render(request, "ai_parser/preview.html", {
        "result": result, "rows": rows, "shift_options": shift_options(),
    })


@staff_required
@require_POST
def confirm_import(request):
    if not request.session.get("manpower_import_preview"):
        messages.error(request, "Sesi preview tidak ditemukan. Silakan upload ulang.")
        return redirect("ai_parser:upload_document")
    try:
        count = min(int(request.POST.get("count", "0")), MAX_ROWS)
    except ValueError:
        count = 0

    imported = duplicates = invalid = skipped = trainees = 0
    seen: set = set()
    with transaction.atomic():
        for i in range(count):
            if request.POST.get(f"pilih-{i}") != "1":
                skipped += 1
                continue
            code, name = split_department(request.POST.get(f"department-{i}", ""))
            # Data hasil edit pengguna divalidasi ulang oleh aturan yang sama dengan parser.
            rec, reasons = validate_record({
                "employee_number": request.POST.get(f"employee_number-{i}", ""),
                "employee_name": request.POST.get(f"employee_name-{i}", ""),
                "department_code": code, "department_name": name,
                "doc": request.POST.get(f"doc-{i}", ""),
                "position": request.POST.get(f"position-{i}", ""),
                "shift": request.POST.get(f"shift-{i}", ""),
                "status": request.POST.get(f"status-{i}", ""),
                "remarks": request.POST.get(f"remarks-{i}", ""),
            }, seen)
            if reasons:
                if reasons == ["Emp No duplikat dalam file"]:
                    duplicates += 1
                else:
                    invalid += 1
                continue
            rec["employee_number"] = rec["employee_number"].upper()
            if Manpower.objects.filter(employee_number=rec["employee_number"]).exists():
                duplicates += 1
                continue
            try:
                with transaction.atomic():
                    Manpower.objects.create(
                        employee_number=rec["employee_number"],
                        employee_name=rec["employee_name"],
                        doc=date.fromisoformat(rec["doc"]) if rec["doc"] else None,
                        position=rec["position"],
                        section_code=TARGET_DEPT_CODE,
                        section="Haemo",
                        supervisor="",
                        shift=rec["shift"],
                        status=rec["status"],
                        remarks=rec["remarks"],
                    )
                    if _create_trainee(rec, date.fromisoformat(rec["doc"]) if rec["doc"] else None):
                        trainees += 1
                imported += 1
            except IntegrityError:
                logger.warning("Duplikat saat insert Emp No %s", rec["employee_number"])
                duplicates += 1

    request.session.pop("manpower_import_preview", None)
    detail = (f"{imported} disimpan ({trainees} masuk Trainee), {duplicates} duplikat dilewati, {invalid} tidak valid, "
              f"{skipped} tidak dipilih (import dokumen Word/PDF)")
    log(request.user, "Parsing manpower", "Data Manpower Haemo", detail)
    logger.info("Import manpower oleh %s: %s", request.user.username, detail)
    messages.success(
        request,
        f"Import selesai. Berhasil: {imported}; duplikat dilewati: {duplicates}; "
        f"tidak valid: {invalid}; tidak dipilih: {skipped}.",
    )
    return redirect("ai_parser:manpower_list")


@login_required
@require_POST
def update_assignment(request, pk):
    # Endpoint JSON: kegagalan akses dijawab 403 JSON, bukan redirect HTML.
    if request.user.role not in ("SUPER_ADMIN", "TRAINER"):
        return JsonResponse({"ok": False, "error": "Akses hanya untuk Super Admin dan Trainer."}, status=403)
    manpower = get_object_or_404(Manpower, pk=pk, section_code=TARGET_DEPT_CODE)
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "error": "Request tidak valid."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"ok": False, "error": "Request tidak valid."}, status=400)

    field = payload.get("field")
    value = str(payload.get("value", "")).strip()
    if field not in {"supervisor", "shift"}:
        return JsonResponse({"ok": False, "error": "Field tidak boleh diubah."}, status=400)
    if len(value) > 120:
        return JsonResponse({"ok": False, "error": "Nilai terlalu panjang."}, status=400)
    if field == "shift" and value not in shift_options():
        return JsonResponse({"ok": False, "error": "Pilihan shift tidak valid."}, status=400)

    old = getattr(manpower, field)
    if old != value:
        setattr(manpower, field, value)
        manpower.save(update_fields=[field, "updated_at"])
        if field == "shift":
            _sync_trainee_shift(manpower.employee_number, value)
        log(request.user, "Ubah data", "Data Manpower Haemo",
            f"Emp No {manpower.employee_number}: {field} '{old}' -> '{value}'")
    return JsonResponse({"ok": True, "field": field, "value": value})


@staff_required
def manpower_profile(request, pk):
    manpower = get_object_or_404(Manpower, pk=pk, section_code=TARGET_DEPT_CODE)
    return render(request, "ai_parser/profile.html", {"person": manpower})


# ---------------------------------------------------------------- Manpower Loading
POSISI_URUT = {"": 0, "Line A": 1, "Line B": 2}


def _flags(slot, shift_kode, duplikat):
    """Penanda yang perlu dicek Trainer pada satu slot: (kelas badge, teks)."""
    if slot.emp_no_tercatat:
        return [("bad", "Tidak ada di Manpower Data")]
    mp = slot.manpower
    if not mp:
        return []
    flags = []
    if mp.pk in duplikat:
        flags.append(("bad", "Ada di lebih dari satu slot"))
    if mp.remarks:
        flags.append(("bad", mp.remarks))
    if mp.shift and mp.shift != shift_kode:
        flags.append(("warn", f"Shift di data: {mp.shift}"))
    return flags


def _loading_url(lini_id, shift_id, **extra):
    query = f"?lini={lini_id}&shift={shift_id}"
    return reverse("ai_parser:loading") + query + "".join(f"&{k}={v}" for k, v in extra.items())


@staff_required
def loading(request):
    bloks = list(Penempatan.objects.values("lini_id", "lini__nama", "shift_id", "shift__kode")
                 .distinct().order_by("lini__nama", "shift__kode"))
    if not bloks:
        return render(request, "ai_parser/loading.html", {"kosong": True})
    sel = next((b for b in bloks if str(b["lini_id"]) == request.GET.get("lini")
                and str(b["shift_id"]) == request.GET.get("shift")), None)
    if sel is None:  # lini dipilih tanpa shift -> shift pertama di lini itu
        sel = next((b for b in bloks if str(b["lini_id"]) == request.GET.get("lini")), bloks[0])
    duplikat = set(Penempatan.objects.filter(manpower__isnull=False).values("manpower")
                   .annotate(n=Count("id")).filter(n__gt=1).values_list("manpower", flat=True))
    slots = list(Penempatan.objects.filter(lini_id=sel["lini_id"], shift_id=sel["shift_id"])
                 .select_related("manpower", "proses"))
    posisi = sorted({s.posisi for s in slots}, key=lambda p: POSISI_URUT.get(p, 9))
    edit_pk = request.GET.get("ubah", "")

    rows, by_urutan = [], {}
    for s in sorted(slots, key=lambda s: (s.urutan, POSISI_URUT.get(s.posisi, 9))):
        if s.urutan not in by_urutan:
            by_urutan[s.urutan] = {"urutan": s.urutan, "label": s.label, "jabatan": s.proses_id is None,
                                   "cells": {}, "rowspan": 1, "tampil_label": True}
            rows.append(by_urutan[s.urutan])
        by_urutan[s.urutan]["cells"][s.posisi] = {"slot": s, "flags": _flags(s, sel["shift__kode"], duplikat),
                                                  "edit": str(s.pk) == edit_pk}
    for i, row in enumerate(rows):  # gabungkan sel label untuk slot proses yang sama (seperti sel merge di Excel)
        if i and row["label"] == rows[i - 1]["label"]:
            row["tampil_label"] = False
            head = next(r for r in reversed(rows[:i]) if r["tampil_label"])
            head["rowspan"] += 1
        row["list_cells"] = [row["cells"].get(p) for p in posisi]

    proses_slots = [s for s in slots if s.proses_id]
    ringkas = {
        "slot": len(proses_slots),
        "terisi": sum(1 for s in proses_slots if not s.kosong),
        "kosong": sum(1 for s in proses_slots if s.kosong),
        "dicek": sum(1 for r in rows for c in r["list_cells"] if c and c["flags"]),
    }
    lini_tabs, seen = [], set()
    for b in bloks:
        if b["lini_id"] not in seen:
            seen.add(b["lini_id"])
            lini_tabs.append({"nama": b["lini__nama"], "url": _loading_url(b["lini_id"], b["shift_id"]),
                              "aktif": b["lini_id"] == sel["lini_id"]})
    shift_tabs = [{"kode": b["shift__kode"], "url": _loading_url(b["lini_id"], b["shift_id"]),
                   "aktif": b["shift_id"] == sel["shift_id"]} for b in bloks if b["lini_id"] == sel["lini_id"]]
    return render(request, "ai_parser/loading.html", {
        "sel": sel, "rows": rows, "posisi": posisi, "ringkas": ringkas, "lini_tabs": lini_tabs,
        "shift_tabs": shift_tabs, "kembali": _loading_url(sel["lini_id"], sel["shift_id"]),
        "total_slot": Penempatan.objects.exclude(proses=None).count(),
        "total_kosong": Penempatan.objects.exclude(proses=None).filter(manpower=None, emp_no_tercatat="").count(),
    })


@staff_required
@require_POST
def loading_slot_update(request, pk):
    slot = get_object_or_404(Penempatan.objects.select_related("lini", "shift", "manpower"), pk=pk)
    kembali = _loading_url(slot.lini_id, slot.shift_id)
    lama = slot.manpower.employee_number if slot.manpower else (slot.emp_no_tercatat or "kosong")
    if request.POST.get("aksi") == "kosongkan":
        slot.manpower, slot.emp_no_tercatat = None, ""
        baru = "kosong"
    else:
        emp_no = request.POST.get("emp_no", "").strip().upper()
        if not emp_no:
            messages.error(request, "Isi Emp No atau pilih Kosongkan.")
            return redirect(_loading_url(slot.lini_id, slot.shift_id, ubah=slot.pk))
        mp = Manpower.objects.filter(employee_number__iexact=emp_no, section_code=TARGET_DEPT_CODE).first()
        if not mp:
            messages.error(request, f"Emp No {emp_no} tidak ditemukan di Manpower Data.")
            return redirect(_loading_url(slot.lini_id, slot.shift_id, ubah=slot.pk))
        lain = Penempatan.objects.filter(manpower=mp).exclude(pk=slot.pk).select_related("lini", "shift").first()
        if lain:
            messages.warning(request, f"{mp.employee_number} juga ditempatkan di {lain.lini} {lain.shift} "
                                      f"({lain.label} {lain.posisi}). Periksa penempatan ganda.")
        slot.manpower, slot.emp_no_tercatat = mp, ""
        baru = mp.employee_number
    if baru != lama:
        slot.save()
        log(request.user, "Ubah data", "Manpower Loading",
            f"{slot.lini} {slot.shift} S/N {slot.urutan} {slot.posisi} {slot.label}: {lama} -> {baru}".replace("  ", " "))
        messages.success(request, "Penempatan berhasil diperbarui")
    return redirect(kembali)
