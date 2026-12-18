import io
import re
from datetime import date
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import or_, func
from sqlalchemy.orm import Session
import openpyxl

from ..database import get_db
from ..models import User, Warga, PembayaranIuran, Setting
from ..auth import get_current_user
from ..activity import log_activity

router = APIRouter(tags=["Warga"])


class WargaCreate(BaseModel):
    nik: Optional[str] = None
    nama: str
    no_hp: Optional[str] = ""
    alamat: Optional[str] = ""
    status: str = "aktif"


class WargaUpdate(BaseModel):
    nik: Optional[str] = None
    nama: Optional[str] = None
    no_hp: Optional[str] = None
    alamat: Optional[str] = None
    status: Optional[str] = None


def _normalize_hp(hp: Optional[str]) -> str:
    if not hp:
        return ""
    digits = re.sub(r"[^0-9]", "", hp)
    if digits.startswith("0"):
        return "62" + digits[1:]
    return digits


def _serialize_warga(w: Warga) -> dict:
    return {
        "id": w.id,
        "nik": w.nik or "",
        "nama": w.nama or "",
        "no_hp": w.no_hp or "",
        "alamat": w.alamat or "",
        "status": w.status or "aktif",
    }


@router.get("/api/warga")
def list_warga(
    search: str = Query("", description="Cari nama, NIK, atau No HP"),
    status: str = Query("all", description="all | aktif | tidak aktif"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Warga)
    if status in ("aktif", "tidak aktif"):
        q = q.filter(Warga.status == status)
    if search.strip():
        s = f"%{search.strip()}%"
        q = q.filter(or_(Warga.nama.ilike(s), Warga.nik.ilike(s), Warga.no_hp.ilike(s), Warga.alamat.ilike(s)))

    total = q.count()
    items = q.order_by(Warga.nama.asc()).offset((page - 1) * limit).limit(limit).all()
    return {
        "total": total,
        "page": page,
        "limit": limit,
        "items": [_serialize_warga(w) for w in items],
    }


@router.get("/api/warga/{warga_id}")
def get_warga(warga_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    w = db.query(Warga).filter(Warga.id == warga_id).first()
    if not w:
        raise HTTPException(status_code=404, detail="Data warga tidak ditemukan.")
    return _serialize_warga(w)


@router.post("/api/warga")
def create_warga(req: WargaCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    nik = req.nik.strip() if req.nik and req.nik.strip() else None
    if nik:
        existing = db.query(Warga).filter(Warga.nik == nik).first()
        if existing:
            raise HTTPException(status_code=400, detail="NIK sudah terdaftar.")
    w = Warga(
        nik=nik,
        nama=req.nama.strip(),
        no_hp=_normalize_hp(req.no_hp),
        alamat=(req.alamat or "").strip(),
        status=req.status if req.status in ("aktif", "tidak aktif") else "aktif",
    )
    db.add(w)
    db.commit()
    db.refresh(w)
    log_activity(db, user, "Warga", "Tambah", f"Menambahkan warga '{w.nama}' (ID #{w.id})")
    return _serialize_warga(w)


@router.put("/api/warga/{warga_id}")
def update_warga(
    warga_id: int,
    req: WargaUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    w = db.query(Warga).filter(Warga.id == warga_id).first()
    if not w:
        raise HTTPException(status_code=404, detail="Data warga tidak ditemukan.")
    if req.nik is not None:
        nik = req.nik.strip() or None
        if nik and nik != w.nik:
            dup = db.query(Warga).filter(Warga.nik == nik, Warga.id != warga_id).first()
            if dup:
                raise HTTPException(status_code=400, detail="NIK sudah digunakan warga lain.")
        w.nik = nik
    if req.nama is not None:
        w.nama = req.nama.strip()
    if req.no_hp is not None:
        w.no_hp = _normalize_hp(req.no_hp)
    if req.alamat is not None:
        w.alamat = req.alamat.strip()
    if req.status in ("aktif", "tidak aktif"):
        w.status = req.status
    db.commit()
    db.refresh(w)
    log_activity(db, user, "Warga", "Edit", f"Mengubah data warga '{w.nama}' (ID #{w.id}, status: {w.status})")
    return _serialize_warga(w)


@router.delete("/api/warga/{warga_id}")
def delete_warga(warga_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    w = db.query(Warga).filter(Warga.id == warga_id).first()
    if not w:
        raise HTTPException(status_code=404, detail="Data warga tidak ditemukan.")
    nama_warga = w.nama
    db.delete(w)
    db.commit()
    log_activity(db, user, "Warga", "Hapus", f"Menghapus data warga '{nama_warga}' (ID #{warga_id})")
    return {"message": "Data warga berhasil dihapus."}


@router.get("/api/warga/export/excel")
def export_warga_excel(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Warga).order_by(Warga.nama.asc()).all()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data Warga"
    ws.append(["ID", "NIK", "Nama", "No HP", "Alamat", "Status"])
    for w in rows:
        ws.append([w.id, w.nik or "", w.nama or "", w.no_hp or "", w.alamat or "", w.status or "aktif"])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=data_warga_rt06.xlsx"},
    )


@router.post("/api/warga/import/excel")
async def import_warga_excel(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    content = await file.read()
    wb = openpyxl.load_workbook(io.BytesIO(content))
    ws = wb.active
    added = 0
    skipped = 0
    for idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
        if idx == 1:
            continue
        if not row or not any(row):
            continue
        # Support columns: (NIK, Nama, No HP, Alamat) or (ID, NIK, Nama, No HP, Alamat, Status)
        if len(row) >= 5 and str(row[0]).isdigit() and len(str(row[0])) < 6:
            nik = str(row[1]).strip() if row[1] else None
            nama = str(row[2]).strip() if row[2] else ""
            no_hp = str(row[3]).strip() if row[3] else ""
            alamat = str(row[4]).strip() if row[4] else ""
        else:
            nik = str(row[0]).strip() if row[0] else None
            nama = str(row[1]).strip() if len(row) > 1 and row[1] else ""
            no_hp = str(row[2]).strip() if len(row) > 2 and row[2] else ""
            alamat = str(row[3]).strip() if len(row) > 3 and row[3] else ""

        if not nama:
            skipped += 1
            continue
        if nik and db.query(Warga).filter(Warga.nik == nik).first():
            skipped += 1
            continue
        db.add(Warga(nik=nik or None, nama=nama, no_hp=_normalize_hp(no_hp), alamat=alamat, status="aktif"))
        added += 1
    db.commit()
    log_activity(db, user, "Warga", "Import Excel", f"Import {added} warga baru ({skipped} dilewati)")
    return {"message": f"Import selesai: {added} warga ditambahkan, {skipped} dilewati.", "added": added, "skipped": skipped}


@router.get("/api/public/cek-iuran")
def public_cek_iuran(
    q: str = Query(..., min_length=1, description="ID Warga, NIK, atau No WhatsApp"),
    tahun: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    target_year = tahun or date.today().year
    raw = q.strip()
    digits = re.sub(r"[^0-9]", "", raw)
    hp_0 = raw
    hp_62 = raw
    if digits:
        if digits.startswith("0"):
            hp_0 = digits
            hp_62 = "62" + digits[1:]
        elif digits.startswith("62"):
            hp_62 = digits
            hp_0 = "0" + digits[2:]

    filters = [Warga.nik == raw, Warga.no_hp == hp_0, Warga.no_hp == hp_62]
    if digits.isdigit():
        filters.append(Warga.id == int(digits))

    warga = db.query(Warga).filter(or_(*filters)).first()
    if not warga:
        raise HTTPException(status_code=404, detail="Data warga tidak ditemukan. Periksa kembali ID, NIK, atau No WA Anda.")

    setting = db.query(Setting).filter(Setting.id == 1).first()
    tarif = int(setting.biaya_iuran_bulanan or 10000) if setting else 10000
    kewajiban_tahun = tarif * 12

    paid_rows = (
        db.query(PembayaranIuran)
        .filter(PembayaranIuran.id_warga == warga.id, PembayaranIuran.tahun == target_year)
        .order_by(PembayaranIuran.bulan.asc())
        .all()
    )
    bulan_lunas = sorted({int(p.bulan) for p in paid_rows})
    total_bayar = sum(int(p.jumlah) for p in paid_rows)
    sisa = max(0, kewajiban_tahun - total_bayar)

    hist_rows = (
        db.query(
            PembayaranIuran.tahun,
            func.count(PembayaranIuran.bulan).label("total_bulan"),
            func.coalesce(func.sum(PembayaranIuran.jumlah), 0).label("total_uang"),
        )
        .filter(PembayaranIuran.id_warga == warga.id, PembayaranIuran.tahun < target_year)
        .group_by(PembayaranIuran.tahun)
        .order_by(PembayaranIuran.tahun.desc())
        .limit(5)
        .all()
    )
    riwayat_tahun = [
        {
            "tahun": int(r.tahun),
            "total_bulan": int(r.total_bulan),
            "total_uang": int(r.total_uang),
            "tunggakan": max(0, kewajiban_tahun - int(r.total_uang)),
        }
        for r in hist_rows
    ]

    return {
        "nama_organisasi": setting.nama_organisasi if setting else "RKM & IURAN RT.06",
        "tahun": target_year,
        "tarif_bulanan": tarif,
        "kewajiban_setahun": kewajiban_tahun,
        "warga": _serialize_warga(warga),
        "bulan_lunas": bulan_lunas,
        "total_bayar": total_bayar,
        "sisa_tagihan": sisa,
        "persentase": round((len(bulan_lunas) / 12) * 100),
        "riwayat_tahun": riwayat_tahun,
    }
