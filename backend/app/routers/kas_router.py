from datetime import date, datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User, KasUmum, KasYasinan
from ..auth import get_current_user

router = APIRouter(prefix="/api/kas", tags=["Kas"])


class KasUmumCreate(BaseModel):
    jenis: str  # masuk | keluar
    kategori: Optional[str] = ""
    jumlah: int
    keterangan: str
    tgl_transaksi: Optional[date] = None


class KasYasinanCreate(BaseModel):
    jenis: str  # masuk | keluar
    jumlah: int
    keterangan: str
    tgl_transaksi: Optional[date] = None


# --- KAS UMUM ---

@router.get("/umum")
def list_kas_umum(
    jenis: str = Query("all", description="all | masuk | keluar"),
    search: str = Query(""),
    limit: int = Query(100, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(KasUmum)
    if jenis in ("masuk", "keluar"):
        q = q.filter(KasUmum.jenis == jenis)
    if search.strip():
        s = f"%{search.strip()}%"
        q = q.filter(KasUmum.keterangan.ilike(s) | KasUmum.kategori.ilike(s))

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
    return {
        "total_masuk": int(total_masuk),
        "total_keluar": int(total_keluar),
        "selisih": int(total_masuk - total_keluar),
        "items": [
            {
                "id": r.id,
                "jenis": r.jenis,
                "kategori": r.kategori or "",
                "jumlah": int(r.jumlah),
                "keterangan": r.keterangan or "",
                "tgl_transaksi": r.tgl_transaksi.isoformat() if r.tgl_transaksi else "",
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
        id_admin=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "message": "Transaksi Kas Umum berhasil disimpan."}


@router.delete("/umum/{kas_id}")
def delete_kas_umum(
    kas_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.query(KasUmum).filter(KasUmum.id == kas_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Data kas tidak ditemukan.")
    db.delete(row)
    db.commit()
    return {"message": "Transaksi Kas Umum dihapus."}


# --- KAS YASINAN ---

@router.get("/yasinan")
def list_kas_yasinan(
    jenis: str = Query("all"),
    search: str = Query(""),
    limit: int = Query(100, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(KasYasinan)
    if jenis in ("masuk", "keluar"):
        q = q.filter(KasYasinan.jenis == jenis)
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
    return {
        "total_masuk": int(total_masuk),
        "total_keluar": int(total_keluar),
        "saldo": int(total_masuk - total_keluar),
        "items": [
            {
                "id": r.id,
                "jenis": r.jenis,
                "jumlah": int(r.jumlah),
                "keterangan": r.keterangan or "",
                "tgl_transaksi": r.tgl_transaksi.isoformat() if r.tgl_transaksi else "",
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
        created_at=datetime.now(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "message": "Transaksi Kas Yasinan berhasil disimpan."}


@router.delete("/yasinan/{yasin_id}")
def delete_kas_yasinan(
    yasin_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.query(KasYasinan).filter(KasYasinan.id == yasin_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Data kas yasinan tidak ditemukan.")
    db.delete(row)
    db.commit()
    return {"message": "Transaksi Kas Yasinan dihapus."}
