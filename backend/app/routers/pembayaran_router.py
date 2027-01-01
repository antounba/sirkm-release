from datetime import datetime, date
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User, Warga, PembayaranIuran, Setting
from ..auth import get_current_user
from ..wa_service import send_wa_payment_receipt, normalize_phone
from ..activity import log_activity

router = APIRouter(prefix="/api/pembayaran", tags=["Pembayaran"])

BULAN_NAMES = [
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]


class PembayaranRequest(BaseModel):
    id_warga: int
    tahun: int
    bulan: list[int]
    tarif: Optional[int] = None
    kirim_wa: bool = False


class KoreksiRequest(BaseModel):
    id_warga: int
    tahun: int
    bulan: list[int]


class KirimWaReceiptRequest(BaseModel):
    warga_id: int
    no_hp: str
    nama_warga: str
    bulan_names: list[str]
    tahun: int
    total: int
    petugas: Optional[str] = ""
    save_phone: bool = True


@router.get("/status/{id_warga}")
def status_pembayaran_warga(
    id_warga: int,
    tahun: int = Query(default_factory=lambda: date.today().year),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    warga = db.query(Warga).filter(Warga.id == id_warga).first()
    if not warga:
        raise HTTPException(status_code=404, detail="Warga tidak ditemukan.")

    setting = db.query(Setting).filter(Setting.id == 1).first()
    tarif_default = int(setting.biaya_iuran_bulanan or 10000) if setting else 10000

    rows = (
        db.query(PembayaranIuran)
        .filter(PembayaranIuran.id_warga == id_warga, PembayaranIuran.tahun == tahun)
        .order_by(PembayaranIuran.bulan.asc())
        .all()
    )
    paid = {
        int(r.bulan): {
            "id": r.id,
            "jumlah": int(r.jumlah),
            "tgl_bayar": r.tgl_bayar.isoformat() if r.tgl_bayar else "",
        }
        for r in rows
    }
    return {
        "warga": {
            "id": warga.id,
            "nik": warga.nik or "",
            "nama": warga.nama,
            "no_hp": warga.no_hp or "",
            "alamat": warga.alamat or "",
        },
        "tahun": tahun,
        "tarif_default": tarif_default,
        "bulan_lunas": sorted(paid.keys()),
        "detail_lunas": paid,
    }


@router.post("")
async def create_pembayaran(
    req: PembayaranRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    warga = db.query(Warga).filter(Warga.id == req.id_warga).first()
    if not warga:
        raise HTTPException(status_code=404, detail="Data warga tidak ditemukan.")

    valid_months = sorted({m for m in req.bulan if 1 <= m <= 12})
    if not valid_months:
        raise HTTPException(status_code=400, detail="Pilih minimal 1 bulan pembayaran.")

    # Cegah duplikasi bulan yang sudah dibayar
    existing_months = {
        int(r.bulan)
        for r in db.query(PembayaranIuran.bulan)
        .filter(
            PembayaranIuran.id_warga == req.id_warga,
            PembayaranIuran.tahun == req.tahun,
            PembayaranIuran.bulan.in_(valid_months),
        )
        .all()
    }
    to_insert = [m for m in valid_months if m not in existing_months]
    if not to_insert:
        raise HTTPException(status_code=400, detail="Semua bulan yang dipilih sudah tercatat lunas.")

    setting = db.query(Setting).filter(Setting.id == 1).first()
    tarif = req.tarif if req.tarif and req.tarif > 0 else int(setting.biaya_iuran_bulanan or 10000 if setting else 10000)
    now = datetime.now()

    created_ids = []
    for bln in to_insert:
        row = PembayaranIuran(
            id_warga=req.id_warga,
            bulan=bln,
            tahun=req.tahun,
            jumlah=tarif,
            tgl_bayar=now,
            id_admin=user.id,
        )
        db.add(row)
        db.flush()
        created_ids.append(row.id)

    db.commit()

    total = tarif * len(to_insert)
    bulan_names = [BULAN_NAMES[m] for m in to_insert]
    petugas_name = (user.nama_lengkap or "").strip() or user.username
    log_activity(
        db,
        user,
        "Pembayaran",
        "Bayar Iuran",
        f"{warga.nama} ({', '.join(bulan_names)} {req.tahun}) - Rp {total:,}".replace(",", "."),
    )

    wa_result = None
    warga_hp = normalize_phone(warga.no_hp or "")
    if req.kirim_wa and len(warga_hp) >= 9:
        wa_result = await send_wa_payment_receipt(
            no_hp=warga_hp,
            nama_warga=warga.nama,
            bulan_names=bulan_names,
            tahun=req.tahun,
            total=total,
            petugas=petugas_name,
            db=db,
            warga_id=warga.id,
        )

    return {
        "message": f"Pembayaran {len(to_insert)} bulan berhasil dicatat.",
        "receipt": {
            "ids": created_ids,
            "warga_id": warga.id,
            "nama_warga": warga.nama,
            "alamat": warga.alamat or "",
            "no_hp": warga.no_hp or "",
            "tahun": req.tahun,
            "bulan": to_insert,
            "bulan_names": bulan_names,
            "tarif": tarif,
            "total": total,
            "tgl_bayar": now.isoformat(),
            "petugas": petugas_name,
        },
        "wa": wa_result,
    }


@router.post("/kirim-wa")
async def kirim_wa_receipt_server(
    req: KirimWaReceiptRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    clean_hp = normalize_phone(req.no_hp)
    if len(clean_hp) < 10:
        raise HTTPException(status_code=400, detail="Nomor WhatsApp tidak valid (minimal 10 digit).")

    if req.save_phone and req.warga_id:
        warga = db.query(Warga).filter(Warga.id == req.warga_id).first()
        if warga and normalize_phone(warga.no_hp or "") != clean_hp:
            warga.no_hp = clean_hp
            db.commit()

    petugas_name = (req.petugas or "").strip() or (user.nama_lengkap or "").strip() or user.username
    wa_res = await send_wa_payment_receipt(
        no_hp=clean_hp,
        nama_warga=req.nama_warga,
        bulan_names=req.bulan_names,
        tahun=req.tahun,
        total=int(req.total or 0),
        petugas=petugas_name,
        db=db,
        warga_id=req.warga_id,
    )
    if not wa_res or not wa_res.get("status"):
        reason = (wa_res or {}).get("reason") or (wa_res or {}).get("detail") or "Gagal mengirim pesan via Fonnte."
        raise HTTPException(status_code=400, detail=str(reason))

    log_activity(
        db,
        user,
        "Pembayaran",
        "Kirim WA Server",
        f"Kirim bukti WA ke {clean_hp} untuk {req.nama_warga} ({', '.join(req.bulan_names)} {req.tahun})",
    )
    return {
        "status": True,
        "message": f"Bukti pembayaran terkirim via Server WA ke {clean_hp}.",
        "no_hp": clean_hp,
    }


@router.post("/koreksi")
def koreksi_pembayaran(
    req: KoreksiRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    valid_months = sorted({m for m in req.bulan if 1 <= m <= 12})
    if not valid_months:
        raise HTTPException(status_code=400, detail="Pilih minimal 1 bulan untuk dikoreksi.")

    deleted = (
        db.query(PembayaranIuran)
        .filter(
            PembayaranIuran.id_warga == req.id_warga,
            PembayaranIuran.tahun == req.tahun,
            PembayaranIuran.bulan.in_(valid_months),
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    warga = db.query(Warga).filter(Warga.id == req.id_warga).first()
    nama_w = warga.nama if warga else f"Warga #{req.id_warga}"
    bln_str = ", ".join(BULAN_NAMES[m] for m in valid_months)
    log_activity(db, user, "Pembayaran", "Koreksi", f"Hapus iuran {nama_w} ({bln_str} {req.tahun})")
    return {"message": f"{deleted} catatan pembayaran berhasil dikoreksi/dihapus.", "deleted": deleted}


@router.get("")
def list_pembayaran(
    tahun: Optional[int] = Query(None),
    bulan: Optional[int] = Query(None, ge=1, le=12),
    search: str = Query(""),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=1000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(PembayaranIuran, Warga.nama, Warga.alamat, User.username).outerjoin(
        Warga, PembayaranIuran.id_warga == Warga.id
    ).outerjoin(
        User, PembayaranIuran.id_admin == User.id
    )
    if tahun:
        q = q.filter(PembayaranIuran.tahun == tahun)
    if bulan:
        q = q.filter(PembayaranIuran.bulan == bulan)
    if search.strip():
        s = f"%{search.strip()}%"
        q = q.filter(Warga.nama.ilike(s))

    total = q.count()
    total_nominal = (
        q.with_entities(func.coalesce(func.sum(PembayaranIuran.jumlah), 0)).scalar() or 0
    )
    rows = (
        q.order_by(PembayaranIuran.tgl_bayar.desc(), PembayaranIuran.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    items = [
        {
            "id": p.id,
            "id_warga": p.id_warga,
            "nama_warga": nama or f"Warga #{p.id_warga}",
            "alamat": alamat or "",
            "bulan": p.bulan,
            "nama_bulan": BULAN_NAMES[p.bulan] if 1 <= p.bulan <= 12 else str(p.bulan),
            "tahun": p.tahun,
            "jumlah": int(p.jumlah),
            "tgl_bayar": p.tgl_bayar.isoformat() if p.tgl_bayar else "",
            "petugas": petugas or "-",
        }
        for p, nama, alamat, petugas in rows
    ]
    return {
        "total": total,
        "total_nominal": int(total_nominal),
        "page": page,
        "limit": limit,
        "items": items,
    }


@router.get("/tunggakan")
def list_tunggakan(
    tahun: int = Query(default_factory=lambda: date.today().year),
    search: str = Query(""),
    only_unpaid: bool = Query(True),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    setting = db.query(Setting).filter(Setting.id == 1).first()
    tarif = int(setting.biaya_iuran_bulanan or 10000) if setting else 10000

    warga_q = db.query(Warga).filter(Warga.status == "aktif")
    if search.strip():
        warga_q = warga_q.filter(Warga.nama.ilike(f"%{search.strip()}%"))
    warga_list = warga_q.order_by(Warga.nama.asc()).all()

    paid_rows = (
        db.query(PembayaranIuran.id_warga, PembayaranIuran.bulan, PembayaranIuran.jumlah)
        .filter(PembayaranIuran.tahun == tahun)
        .all()
    )
    paid_map: dict[int, set[int]] = {}
    amount_map: dict[int, int] = {}
    for id_w, bln, jml in paid_rows:
        paid_map.setdefault(id_w, set()).add(int(bln))
        amount_map[id_w] = amount_map.get(id_w, 0) + int(jml)

    # Jika tahun berjalan, hitung kewajiban sampai bulan sekarang; jika tahun lalu, 12 bulan penuh
    today = date.today()
    max_bulan = today.month if tahun == today.year else 12

    items = []
    total_tunggakan = 0
    for w in warga_list:
        lunas = sorted(paid_map.get(w.id, set()))
        belum = [m for m in range(1, max_bulan + 1) if m not in lunas]
        nominal_tunggakan = len(belum) * tarif
        if only_unpaid and not belum:
            continue
        total_tunggakan += nominal_tunggakan
        items.append({
            "id_warga": w.id,
            "nama": w.nama,
            "no_hp": w.no_hp or "",
            "alamat": w.alamat or "",
            "bulan_lunas": lunas,
            "bulan_belum": belum,
            "jumlah_lunas": len(lunas),
            "jumlah_belum": len(belum),
            "total_bayar": amount_map.get(w.id, 0),
            "nominal_tunggakan": nominal_tunggakan,
        })

    return {
        "tahun": tahun,
        "batas_bulan": max_bulan,
        "tarif": tarif,
        "total_warga": len(items),
        "total_tunggakan": total_tunggakan,
        "items": items,
    }


@router.get("/rekap-personal/{id_warga}")
def rekap_personal(
    id_warga: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    warga = db.query(Warga).filter(Warga.id == id_warga).first()
    if not warga:
        raise HTTPException(status_code=404, detail="Warga tidak ditemukan.")

    rows = (
        db.query(PembayaranIuran)
        .filter(PembayaranIuran.id_warga == id_warga)
        .order_by(PembayaranIuran.tahun.desc(), PembayaranIuran.bulan.asc())
        .all()
    )
    by_year: dict[int, dict] = {}
    for r in rows:
        y = int(r.tahun)
        if y not in by_year:
            by_year[y] = {"tahun": y, "bulan_lunas": [], "total_bayar": 0}
        if int(r.bulan) not in by_year[y]["bulan_lunas"]:
            by_year[y]["bulan_lunas"].append(int(r.bulan))
        by_year[y]["total_bayar"] += int(r.jumlah)

    return {
        "warga": {
            "id": warga.id,
            "nik": warga.nik or "",
            "nama": warga.nama,
            "no_hp": warga.no_hp or "",
            "alamat": warga.alamat or "",
            "status": warga.status,
        },
        "rekap": sorted(by_year.values(), key=lambda x: x["tahun"], reverse=True),
    }
