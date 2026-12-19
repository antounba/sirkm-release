import io
import re
from datetime import date, datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse, Response
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
import openpyxl

from ..database import get_db
from ..models import User, Warga, PembayaranIuran, KasUmum, KasYasinan, Setting
from ..auth import get_current_user
from ..pdf_service import (
    build_daftar_pembayaran_pdf,
    build_realisasi_pdf,
    build_detail_pdf,
    build_yasinan_pdf,
    build_kas_umum_pdf,
    build_tunggakan_pdf,
    build_warga_pdf,
    build_kartu_warga_pdf,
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
def pdf_realisasi_kas(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ringkasan = laporan_ringkasan(user=user, db=db)
    pdf_bytes = build_realisasi_pdf(ringkasan)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=Laporan_Realisasi_Kas.pdf"},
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
def pdf_realisasi_kas(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ringkasan = laporan_ringkasan(user=user, db=db)
    pdf_bytes = build_realisasi_pdf(ringkasan)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=Laporan_Realisasi_Kas.pdf"},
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
