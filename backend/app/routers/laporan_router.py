import io
from datetime import date
from typing import Optional
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session
import openpyxl

from ..database import get_db
from ..models import User, Warga, PembayaranIuran, KasUmum, KasYasinan, Setting
from ..auth import get_current_user

router = APIRouter(prefix="/api/laporan", tags=["Laporan"])

BULAN_NAMES = [
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]


def _fmt_rp(n: int) -> str:
    return f"Rp {n:,.0f}".replace(",", ".")


@router.get("/ringkasan")
def laporan_ringkasan(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    today = date.today()
    setting = db.query(Setting).filter(Setting.id == 1).first()
    nama_org = setting.nama_organisasi if setting else "RKM & IURAN RT.06"
    link_cek = setting.link_cek if setting else "https://rt06.arscomcopy.com/cek"

    total_iuran = int(db.query(func.coalesce(func.sum(PembayaranIuran.jumlah), 0)).scalar() or 0)
    kas_masuk = int(db.query(func.coalesce(func.sum(KasUmum.jumlah), 0)).filter(KasUmum.jenis == "masuk").scalar() or 0)
    kas_keluar = int(db.query(func.coalesce(func.sum(KasUmum.jumlah), 0)).filter(KasUmum.jenis == "keluar").scalar() or 0)
    saldo_rt = (total_iuran + kas_masuk) - kas_keluar

    yasin_masuk = int(db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0)).filter(KasYasinan.jenis == "masuk").scalar() or 0)
    yasin_keluar = int(db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0)).filter(KasYasinan.jenis == "keluar").scalar() or 0)
    saldo_yasin = yasin_masuk - yasin_keluar

    tgl_str = today.strftime("%d-%m-%Y")
    wa_text_rt = (
        f"📊 *LAPORAN KEUANGAN {nama_org.upper()}*\n"
        f"📅 Per Tanggal: {tgl_str}\n"
        f"--------------------------------\n"
        f"💰 Total Iuran Warga: {_fmt_rp(total_iuran)}\n"
        f"📥 Kas Umum Masuk: {_fmt_rp(kas_masuk)}\n"
        f"📤 Kas Umum Keluar: {_fmt_rp(kas_keluar)}\n"
        f"--------------------------------\n"
        f"🏦 *SALDO KAS RT: {_fmt_rp(saldo_rt)}*\n\n"
        f"Cek status iuran warga:\n{link_cek}"
    )

    wa_text_yasin = (
        f"🕌 *LAPORAN KAS YASINAN {nama_org.upper()}*\n"
        f"📅 Per Tanggal: {tgl_str}\n"
        f"--------------------------------\n"
        f"📥 Total Masuk: {_fmt_rp(yasin_masuk)}\n"
        f"📤 Total Keluar: {_fmt_rp(yasin_keluar)}\n"
        f"--------------------------------\n"
        f"🏦 *SALDO YASINAN: {_fmt_rp(saldo_yasin)}*"
    )

    return {
        "tanggal": today.isoformat(),
        "nama_organisasi": nama_org,
        "ketua": setting.ketua if setting else "",
        "bendahara": setting.bendahara if setting else "",
        "kas_rt": {
            "total_iuran": total_iuran,
            "kas_masuk": kas_masuk,
            "kas_keluar": kas_keluar,
            "saldo": saldo_rt,
        },
        "kas_yasinan": {
            "total_masuk": yasin_masuk,
            "total_keluar": yasin_keluar,
            "saldo": saldo_yasin,
        },
        "wa_text_rt": wa_text_rt,
        "wa_text_yasin": wa_text_yasin,
    }


@router.get("/log")
def log_transaksi(
    sumber: str = Query("all", description="all | iuran | kas_umum | kas_yasinan"),
    limit: int = Query(100, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    warga_map = {w.id: w.nama for w in db.query(Warga.id, Warga.nama).all()}
    items = []

    if sumber in ("all", "iuran"):
        for p in db.query(PembayaranIuran).order_by(PembayaranIuran.tgl_bayar.desc()).limit(limit).all():
            items.append({
                "id": f"iuran-{p.id}",
                "sumber": "Iuran Warga",
                "jenis": "masuk",
                "judul": f"Iuran {warga_map.get(p.id_warga, f'Warga #{p.id_warga}')}",
                "keterangan": f"{BULAN_NAMES[p.bulan]} {p.tahun}",
                "jumlah": int(p.jumlah),
                "tanggal": p.tgl_bayar.isoformat() if p.tgl_bayar else "",
            })

    if sumber in ("all", "kas_umum"):
        for k in db.query(KasUmum).order_by(KasUmum.tgl_transaksi.desc()).limit(limit).all():
            items.append({
                "id": f"kas-{k.id}",
                "sumber": "Kas Umum",
                "jenis": k.jenis,
                "judul": k.keterangan or k.kategori or "Kas Umum",
                "keterangan": k.kategori or k.jenis,
                "jumlah": int(k.jumlah),
                "tanggal": f"{k.tgl_transaksi.isoformat()}T00:00:00" if k.tgl_transaksi else "",
            })

    if sumber in ("all", "kas_yasinan"):
        for y in db.query(KasYasinan).order_by(KasYasinan.tgl_transaksi.desc()).limit(limit).all():
            items.append({
                "id": f"yasin-{y.id}",
                "sumber": "Kas Yasinan",
                "jenis": y.jenis,
                "judul": y.keterangan or "Kas Yasinan",
                "keterangan": "Kas Yasinan",
                "jumlah": int(y.jumlah),
                "tanggal": f"{y.tgl_transaksi.isoformat()}T00:00:00" if y.tgl_transaksi else "",
            })

    items.sort(key=lambda x: x["tanggal"], reverse=True)
    return {"items": items[:limit]}


@router.get("/export-pembayaran")
def export_pembayaran_excel(
    tahun: Optional[int] = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(PembayaranIuran, Warga.nama, Warga.alamat).outerjoin(
        Warga, PembayaranIuran.id_warga == Warga.id
    )
    if tahun:
        q = q.filter(PembayaranIuran.tahun == tahun)
    rows = q.order_by(PembayaranIuran.tgl_bayar.desc()).all()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Pembayaran Iuran"
    ws.append(["ID", "Nama Warga", "Alamat", "Bulan", "Tahun", "Jumlah", "Tanggal Bayar"])
    for p, nama, alamat in rows:
        ws.append([
            p.id,
            nama or f"Warga #{p.id_warga}",
            alamat or "",
            BULAN_NAMES[p.bulan] if 1 <= p.bulan <= 12 else p.bulan,
            p.tahun,
            int(p.jumlah),
            p.tgl_bayar.strftime("%Y-%m-%d %H:%M") if p.tgl_bayar else "",
        ])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    fname = f"pembayaran_rt06_{tahun or 'all'}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )
