import time
from pathlib import Path
from datetime import date, datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db, DATA_DIR
from ..models import User, KasUmum, KasYasinan, PembayaranIuran
from ..auth import get_current_user
from ..activity import log_activity

router = APIRouter(prefix="/api/kas", tags=["Kas"])


class KasUmumCreate(BaseModel):
    jenis: str  # masuk | keluar
    kategori: Optional[str] = ""
    jumlah: int
    keterangan: str
    tgl_transaksi: Optional[date] = None
    bukti: Optional[str] = ""


class KasUmumUpdate(BaseModel):
    jenis: Optional[str] = None
    kategori: Optional[str] = None
    jumlah: Optional[int] = None
    keterangan: Optional[str] = None
    tgl_transaksi: Optional[date] = None
    bukti: Optional[str] = None


class KasYasinanCreate(BaseModel):
    jenis: str  # masuk | keluar
    jumlah: int
    keterangan: str
    tgl_transaksi: Optional[date] = None
    bukti: Optional[str] = ""


class KasYasinanUpdate(BaseModel):
    jenis: Optional[str] = None
    jumlah: Optional[int] = None
    keterangan: Optional[str] = None
    tgl_transaksi: Optional[date] = None
    bukti: Optional[str] = None


@router.post("/upload-bukti")
async def upload_bukti_kas(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in {".png", ".jpg", ".jpeg", ".webp", ".pdf"}:
        raise HTTPException(status_code=400, detail="Format bukti harus PNG, JPG, JPEG, WEBP, atau PDF.")
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Ukuran file bukti maksimal 5 MB.")

    bukti_dir = DATA_DIR / "uploads" / "bukti"
    bukti_dir.mkdir(parents=True, exist_ok=True)
    filename = f"bukti_{int(time.time() * 1000)}{ext}"
    (bukti_dir / filename).write_bytes(content)
    return {"filename": filename, "url": f"/uploads/bukti/{filename}"}


# --- KAS UMUM ---

@router.get("/umum")
def list_kas_umum(
    jenis: str = Query("all", description="all | masuk | keluar"),
    search: str = Query(""),
    mulai: Optional[date] = Query(None),
    akhir: Optional[date] = Query(None),
    limit: int = Query(200, ge=1, le=1000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(KasUmum)
    if jenis in ("masuk", "keluar"):
        q = q.filter(KasUmum.jenis == jenis)
    if mulai:
        q = q.filter(KasUmum.tgl_transaksi >= mulai)
    if akhir:
        q = q.filter(KasUmum.tgl_transaksi <= akhir)
    if search.strip():
        s = f"%{search.strip()}%"
        q = q.filter(KasUmum.keterangan.ilike(s) | KasUmum.kategori.ilike(s))

    min_dt = db.query(func.min(KasUmum.tgl_transaksi)).scalar()
    total_iuran = float(db.query(func.coalesce(func.sum(PembayaranIuran.jumlah), 0)).scalar() or 0)
    total_masuk = float(
        db.query(func.coalesce(func.sum(KasUmum.jumlah), 0))
        .filter(KasUmum.jenis == "masuk")
        .scalar() or 0
    )
    total_keluar = float(
        db.query(func.coalesce(func.sum(KasUmum.jumlah), 0))
        .filter(KasUmum.jenis == "keluar")
        .scalar() or 0
    )
    rows = q.order_by(KasUmum.tgl_transaksi.desc(), KasUmum.id.desc()).limit(limit).all()

    sug_rows = (
        db.query(KasUmum.keterangan)
        .filter(KasUmum.keterangan.isnot(None), KasUmum.keterangan != "")
        .distinct()
        .order_by(KasUmum.keterangan.asc())
        .limit(20)
        .all()
    )
    suggestions = [s[0] for s in sug_rows if s[0]]

    return {
        "min_date": min_dt.isoformat() if min_dt else date.today().isoformat(),
        "total_iuran": int(total_iuran),
        "total_masuk": int(total_masuk),
        "total_keluar": int(total_keluar),
        "selisih": int(total_masuk - total_keluar),
        "saldo_rt": int((total_iuran + total_masuk) - total_keluar),
        "suggestions": suggestions,
        "items": [
            {
                "id": r.id,
                "jenis": r.jenis,
                "kategori": r.kategori or "",
                "jumlah": int(r.jumlah),
                "keterangan": r.keterangan or "",
                "tgl_transaksi": r.tgl_transaksi.isoformat() if r.tgl_transaksi else "",
                "bukti": r.bukti or "",
            }
            for r in rows
        ],
    }


@router.post("/umum")
def create_kas_umum(
    req: KasUmumCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if req.jenis not in ("masuk", "keluar"):
        raise HTTPException(status_code=400, detail="Jenis harus 'masuk' atau 'keluar'.")
    if req.jumlah <= 0:
        raise HTTPException(status_code=400, detail="Jumlah harus lebih dari 0.")
    row = KasUmum(
        jenis=req.jenis,
        kategori=(req.kategori or "").strip() or ("Pemasukan" if req.jenis == "masuk" else "Pengeluaran"),
        jumlah=req.jumlah,
        keterangan=req.keterangan.strip(),
        tgl_transaksi=req.tgl_transaksi or date.today(),
        bukti=(req.bukti or "").strip(),
        id_admin=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    log_activity(db, user, "Kas Umum", "Tambah", f"[{row.jenis.upper()}] {row.keterangan} - Rp {int(row.jumlah):,}".replace(",", "."))
    return {"id": row.id, "message": "Transaksi Kas Umum berhasil disimpan."}


@router.put("/umum/{kas_id}")
def update_kas_umum(
    kas_id: int,
    req: KasUmumUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.query(KasUmum).filter(KasUmum.id == kas_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Data kas tidak ditemukan.")
    if req.jenis is not None:
        if req.jenis not in ("masuk", "keluar"):
            raise HTTPException(status_code=400, detail="Jenis harus 'masuk' atau 'keluar'.")
        row.jenis = req.jenis
    if req.kategori is not None:
        row.kategori = req.kategori.strip()
    if req.jumlah is not None:
        if req.jumlah <= 0:
            raise HTTPException(status_code=400, detail="Jumlah harus lebih dari 0.")
        row.jumlah = req.jumlah
    if req.keterangan is not None:
        row.keterangan = req.keterangan.strip()
    if req.tgl_transaksi is not None:
        row.tgl_transaksi = req.tgl_transaksi
    if req.bukti is not None:
        row.bukti = req.bukti.strip()
    db.commit()
    log_activity(db, user, "Kas Umum", "Edit", f"[{row.jenis.upper()}] {row.keterangan} - Rp {int(row.jumlah):,}".replace(",", "."))
    return {"id": row.id, "message": "Transaksi Kas Umum berhasil diperbarui."}


@router.delete("/umum/{kas_id}")
def delete_kas_umum(
    kas_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.query(KasUmum).filter(KasUmum.id == kas_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Data kas tidak ditemukan.")
    if row.bukti:
        f = DATA_DIR / "uploads" / "bukti" / row.bukti
        if f.is_file():
            f.unlink(missing_ok=True)
    ket_del = row.keterangan
    amt_del = int(row.jumlah or 0)
    db.delete(row)
    db.commit()
    log_activity(db, user, "Kas Umum", "Hapus", f"Menghapus '{ket_del}' - Rp {amt_del:,}".replace(",", "."))
    return {"message": "Transaksi Kas Umum dihapus."}


# --- KAS YASINAN ---

@router.get("/yasinan")
def list_kas_yasinan(
    jenis: str = Query("all"),
    search: str = Query(""),
    mulai: Optional[date] = Query(None),
    akhir: Optional[date] = Query(None),
    limit: int = Query(200, ge=1, le=1000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Hitung running balance kronologis seluruh transaksi yasinan
    all_chron = db.query(KasYasinan).order_by(KasYasinan.tgl_transaksi.asc(), KasYasinan.id.asc()).all()
    running = 0
    history_map: dict[int, tuple[int, int]] = {}
    for item in all_chron:
        lalu = running
        amt = int(item.jumlah or 0)
        running = running + amt if item.jenis == "masuk" else running - amt
        history_map[item.id] = (lalu, running)

    q = db.query(KasYasinan)
    if jenis in ("masuk", "keluar"):
        q = q.filter(KasYasinan.jenis == jenis)
    if mulai:
        q = q.filter(KasYasinan.tgl_transaksi >= mulai)
    if akhir:
        q = q.filter(KasYasinan.tgl_transaksi <= akhir)
    if search.strip():
        q = q.filter(KasYasinan.keterangan.ilike(f"%{search.strip()}%"))

    total_masuk = float(
        db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0))
        .filter(KasYasinan.jenis == "masuk")
        .scalar() or 0
    )
    total_keluar = float(
        db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0))
        .filter(KasYasinan.jenis == "keluar")
        .scalar() or 0
    )
    rows = q.order_by(KasYasinan.tgl_transaksi.desc(), KasYasinan.id.desc()).limit(limit).all()

    sug_rows = (
        db.query(KasYasinan.keterangan)
        .filter(KasYasinan.keterangan.isnot(None), KasYasinan.keterangan != "")
        .distinct()
        .order_by(KasYasinan.keterangan.asc())
        .limit(15)
        .all()
    )
    suggestions = [s[0] for s in sug_rows if s[0]]

    min_dt = all_chron[0].tgl_transaksi.isoformat() if (all_chron and all_chron[0].tgl_transaksi) else date.today().isoformat()

    return {
        "min_date": min_dt,
        "total_masuk": int(total_masuk),
        "total_keluar": int(total_keluar),
        "saldo": int(total_masuk - total_keluar),
        "suggestions": suggestions,
        "items": [
            {
                "id": r.id,
                "jenis": r.jenis,
                "jumlah": int(r.jumlah),
                "keterangan": r.keterangan or "",
                "tgl_transaksi": r.tgl_transaksi.isoformat() if r.tgl_transaksi else "",
                "bukti": r.bukti or "",
                "saldo_lalu": history_map.get(r.id, (0, 0))[0],
                "saldo_sekarang": history_map.get(r.id, (0, 0))[1],
            }
            for r in rows
        ],
    }


@router.post("/yasinan")
def create_kas_yasinan(
    req: KasYasinanCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if req.jenis not in ("masuk", "keluar"):
        raise HTTPException(status_code=400, detail="Jenis harus 'masuk' atau 'keluar'.")
    if req.jumlah <= 0:
        raise HTTPException(status_code=400, detail="Jumlah harus lebih dari 0.")
    row = KasYasinan(
        jenis=req.jenis,
        jumlah=req.jumlah,
        keterangan=req.keterangan.strip(),
        tgl_transaksi=req.tgl_transaksi or date.today(),
        bukti=(req.bukti or "").strip(),
        created_at=datetime.now(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    log_activity(db, user, "Kas Yasinan", "Tambah", f"[{row.jenis.upper()}] {row.keterangan} - Rp {int(row.jumlah):,}".replace(",", "."))
    return {"id": row.id, "message": "Transaksi Kas Yasinan berhasil disimpan."}


@router.put("/yasinan/{yasin_id}")
def update_kas_yasinan(
    yasin_id: int,
    req: KasYasinanUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.query(KasYasinan).filter(KasYasinan.id == yasin_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Data kas yasinan tidak ditemukan.")
    if req.jenis is not None:
        if req.jenis not in ("masuk", "keluar"):
            raise HTTPException(status_code=400, detail="Jenis harus 'masuk' atau 'keluar'.")
        row.jenis = req.jenis
    if req.jumlah is not None:
        if req.jumlah <= 0:
            raise HTTPException(status_code=400, detail="Jumlah harus lebih dari 0.")
        row.jumlah = req.jumlah
    if req.keterangan is not None:
        row.keterangan = req.keterangan.strip()
    if req.tgl_transaksi is not None:
        row.tgl_transaksi = req.tgl_transaksi
    if req.bukti is not None:
        row.bukti = req.bukti.strip()
    db.commit()
    log_activity(db, user, "Kas Yasinan", "Edit", f"[{row.jenis.upper()}] {row.keterangan} - Rp {int(row.jumlah):,}".replace(",", "."))
    return {"id": row.id, "message": "Transaksi Kas Yasinan berhasil diperbarui."}


@router.delete("/yasinan/{yasin_id}")
def delete_kas_yasinan(
    yasin_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.query(KasYasinan).filter(KasYasinan.id == yasin_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Data kas yasinan tidak ditemukan.")
    if row.bukti:
        f = DATA_DIR / "uploads" / "bukti" / row.bukti
        if f.is_file():
            f.unlink(missing_ok=True)
    ket_del = row.keterangan
    amt_del = int(row.jumlah or 0)
    db.delete(row)
    db.commit()
    log_activity(db, user, "Kas Yasinan", "Hapus", f"Menghapus '{ket_del}' - Rp {amt_del:,}".replace(",", "."))
    return {"message": "Transaksi Kas Yasinan dihapus."}
