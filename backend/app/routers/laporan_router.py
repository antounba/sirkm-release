import io
import json
import re
from datetime import date, datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse, Response
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
import openpyxl

from ..database import get_db
from ..models import User, Warga, PembayaranIuran, KasUmum, KasYasinan, Setting, RekapSetoranHistory
from ..auth import get_current_user
from ..activity import log_activity
from ..pdf_service import (
    build_daftar_pembayaran_pdf,
    build_realisasi_pdf,
    build_detail_pdf,
    build_yasinan_pdf,
    build_kas_umum_pdf,
    build_tunggakan_pdf,
    build_warga_pdf,
    build_kartu_warga_pdf,
    build_rekap_setoran_pdf,
    build_mutasi_group_pdf,
)
from ..excel_service import build_pembayaran_excel

router = APIRouter(prefix="/api/laporan", tags=["Laporan"])

BULAN_NAMES = [
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]
BULAN_SHORT = ["", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Ags", "Sep", "Okt", "Nov", "Des"]

WARNA_PASTEL = [
    "#fef08a",  # Kuning
    "#fbcfe8",  # Pink
    "#bbf7d0",  # Hijau Muda
    "#bfdbfe",  # Biru Muda
    "#e9d5ff",  # Ungu
    "#fed7aa",  # Orange
    "#99f6e4",  # Teal
    "#fde047",  # Kuning Terang
    "#a7f3d0",  # Emerald
    "#fecaca",  # Rose
]


def _fmt_rp(n: int) -> str:
    return f"Rp {n:,.0f}".replace(",", ".")


def _serialize_setting_info(s: Setting | None) -> dict:
    if not s:
        return {
            "nama_organisasi": "RKM & IURAN RT.06",
            "alamat": "",
            "logo": "logo_1768532541.png",
            "ketua": "",
            "bendahara": "",
            "link_cek": "https://sirkm.arscomcopy.com/cek",
        }
    return {
        "nama_organisasi": s.nama_organisasi or "RKM & IURAN RT.06",
        "alamat": s.alamat or "",
        "logo": s.logo or "logo_1768532541.png",
        "ketua": s.ketua or "",
        "bendahara": s.bendahara or "",
        "link_cek": s.link_cek or "https://sirkm.arscomcopy.com/cek",
    }


def _build_daftar_pembayaran_data(
    db: Session,
    tahun: Optional[int],
    status_bayar: str,
    search: str,
) -> dict:
    target_year = tahun or date.today().year
    setting = db.query(Setting).filter(Setting.id == 1).first()
    biaya_per_bulan = int(setting.biaya_iuran_bulanan or 10000) if setting else 10000
    total_seharusnya = biaya_per_bulan * 12

    year_rows = db.query(PembayaranIuran.tahun).distinct().order_by(PembayaranIuran.tahun.asc()).all()
    list_tahun = sorted({int(r[0]) for r in year_rows if r[0]} | {date.today().year, target_year})

    # Ambil semua transaksi tahun target untuk kamus warna per tanggal bayar & matriks bulan
    pay_rows = (
        db.query(PembayaranIuran)
        .filter(PembayaranIuran.tahun == target_year)
        .order_by(PembayaranIuran.tgl_bayar.asc(), PembayaranIuran.id.asc())
        .all()
    )

    tgl_stats: dict[str, dict] = {}
    pay_map: dict[int, dict[int, dict]] = {}
    for p in pay_rows:
        tgl_db = p.tgl_bayar.strftime("%Y-%m-%d") if p.tgl_bayar else ""
        if tgl_db and tgl_db > "1000-01-01":
            if tgl_db not in tgl_stats:
                tgl_stats[tgl_db] = {"tx": 0, "nominal": 0}
            tgl_stats[tgl_db]["tx"] += 1
            tgl_stats[tgl_db]["nominal"] += int(p.jumlah or 0)
        pay_map.setdefault(p.id_warga, {})[int(p.bulan)] = {
            "jumlah": int(p.jumlah or 0),
            "tgl_db": tgl_db,
            "tgl_short": p.tgl_bayar.strftime("%d/%m/%y") if p.tgl_bayar else "-",
        }

    kamus_warna: dict[str, str] = {}
    rekap_legend: list[dict] = []
    for idx, tgl_db in enumerate(sorted(tgl_stats.keys())):
        color = WARNA_PASTEL[idx % len(WARNA_PASTEL)]
        kamus_warna[tgl_db] = color
        dt = datetime.strptime(tgl_db, "%Y-%m-%d")
        rekap_legend.append({
            "tgl_db": tgl_db,
            "tgl_formatted": dt.strftime("%d/%m/%Y"),
            "color": color,
            "total_tx": tgl_stats[tgl_db]["tx"],
            "total_nominal": tgl_stats[tgl_db]["nominal"],
        })

    warga_q = db.query(Warga).filter(Warga.status == "aktif")
    if search.strip():
        warga_q = warga_q.filter(Warga.nama.ilike(f"%{search.strip()}%"))
    warga_rows = warga_q.order_by(Warga.nama.asc()).all()

    warga_items = []
    for w in warga_rows:
        w_pays = pay_map.get(w.id, {})
        bulan_dict = {}
        total_bayar = 0
        for m in range(1, 13):
            if m in w_pays:
                cell = w_pays[m]
                total_bayar += cell["jumlah"]
                bulan_dict[str(m)] = {
                    "jumlah": cell["jumlah"],
                    "tgl_short": cell["tgl_short"],
                    "tgl_db": cell["tgl_db"],
                    "color": kamus_warna.get(cell["tgl_db"], "#fef08a"),
                }
            else:
                bulan_dict[str(m)] = None

        sisa = max(0, total_seharusnya - total_bayar)
        is_lunas = total_bayar >= total_seharusnya
        if status_bayar == "lunas" and not is_lunas:
            continue
        if status_bayar == "belum_lunas" and is_lunas:
            continue

        warga_items.append({
            "id": w.id,
            "nama": w.nama or "",
            "alamat": w.alamat or "",
            "no_hp": w.no_hp or "",
            "bulan": bulan_dict,
            "total_bayar": total_bayar,
            "sisa": sisa,
            "lunas": is_lunas,
        })

    return {
        "tahun": target_year,
        "list_tahun": list_tahun,
        "biaya_per_bulan": biaya_per_bulan,
        "total_seharusnya": total_seharusnya,
        "settings": _serialize_setting_info(setting),
        "rekap_legend": rekap_legend,
        "warga": warga_items,
    }


@router.get("/daftar-pembayaran")
def daftar_pembayaran_matriks(
    tahun: Optional[int] = Query(None),
    status_bayar: str = Query("semua", description="semua | lunas | belum_lunas"),
    search: str = Query(""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _build_daftar_pembayaran_data(db, tahun, status_bayar, search)


@router.get("/export-matriks")
def export_matriks_excel(
    tahun: Optional[int] = Query(None),
    status_bayar: str = Query("semua"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = _build_daftar_pembayaran_data(db, tahun, status_bayar, "")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"Matriks {data['tahun']}"
    ws.append(["No", "ID", "Nama Warga", *BULAN_SHORT[1:], "Total", "Sisa"])

    for idx, w in enumerate(data["warga"], start=1):
        row = [idx, w["id"], w["nama"]]
        for m in range(1, 13):
            cell = w["bulan"].get(str(m))
            row.append(cell["jumlah"] if cell else 0)
        row.append(w["total_bayar"])
        row.append("LUNAS" if w["sisa"] == 0 else w["sisa"])
        ws.append(row)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    fname = f"daftar_pembayaran_{data['tahun']}_{status_bayar}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/pdf/daftar-pembayaran")
def pdf_daftar_pembayaran(
    tahun: Optional[int] = Query(None),
    status_bayar: str = Query("semua"),
    search: str = Query(""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = _build_daftar_pembayaran_data(db, tahun, status_bayar, search)
    pdf_bytes = build_daftar_pembayaran_pdf(data)
    fname = f"Daftar_Pembayaran_{data['tahun']}_{status_bayar}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/pdf/realisasi")
def pdf_realisasi_kas(
    jenis: str = Query("rkm", description="rkm | yasinan"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ringkasan = laporan_ringkasan(user=user, db=db)
    j_clean = "yasinan" if (jenis or "").strip().lower() == "yasinan" else "rkm"
    pdf_bytes = build_realisasi_pdf(ringkasan, jenis=j_clean)
    fname = "Laporan_Realisasi_Kas_Yasinan.pdf" if j_clean == "yasinan" else "Laporan_Realisasi_Kas_RKM.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/pdf/detail")
def pdf_laporan_detail(
    jenis: str = Query("detail"),
    tgl_mulai: Optional[date] = Query(None),
    tgl_selesai: Optional[date] = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    detail = laporan_detail(jenis=jenis, tgl_mulai=tgl_mulai, tgl_selesai=tgl_selesai, user=user, db=db)
    pdf_bytes = build_detail_pdf(detail)
    fname = f"Laporan_Kas_{jenis}_{detail['tgl_mulai']}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/pdf/yasinan")
def pdf_rekap_yasinan(
    mulai: Optional[date] = Query(None),
    akhir: Optional[date] = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from .kas_router import list_kas_yasinan

    yasin_data = list_kas_yasinan(jenis="all", search="", mulai=mulai, akhir=akhir, limit=1000, user=user, db=db)
    setting = db.query(Setting).filter(Setting.id == 1).first()
    s_info = _serialize_setting_info(setting)
    pdf_bytes = build_yasinan_pdf(
        yasin_data,
        s_info,
        mulai.isoformat() if mulai else "",
        akhir.isoformat() if akhir else "",
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=Rekap_Kas_Yasinan.pdf"},
    )


@router.get("/pdf/kas-umum")
def pdf_rekap_kas_umum(
    mulai: Optional[date] = Query(None),
    akhir: Optional[date] = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from .kas_router import list_kas_umum

    kas_data = list_kas_umum(jenis="all", search="", mulai=mulai, akhir=akhir, limit=1000, user=user, db=db)
    setting = db.query(Setting).filter(Setting.id == 1).first()
    s_info = _serialize_setting_info(setting)
    pdf_bytes = build_kas_umum_pdf(
        kas_data,
        s_info,
        mulai.isoformat() if mulai else "",
        akhir.isoformat() if akhir else "",
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=Rekap_Kas_Umum.pdf"},
    )


@router.get("/detail")
def laporan_detail(
    jenis: str = Query("detail", description="detail | harian"),
    tgl_mulai: Optional[date] = Query(None),
    tgl_selesai: Optional[date] = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    today = date.today()
    start_date = tgl_mulai or today.replace(day=1)
    end_date = tgl_selesai or today
    start_dt = datetime(start_date.year, start_date.month, start_date.day, 0, 0, 0)
    end_dt = datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59)

    # 1. Saldo Awal sebelum tgl_mulai
    iuran_awal = int(
        db.query(func.coalesce(func.sum(PembayaranIuran.jumlah), 0))
        .filter(PembayaranIuran.tgl_bayar < start_dt)
        .scalar() or 0
    )
    kas_in_awal = int(
        db.query(func.coalesce(func.sum(KasUmum.jumlah), 0))
        .filter(KasUmum.jenis == "masuk", KasUmum.tgl_transaksi < start_date)
        .scalar() or 0
    )
    kas_out_awal = int(
        db.query(func.coalesce(func.sum(KasUmum.jumlah), 0))
        .filter(KasUmum.jenis == "keluar", KasUmum.tgl_transaksi < start_date)
        .scalar() or 0
    )
    saldo_awal = (iuran_awal + kas_in_awal) - kas_out_awal

    # 2. Transaksi dalam periode [start_date, end_date]
    warga_map = {w.id: w.nama for w in db.query(Warga.id, Warga.nama).all()}
    raw_entries: list[dict] = []

    iuran_rows = (
        db.query(PembayaranIuran)
        .filter(PembayaranIuran.tgl_bayar >= start_dt, PembayaranIuran.tgl_bayar <= end_dt)
        .all()
    )
    for p in iuran_rows:
        dt_str = p.tgl_bayar.strftime("%Y-%m-%d") if p.tgl_bayar else start_date.isoformat()
        sort_ts = p.tgl_bayar.isoformat() if p.tgl_bayar else f"{dt_str}T00:00:00"
        nama = warga_map.get(p.id_warga, f"Warga #{p.id_warga}")
        bln_nm = BULAN_NAMES[p.bulan] if 1 <= p.bulan <= 12 else str(p.bulan)
        raw_entries.append({
            "tgl": dt_str,
            "sort_ts": sort_ts,
            "sumber": "Iuran Warga",
            "keterangan": f"Pembayaran Iuran: {nama} ({bln_nm} {p.tahun})",
            "masuk": int(p.jumlah or 0),
            "keluar": 0,
        })

    kas_rows = (
        db.query(KasUmum)
        .filter(KasUmum.tgl_transaksi >= start_date, KasUmum.tgl_transaksi <= end_date)
        .all()
    )
    for k in kas_rows:
        dt_str = k.tgl_transaksi.isoformat() if k.tgl_transaksi else start_date.isoformat()
        amt = int(k.jumlah or 0)
        raw_entries.append({
            "tgl": dt_str,
            "sort_ts": f"{dt_str}T00:00:00",
            "sumber": "Kas Umum",
            "keterangan": k.keterangan or k.kategori or "Kas Umum",
            "masuk": amt if k.jenis == "masuk" else 0,
            "keluar": amt if k.jenis == "keluar" else 0,
        })

    raw_entries.sort(key=lambda x: x["sort_ts"])

    items: list[dict] = []
    saldo_berjalan = saldo_awal
    total_masuk_periode = 0
    total_keluar_periode = 0

    if jenis == "harian":
        daily: dict[str, dict] = {}
        for row in raw_entries:
            d = row["tgl"]
            if d not in daily:
                daily[d] = {"tgl": d, "masuk": 0, "keluar": 0}
            daily[d]["masuk"] += row["masuk"]
            daily[d]["keluar"] += row["keluar"]

        for d in sorted(daily.keys()):
            in_amt = daily[d]["masuk"]
            out_amt = daily[d]["keluar"]
            total_masuk_periode += in_amt
            total_keluar_periode += out_amt
            saldo_berjalan += in_amt - out_amt
            items.append({
                "tgl": d,
                "sumber": "Rekap Harian",
                "keterangan": "Akumulasi Transaksi Harian",
                "masuk": in_amt,
                "keluar": out_amt,
                "saldo": saldo_berjalan,
            })
    else:
        for row in raw_entries:
            in_amt = row["masuk"]
            out_amt = row["keluar"]
            total_masuk_periode += in_amt
            total_keluar_periode += out_amt
            saldo_berjalan += in_amt - out_amt
            items.append({
                "tgl": row["tgl"],
                "sumber": row["sumber"],
                "keterangan": row["keterangan"],
                "masuk": in_amt,
                "keluar": out_amt,
                "saldo": saldo_berjalan,
            })

    setting = db.query(Setting).filter(Setting.id == 1).first()
    return {
        "jenis": jenis,
        "tgl_mulai": start_date.isoformat(),
        "tgl_selesai": end_date.isoformat(),
        "saldo_awal": saldo_awal,
        "total_masuk": total_masuk_periode,
        "total_keluar": total_keluar_periode,
        "saldo_akhir": saldo_awal + total_masuk_periode - total_keluar_periode,
        "settings": _serialize_setting_info(setting),
        "items": items,
    }


@router.get("/ringkasan")
def laporan_ringkasan(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    today = date.today()
    setting = db.query(Setting).filter(Setting.id == 1).first()
    s_info = _serialize_setting_info(setting)
    nama_org = s_info["nama_organisasi"]
    link_cek = s_info["link_cek"]

    total_iuran = int(db.query(func.coalesce(func.sum(PembayaranIuran.jumlah), 0)).scalar() or 0)
    kas_masuk = int(db.query(func.coalesce(func.sum(KasUmum.jumlah), 0)).filter(KasUmum.jenis == "masuk").scalar() or 0)
    kas_keluar = int(db.query(func.coalesce(func.sum(KasUmum.jumlah), 0)).filter(KasUmum.jenis == "keluar").scalar() or 0)
    saldo_rt = (total_iuran + kas_masuk) - kas_keluar

    yasin_masuk = int(db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0)).filter(KasYasinan.jenis == "masuk").scalar() or 0)
    yasin_keluar = int(db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0)).filter(KasYasinan.jenis == "keluar").scalar() or 0)
    saldo_yasin = yasin_masuk - yasin_keluar

    tgl_str = today.strftime("%d-%m-%Y")
    wa_text_rt = (
        f"📊 *LAPORAN REALISASI KAS KEUANGAN*\n"
        f"*{nama_org.upper()}*\n"
        f"📅 Per Tanggal: {tgl_str}\n"
        f"──────────────────────────\n\n"
        f"*💰 RINGKASAN PEMASUKAN*\n"
        f"• Total Iuran Warga : {_fmt_rp(total_iuran)}\n"
        f"• Pemasukan Lainnya : {_fmt_rp(kas_masuk)}\n\n"
        f"*💸 REALISASI PENGELUARAN*\n"
        f"• Total Pengeluaran : {_fmt_rp(kas_keluar)}\n"
        f"──────────────────────────\n\n"
        f"*💵 SALDO AKHIR SAAT INI*\n"
        f"👉 *{_fmt_rp(saldo_rt)}*\n\n"
        f"💡 _Informasi detail & rincian iuran warga dapat diakses di:_\n"
        f"🔗 {link_cek}"
    )

    yasin_wilayah = re.sub(r"^\s*RKM\s*&?\s*IURAN\s*", "", nama_org, flags=re.IGNORECASE).strip() or "RT.06"
    wa_text_yasin = (
        f"🕌 *LAPORAN KAS YASINAN {yasin_wilayah.upper()}*\n"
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
        "alamat": s_info["alamat"],
        "logo": s_info["logo"],
        "link_cek": link_cek,
        "ketua": s_info["ketua"],
        "bendahara": s_info["bendahara"],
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
    tahun: Optional[int] = Query(None),
    limit: int = Query(100, ge=1, le=1000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    warga_map = {w.id: w.nama for w in db.query(Warga.id, Warga.nama).all()}
    items = []
    d_start = date(tahun, 1, 1) if tahun else None
    d_end = date(tahun, 12, 31) if tahun else None

    if sumber in ("all", "iuran"):
        q_iuran = db.query(PembayaranIuran)
        if d_start and d_end:
            q_iuran = q_iuran.filter(
                func.date(PembayaranIuran.tgl_bayar) >= d_start.isoformat(),
                func.date(PembayaranIuran.tgl_bayar) <= d_end.isoformat(),
            )
        for p in q_iuran.order_by(PembayaranIuran.tgl_bayar.desc()).limit(limit).all():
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
        q_umum = db.query(KasUmum)
        if d_start and d_end:
            q_umum = q_umum.filter(KasUmum.tgl_transaksi >= d_start, KasUmum.tgl_transaksi <= d_end)
        for k in q_umum.order_by(KasUmum.tgl_transaksi.desc()).limit(limit).all():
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
        q_yasin = db.query(KasYasinan)
        if d_start and d_end:
            q_yasin = q_yasin.filter(KasYasinan.tgl_transaksi >= d_start, KasYasinan.tgl_transaksi <= d_end)
        for y in q_yasin.order_by(KasYasinan.tgl_transaksi.desc()).limit(limit).all():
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
    xlsx_bytes = build_pembayaran_excel(db, tahun)
    fname = f"Laporan_Pembayaran_RKM_RT06_{tahun or 'Semua'}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/pdf/daftar-pembayaran")
def pdf_daftar_pembayaran(
    tahun: Optional[int] = Query(None),
    status_bayar: str = Query("semua"),
    search: str = Query(""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = _build_daftar_pembayaran_data(db, tahun, status_bayar, search)
    pdf_bytes = build_daftar_pembayaran_pdf(data)
    fname = f"Daftar_Pembayaran_{data['tahun']}_{status_bayar}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/pdf/realisasi")
def pdf_realisasi_kas(
    jenis: str = Query("rkm", description="rkm | yasinan"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ringkasan = laporan_ringkasan(user=user, db=db)
    j_clean = "yasinan" if (jenis or "").strip().lower() == "yasinan" else "rkm"
    pdf_bytes = build_realisasi_pdf(ringkasan, jenis=j_clean)
    fname = "Laporan_Realisasi_Kas_Yasinan.pdf" if j_clean == "yasinan" else "Laporan_Realisasi_Kas_RKM.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/pdf/detail")
def pdf_laporan_detail(
    jenis: str = Query("detail"),
    tgl_mulai: Optional[date] = Query(None),
    tgl_selesai: Optional[date] = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    detail = laporan_detail(jenis=jenis, tgl_mulai=tgl_mulai, tgl_selesai=tgl_selesai, user=user, db=db)
    pdf_bytes = build_detail_pdf(detail)
    fname = f"Laporan_Kas_{jenis}_{detail['tgl_mulai']}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/pdf/yasinan")
def pdf_rekap_yasinan(
    mulai: Optional[date] = Query(None),
    akhir: Optional[date] = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from .kas_router import list_kas_yasinan

    yasin_data = list_kas_yasinan(jenis="all", search="", mulai=mulai, akhir=akhir, limit=1000, user=user, db=db)
    setting = db.query(Setting).filter(Setting.id == 1).first()
    s_info = _serialize_setting_info(setting)
    pdf_bytes = build_yasinan_pdf(
        yasin_data,
        s_info,
        mulai.isoformat() if mulai else "",
        akhir.isoformat() if akhir else "",
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=Rekap_Kas_Yasinan.pdf"},
    )


@router.get("/pdf/kas-umum")
def pdf_rekap_kas_umum(
    mulai: Optional[date] = Query(None),
    akhir: Optional[date] = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from .kas_router import list_kas_umum

    kas_data = list_kas_umum(jenis="all", search="", mulai=mulai, akhir=akhir, limit=1000, user=user, db=db)
    setting = db.query(Setting).filter(Setting.id == 1).first()
    s_info = _serialize_setting_info(setting)
    pdf_bytes = build_kas_umum_pdf(
        kas_data,
        s_info,
        mulai.isoformat() if mulai else "",
        akhir.isoformat() if akhir else "",
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=Rekap_Kas_Umum.pdf"},
    )


@router.get("/pdf/tunggakan")
def pdf_tunggakan(
    tahun: Optional[int] = Query(None),
    search: str = Query(""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from .pembayaran_router import list_tunggakan

    target_year = tahun or date.today().year
    tunggakan_data = list_tunggakan(
        tahun=target_year, search=search, only_unpaid=True, user=user, db=db
    )
    setting = db.query(Setting).filter(Setting.id == 1).first()
    s_info = _serialize_setting_info(setting)
    pdf_bytes = build_tunggakan_pdf(tunggakan_data, s_info, search=search)
    fname = f"Laporan_Tunggakan_{target_year}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/pdf/warga")
def pdf_data_warga(
    status: str = Query("all"),
    search: str = Query(""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Warga)
    if status in ("aktif", "tidak aktif"):
        q = q.filter(Warga.status == status)
    if search.strip():
        s = f"%{search.strip()}%"
        q = q.filter(
            or_(
                Warga.nama.ilike(s),
                Warga.nik.ilike(s),
                Warga.no_hp.ilike(s),
                Warga.alamat.ilike(s),
            )
        )
    rows = q.order_by(Warga.nama.asc()).all()
    items = [
        {
            "id": w.id,
            "nik": w.nik or "",
            "nama": w.nama or "",
            "no_hp": w.no_hp or "",
            "alamat": w.alamat or "",
            "status": w.status or "aktif",
        }
        for w in rows
    ]
    setting = db.query(Setting).filter(Setting.id == 1).first()
    s_info = _serialize_setting_info(setting)
    pdf_bytes = build_warga_pdf(items, s_info, status_filter=status, search=search)
    status_slug = re.sub(r"[^a-z0-9]+", "_", (status or "all").lower()).strip("_") or "all"
    fname = f"Laporan_Data_Warga_{status_slug}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/pdf/kartu-warga")
def pdf_kartu_warga(
    ids: str = Query(..., description="ID warga dipisah koma"),
    tahun: Optional[int] = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    id_list: list[int] = []
    for part in (ids or "").split(","):
        p = part.strip()
        if p.isdigit():
            val = int(p)
            if val not in id_list:
                id_list.append(val)
    if not id_list:
        raise HTTPException(status_code=400, detail="Pilih minimal satu warga terlebih dahulu.")

    rows = (
        db.query(Warga)
        .filter(Warga.id.in_(id_list))
        .order_by(Warga.nama.asc())
        .all()
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Data warga terpilih tidak ditemukan.")

    items = [
        {
            "id": w.id,
            "nama": w.nama or "",
            "no_hp": w.no_hp or "",
            "alamat": w.alamat or "",
        }
        for w in rows
    ]
    setting = db.query(Setting).filter(Setting.id == 1).first()
    biaya = int(setting.biaya_iuran_bulanan or 10000) if setting else 10000
    target_year = tahun or date.today().year
    pdf_bytes = build_kartu_warga_pdf(items, _serialize_setting_info(setting), target_year, biaya)
    fname = f"Kartu_Iuran_{target_year}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


def _parse_iso_date(val: Optional[str], fallback: date) -> date:
    if not val:
        return fallback
    try:
        return date.fromisoformat(val.strip()[:10])
    except Exception:
        return fallback


def _build_rekap_setoran_data(
    db: Session,
    tgl_mulai: Optional[str],
    tgl_selesai: Optional[str],
) -> dict:
    today = date.today()
    d_start = _parse_iso_date(tgl_mulai, today)
    d_end = _parse_iso_date(tgl_selesai, today)
    if d_start > d_end:
        d_start, d_end = d_end, d_start

    iuran_rows = (
        db.query(PembayaranIuran)
        .filter(
            func.date(PembayaranIuran.tgl_bayar) >= d_start.isoformat(),
            func.date(PembayaranIuran.tgl_bayar) <= d_end.isoformat(),
        )
        .all()
    )
    jumlah_iuran = sum(int(p.jumlah or 0) for p in iuran_rows)
    total_transaksi = len(iuran_rows)
    total_warga = len({p.id_warga for p in iuran_rows})

    # Uraikan pembayaran per tahun bayar (misal 2026 berapa, 2027 berapa, dst.)
    by_year: dict[int, dict] = {}
    for p in iuran_rows:
        yr = int(p.tahun or d_start.year)
        bln = int(p.bulan or 0)
        entry = by_year.setdefault(yr, {"tahun": yr, "bulans": set(), "jumlah": 0, "transaksi": 0, "warga": set()})
        if 1 <= bln <= 12:
            entry["bulans"].add(bln)
        entry["jumlah"] += int(p.jumlah or 0)
        entry["transaksi"] += 1
        entry["warga"].add(p.id_warga)

    items = []
    for yr in sorted(by_year.keys()):
        info = by_year[yr]
        bulans = sorted(info["bulans"])
        if bulans:
            b1_s = BULAN_SHORT[bulans[0]]
            b2_s = BULAN_SHORT[bulans[-1]]
            jenis_yr = f"RKM {b1_s} {yr}" if bulans[0] == bulans[-1] else f"RKM {b1_s}-{b2_s} {yr}"
        else:
            jenis_yr = f"RKM {yr}"
        items.append({
            "key": f"iuran-{yr}",
            "tahun": yr,
            "sumber": "iuran",
            "jenis": jenis_yr,
            "jumlah": info["jumlah"],
            "total_transaksi": info["transaksi"],
            "total_warga": len(info["warga"]),
        })

    if items:
        jenis_pembayaran = ", ".join(it["jenis"] for it in items)
    else:
        if d_start.year == d_end.year and d_start.month == d_end.month:
            jenis_pembayaran = f"RKM {BULAN_SHORT[d_start.month]} {d_start.year}"
        elif d_start.year == d_end.year:
            jenis_pembayaran = f"RKM {BULAN_SHORT[d_start.month]}-{BULAN_SHORT[d_end.month]} {d_start.year}"
        else:
            jenis_pembayaran = f"RKM {BULAN_SHORT[d_start.month]} {d_start.year}-{BULAN_SHORT[d_end.month]} {d_end.year}"
        items.append({
            "key": f"iuran-{d_start.year}",
            "tahun": d_start.year,
            "sumber": "iuran",
            "jenis": jenis_pembayaran,
            "jumlah": 0,
            "total_transaksi": 0,
            "total_warga": 0,
        })

    # Ambil juga Pemasukan Kas Umum pada rentang tanggal sebagai opsi tambahan yang bisa dipilih
    kas_masuk_rows = (
        db.query(KasUmum)
        .filter(
            KasUmum.jenis == "masuk",
            KasUmum.tgl_transaksi >= d_start,
            KasUmum.tgl_transaksi <= d_end,
        )
        .order_by(KasUmum.tgl_transaksi.asc(), KasUmum.id.asc())
        .all()
    )
    kas_masuk_items = [
        {
            "key": f"kas-masuk-{k.id}",
            "sumber": "kas_masuk",
            "tgl_transaksi": k.tgl_transaksi.isoformat() if k.tgl_transaksi else "",
            "jenis": (k.keterangan or k.kategori or "Dana Masuk").strip(),
            "kategori": (k.kategori or "Dana Masuk").strip(),
            "jumlah": int(k.jumlah or 0),
        }
        for k in kas_masuk_rows
    ]

    keluar_rows = (
        db.query(KasUmum)
        .filter(
            KasUmum.jenis == "keluar",
            KasUmum.tgl_transaksi >= d_start,
            KasUmum.tgl_transaksi <= d_end,
        )
        .order_by(KasUmum.tgl_transaksi.asc(), KasUmum.id.asc())
        .all()
    )
    pengeluaran_items = []
    bisaroh_rows = []
    for k in keluar_rows:
        kat = (k.kategori or "").strip()
        ket = (k.keterangan or "").strip()
        is_bisaroh = kat.lower() == "bisaroh"
        if is_bisaroh:
            bisaroh_rows.append(k)
        if ket:
            lbl = ket if (not kat or ket.lower().startswith(kat.lower())) else f"{kat.upper()} {ket}"
        else:
            lbl = kat.upper() if kat else "PENGELUARAN"
        pengeluaran_items.append({
            "key": f"kas-keluar-{k.id}",
            "id": k.id,
            "tgl_transaksi": k.tgl_transaksi.isoformat() if k.tgl_transaksi else "",
            "kategori": kat or "Pengeluaran",
            "keterangan": ket,
            "label": lbl,
            "jumlah": int(k.jumlah or 0),
            "is_bisaroh": is_bisaroh,
        })

    total_bisaroh = sum(int(k.jumlah or 0) for k in bisaroh_rows)
    bisaroh_items = [
        {
            "id": k.id,
            "tgl_transaksi": k.tgl_transaksi.isoformat() if k.tgl_transaksi else "",
            "keterangan": k.keterangan or "",
            "jumlah": int(k.jumlah or 0),
        }
        for k in bisaroh_rows
    ]
    if len(bisaroh_rows) == 1:
        ket = (bisaroh_rows[0].keterangan or "").strip()
        if ket:
            bisaroh_label = ket if ket.lower().startswith("bisaroh") else f"BISAROH {ket}"
        else:
            bisaroh_label = "BISAROH"
    elif len(bisaroh_rows) > 1:
        bisaroh_label = f"BISAROH ({len(bisaroh_rows)} item)"
    else:
        bisaroh_label = ""

    if d_start == d_end:
        periode_label = d_start.strftime("%d/%m/%Y")
    else:
        periode_label = f"{d_start.strftime('%d/%m/%Y')} - {d_end.strftime('%d/%m/%Y')}"

    setting = db.query(Setting).filter(Setting.id == 1).first()
    return {
        "tgl_mulai": d_start.isoformat(),
        "tgl_selesai": d_end.isoformat(),
        "periode_label": periode_label,
        "generated_at": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "jumlah_iuran": jumlah_iuran,
        "total_transaksi": total_transaksi,
        "total_warga": total_warga,
        "jenis_pembayaran": jenis_pembayaran,
        "items": items,
        "kas_masuk_items": kas_masuk_items,
        "pengeluaran_items": pengeluaran_items,
        "total_bisaroh": total_bisaroh,
        "bisaroh_label": bisaroh_label,
        "bisaroh_items": bisaroh_items,
        "jumlah_setor": jumlah_iuran - total_bisaroh,
        "settings": _serialize_setting_info(setting),
    }


class RekapSetoranSavePayload(BaseModel):
    tgl_mulai: str
    tgl_selesai: str
    periode_label: str = ""
    generated_at: str = ""
    items: list[dict] = []
    pengeluaran_items: list[dict] = []
    nama_penyetor: str = ""
    paper_width: int = 58


def _serialize_rekap_history(row: RekapSetoranHistory) -> dict:
    try:
        items = json.loads(row.items_json or "[]")
    except Exception:
        items = []
    try:
        pengeluaran = json.loads(row.pengeluaran_json or "[]")
    except Exception:
        pengeluaran = []
    return {
        "id": row.id,
        "tgl_mulai": row.tgl_mulai,
        "tgl_selesai": row.tgl_selesai,
        "periode_label": row.periode_label,
        "generated_at": row.generated_at,
        "items": items,
        "pengeluaran_items": pengeluaran,
        "jumlah_iuran": int(row.jumlah_iuran or 0),
        "total_pengeluaran": int(row.total_pengeluaran or 0),
        "jumlah_setor": int(row.jumlah_setor or 0),
        "nama_penyetor": row.nama_penyetor or "",
        "paper_width": 80 if int(row.paper_width or 58) == 80 else 58,
        "created_by": row.created_by or "",
        "created_at": row.created_at.isoformat() if row.created_at else "",
    }


@router.get("/rekap-setoran")
def get_rekap_setoran(
    tgl_mulai: Optional[str] = Query(None),
    tgl_selesai: Optional[str] = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _build_rekap_setoran_data(db, tgl_mulai, tgl_selesai)


@router.get("/rekap-setoran/history")
def list_rekap_setoran_history(
    limit: int = Query(100, ge=1, le=300),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(RekapSetoranHistory)
        .order_by(RekapSetoranHistory.created_at.desc(), RekapSetoranHistory.id.desc())
        .limit(limit)
        .all()
    )
    return {"items": [_serialize_rekap_history(r) for r in rows]}


@router.post("/rekap-setoran/history")
def save_rekap_setoran_history(
    payload: RekapSetoranSavePayload,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    clean_items = []
    for it in payload.items or []:
        if isinstance(it, dict):
            lbl = str(it.get("jenis") or "").strip()
            nom = max(0, int(it.get("jumlah") or 0))
            if lbl or nom > 0:
                clean_items.append({"jenis": lbl or "RKM", "jumlah": nom})

    clean_pengeluaran = []
    for p in payload.pengeluaran_items or []:
        if isinstance(p, dict):
            lbl = str(p.get("label") or p.get("keterangan") or "").strip()
            nom = max(0, int(p.get("jumlah") or 0))
            if lbl or nom > 0:
                clean_pengeluaran.append({"label": lbl or "Pengeluaran", "jumlah": nom})

    jumlah_iuran = sum(it["jumlah"] for it in clean_items)
    total_pengeluaran = sum(p["jumlah"] for p in clean_pengeluaran)
    jumlah_setor = jumlah_iuran - total_pengeluaran
    width = 80 if int(payload.paper_width or 58) == 80 else 58
    generated_at = (payload.generated_at or "").strip() or datetime.now().strftime("%d/%m/%Y %H:%M")

    rec = RekapSetoranHistory(
        tgl_mulai=(payload.tgl_mulai or date.today().isoformat())[:20],
        tgl_selesai=(payload.tgl_selesai or date.today().isoformat())[:20],
        periode_label=(payload.periode_label or "")[:60],
        generated_at=generated_at[:40],
        items_json=json.dumps(clean_items, ensure_ascii=False),
        pengeluaran_json=json.dumps(clean_pengeluaran, ensure_ascii=False),
        jumlah_iuran=jumlah_iuran,
        total_pengeluaran=total_pengeluaran,
        jumlah_setor=jumlah_setor,
        nama_penyetor=(payload.nama_penyetor or "").strip()[:100],
        paper_width=width,
        created_by=(user.nama_lengkap or user.username or "")[:100],
        created_at=datetime.now(),
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    log_activity(
        db,
        user,
        "SIMPAN_REKAP_SETORAN",
        f"Rekap Setoran {rec.periode_label} ({rec.nama_penyetor or '-'}) Setor {_fmt_rp(rec.jumlah_setor)}",
    )
    return {"item": _serialize_rekap_history(rec)}


@router.delete("/rekap-setoran/history/{history_id}")
def delete_rekap_setoran_history(
    history_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rec = db.query(RekapSetoranHistory).filter(RekapSetoranHistory.id == history_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Riwayat rekap setoran tidak ditemukan.")
    db.delete(rec)
    db.commit()
    log_activity(
        db,
        user,
        "HAPUS_REKAP_SETORAN",
        f"Hapus riwayat Rekap Setoran #{history_id} ({rec.periode_label})",
    )
    return {"ok": True}


@router.get("/pdf/rekap-setoran")
def pdf_rekap_setoran(
    tgl_mulai: Optional[str] = Query(None),
    tgl_selesai: Optional[str] = Query(None),
    paper_width: int = Query(58),
    nama_penyetor: str = Query(""),
    jenis_pembayaran: Optional[str] = Query(None),
    items_json: Optional[str] = Query(None),
    pengeluaran_json: Optional[str] = Query(None),
    generated_at: Optional[str] = Query(None),
    periode_label: Optional[str] = Query(None),
    bisaroh_label: Optional[str] = Query(None),
    bisaroh_nominal: Optional[int] = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = _build_rekap_setoran_data(db, tgl_mulai, tgl_selesai)
    width = 80 if int(paper_width or 58) == 80 else 58

    if generated_at and generated_at.strip():
        data["generated_at"] = generated_at.strip()
    if periode_label is not None and periode_label.strip():
        data["periode_label"] = periode_label.strip()

    parsed_items = []
    if items_json:
        try:
            raw = json.loads(items_json)
            if isinstance(raw, list):
                for row in raw:
                    if isinstance(row, dict):
                        lbl = str(row.get("jenis") or "").strip()
                        nom = max(0, int(row.get("jumlah") or 0))
                        if lbl or nom > 0:
                            parsed_items.append({"jenis": lbl or "RKM", "jumlah": nom})
        except Exception:
            parsed_items = []

    if parsed_items:
        data["items"] = parsed_items
        data["jumlah_iuran"] = sum(it["jumlah"] for it in parsed_items)
    elif jenis_pembayaran is not None and jenis_pembayaran.strip():
        data["jenis_pembayaran"] = jenis_pembayaran.strip()
        if data.get("items"):
            data["items"][0]["jenis"] = jenis_pembayaran.strip()

    if pengeluaran_json is not None:
        parsed_peng = []
        try:
            raw_p = json.loads(pengeluaran_json)
            if isinstance(raw_p, list):
                for p in raw_p:
                    if isinstance(p, dict):
                        lbl = str(p.get("label") or p.get("keterangan") or "").strip()
                        nom = max(0, int(p.get("jumlah") or 0))
                        if lbl or nom > 0:
                            parsed_peng.append({"label": lbl or "Pengeluaran", "jumlah": nom})
        except Exception:
            parsed_peng = []
        data["pengeluaran_items"] = parsed_peng
        total_peng = sum(p["jumlah"] for p in parsed_peng)
    else:
        if bisaroh_label is not None:
            data["bisaroh_label"] = bisaroh_label.strip()
        if bisaroh_nominal is not None and bisaroh_nominal >= 0:
            data["bisaroh_nominal"] = int(bisaroh_nominal)
        else:
            data["bisaroh_nominal"] = int(data.get("total_bisaroh") or 0)
        b_lbl = (data.get("bisaroh_label") or "").strip()
        b_nom = int(data.get("bisaroh_nominal") or 0)
        data["pengeluaran_items"] = [{"label": b_lbl or "BISAROH", "jumlah": b_nom}] if (b_lbl or b_nom > 0) else []
        total_peng = b_nom

    data["jumlah_setor"] = int(data["jumlah_iuran"]) - int(total_peng)
    data["nama_penyetor"] = (nama_penyetor or "").strip()

    pdf_bytes = build_rekap_setoran_pdf(data, paper_width=width)
    fname = f"Rekap_Setoran_{data['tgl_mulai']}_{width}mm.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/pdf/mutasi-group")
def pdf_mutasi_group(
    tanggal: Optional[str] = Query(None, description="YYYY-MM-DD"),
    mode: str = Query("pembayaran", description="pembayaran | log"),
    tahun: Optional[int] = Query(None),
    bulan: Optional[int] = Query(None),
    search: str = Query(""),
    sumber: str = Query("all"),
    jenis: Optional[str] = Query(None, description="masuk | keluar (untuk kas_umum / kas_yasinan)"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    setting = db.query(Setting).filter(Setting.id == 1).first()
    s_info = _serialize_setting_info(setting)

    # Mode khusus Kas Umum / Kas Yasinan dikelompokkan berdasarkan Masuk / Keluar
    if mode == "log" and sumber in ("kas_umum", "kas_yasinan") and jenis in ("masuk", "keluar"):
        is_umum = sumber == "kas_umum"
        if is_umum:
            q_k = db.query(KasUmum).filter(KasUmum.jenis == jenis)
            if tahun:
                q_k = q_k.filter(
                    KasUmum.tgl_transaksi >= date(tahun, 1, 1),
                    KasUmum.tgl_transaksi <= date(tahun, 12, 31),
                )
            rows_kas = q_k.order_by(KasUmum.tgl_transaksi.desc(), KasUmum.id.desc()).limit(500).all()
        else:
            q_k = db.query(KasYasinan).filter(KasYasinan.jenis == jenis)
            if tahun:
                q_k = q_k.filter(
                    KasYasinan.tgl_transaksi >= date(tahun, 1, 1),
                    KasYasinan.tgl_transaksi <= date(tahun, 12, 31),
                )
            rows_kas = q_k.order_by(KasYasinan.tgl_transaksi.desc(), KasYasinan.id.desc()).limit(500).all()

        groups_list = []
        total_masuk = 0
        total_keluar = 0
        for row in rows_kas:
            nom = int(row.jumlah or 0)
            tgl_str = row.tgl_transaksi.strftime("%d/%m/%Y") if row.tgl_transaksi else "-"
            kat = (getattr(row, "kategori", None) or ("Kas Umum" if is_umum else "Kas Yasinan")).strip()
            ket = (row.keterangan or kat).strip()
            groups_list.append({
                "name": ket,
                "meta": f"{tgl_str} • {kat}",
                "jenis": jenis,
                "sub_total": nom,
                "items": [{"label": f"{tgl_str} — {kat}", "jumlah": nom}],
            })
            if jenis == "masuk":
                total_masuk += nom
            else:
                total_keluar += nom

        sumber_lbl = "KAS UMUM RT" if is_umum else "KAS YASINAN"
        jenis_lbl = "PEMASUKAN" if jenis == "masuk" else "PENGELUARAN"
        pdf_bytes = build_mutasi_group_pdf({
            "settings": s_info,
            "title": f"RINCIAN {jenis_lbl} {sumber_lbl}",
            "subtitle": f"Kategori: {jenis_lbl}" + (f" • Tahun {tahun}" if tahun else " • Semua Tahun") + f" • Total {len(groups_list)} Transaksi",
            "date_label": jenis_lbl,
            "groups": groups_list,
            "total_masuk": total_masuk,
            "total_keluar": total_keluar,
            "total_trx": len(groups_list),
        })
        fname = f"{sumber}_{jenis}_{tahun or 'all'}.pdf"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename={fname}"},
        )

    tgl_clean = (tanggal or "").strip()[:10]
    try:
        d_target = date.fromisoformat(tgl_clean)
        date_label = d_target.strftime("%d/%m/%Y")
    except Exception:
        raise HTTPException(status_code=400, detail="Format tanggal tidak valid (YYYY-MM-DD).")

    groups_list = []
    total_masuk = 0
    total_keluar = 0
    total_trx = 0

    if mode == "log":
        warga_map = {w.id: w.nama for w in db.query(Warga.id, Warga.nama).all()}
        raw_items = []
        if sumber in ("all", "iuran"):
            for p in (
                db.query(PembayaranIuran)
                .filter(func.date(PembayaranIuran.tgl_bayar) == d_target.isoformat())
                .order_by(PembayaranIuran.tahun.asc(), PembayaranIuran.bulan.asc())
                .all()
            ):
                raw_items.append({
                    "sumber": "Iuran Warga",
                    "jenis": "masuk",
                    "judul": f"Iuran {warga_map.get(p.id_warga, f'Warga #{p.id_warga}')}",
                    "label": f"{BULAN_NAMES[p.bulan]} {p.tahun}",
                    "jumlah": int(p.jumlah or 0),
                })
        if sumber in ("all", "kas_umum"):
            for k in (
                db.query(KasUmum)
                .filter(KasUmum.tgl_transaksi == d_target)
                .order_by(KasUmum.id.asc())
                .all()
            ):
                raw_items.append({
                    "sumber": "Kas Umum",
                    "jenis": k.jenis,
                    "judul": (k.keterangan or k.kategori or "Kas Umum").strip(),
                    "label": (k.kategori or k.jenis or "Kas Umum").strip(),
                    "jumlah": int(k.jumlah or 0),
                })
        if sumber in ("all", "kas_yasinan"):
            for y in (
                db.query(KasYasinan)
                .filter(KasYasinan.tgl_transaksi == d_target)
                .order_by(KasYasinan.id.asc())
                .all()
            ):
                raw_items.append({
                    "sumber": "Kas Yasinan",
                    "jenis": y.jenis,
                    "judul": (y.keterangan or "Kas Yasinan").strip(),
                    "label": "Kas Yasinan",
                    "jumlah": int(y.jumlah or 0),
                })

        gmap: dict[str, dict] = {}
        for it in raw_items:
            key = f"{it['sumber']}::{it['jenis']}::{it['judul']}"
            if key not in gmap:
                gmap[key] = {
                    "name": it["judul"],
                    "meta": it["sumber"],
                    "jenis": it["jenis"],
                    "sub_total": 0,
                    "items": [],
                }
            gmap[key]["sub_total"] += it["jumlah"]
            gmap[key]["items"].append({"label": it["label"], "jumlah": it["jumlah"]})
            if it["jenis"] == "masuk":
                total_masuk += it["jumlah"]
            else:
                total_keluar += it["jumlah"]
            total_trx += 1

        groups_list = sorted(gmap.values(), key=lambda x: x["name"].lower())
        title_map = {
            "all": "RINCIAN MUTASI KAS PER TANGGAL",
            "iuran": "RINCIAN MUTASI IURAN WARGA PER TANGGAL",
            "kas_umum": "RINCIAN MUTASI KAS UMUM PER TANGGAL",
            "kas_yasinan": "RINCIAN MUTASI KAS YASINAN PER TANGGAL",
        }
        title = title_map.get(sumber, "RINCIAN MUTASI KAS PER TANGGAL")
        subtitle = f"Tanggal: {date_label}"
        fname = f"Mutasi_{tgl_clean}_{sumber}.pdf"
    else:
        q = (
            db.query(PembayaranIuran, Warga.nama, User.username)
            .outerjoin(Warga, PembayaranIuran.id_warga == Warga.id)
            .outerjoin(User, PembayaranIuran.id_admin == User.id)
            .filter(func.date(PembayaranIuran.tgl_bayar) == d_target.isoformat())
        )
        if tahun:
            q = q.filter(PembayaranIuran.tahun == tahun)
        if bulan:
            q = q.filter(PembayaranIuran.bulan == bulan)
        if search.strip():
            q = q.filter(Warga.nama.ilike(f"%{search.strip()}%"))

        rows = q.order_by(Warga.nama.asc(), PembayaranIuran.tahun.asc(), PembayaranIuran.bulan.asc()).all()
        gmap = {}
        for p, nama_warga, petugas in rows:
            key = str(p.id_warga)
            if key not in gmap:
                gmap[key] = {
                    "name": nama_warga or f"Warga #{p.id_warga}",
                    "meta": "",
                    "petugas_set": set(),
                    "jenis": "masuk",
                    "sub_total": 0,
                    "items": [],
                }
            nom = int(p.jumlah or 0)
            gmap[key]["sub_total"] += nom
            if petugas:
                gmap[key]["petugas_set"].add(petugas)
            gmap[key]["items"].append({
                "label": f"{BULAN_NAMES[p.bulan]} {p.tahun}",
                "jumlah": nom,
            })
            total_masuk += nom
            total_trx += 1

        for g in gmap.values():
            ptg = ", ".join(sorted(g.pop("petugas_set")))
            g["meta"] = f"{len(g['items'])} bulan" + (f" • Petugas: {ptg}" if ptg else "")
            groups_list.append(g)
        groups_list.sort(key=lambda x: x["name"].lower())
        title = "DAFTAR PEMBAYARAN IURAN PER TANGGAL"
        subtitle = f"Tanggal Bayar: {date_label}" + (f" • Tahun {tahun}" if tahun else "")
        fname = f"Daftar_Pembayaran_{tgl_clean}.pdf"

    pdf_bytes = build_mutasi_group_pdf({
        "settings": s_info,
        "title": title,
        "subtitle": subtitle,
        "date_label": date_label,
        "groups": groups_list,
        "total_masuk": total_masuk,
        "total_keluar": total_keluar,
        "total_trx": total_trx,
    })
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )
