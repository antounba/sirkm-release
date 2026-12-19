from datetime import date, datetime
import calendar
from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User, Warga, PembayaranIuran, KasUmum, KasYasinan, Setting
from ..auth import get_current_user

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])

BULAN_SHORT = ["", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]


def _add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + delta
    return total // 12, (total % 12) + 1


@router.get("")
def get_dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    today = date.today()
    today_start = datetime(today.year, today.month, today.day, 0, 0, 0)
    today_end = datetime(today.year, today.month, today.day, 23, 59, 59)

    # 1. Saldo Kas RT (Iuran + Kas Umum)
    total_iuran = float(db.query(func.coalesce(func.sum(PembayaranIuran.jumlah), 0)).scalar() or 0)
    total_kas_masuk = float(
        db.query(func.coalesce(func.sum(KasUmum.jumlah), 0))
        .filter(KasUmum.jenis == "masuk")
        .scalar() or 0
    )
    total_kas_keluar = float(
        db.query(func.coalesce(func.sum(KasUmum.jumlah), 0))
        .filter(KasUmum.jenis == "keluar")
        .scalar() or 0
    )
    saldo_rt = (total_iuran + total_kas_masuk) - total_kas_keluar

    iuran_today = float(
        db.query(func.coalesce(func.sum(PembayaranIuran.jumlah), 0))
        .filter(PembayaranIuran.tgl_bayar >= today_start, PembayaranIuran.tgl_bayar <= today_end)
        .scalar() or 0
    )
    kas_masuk_today = float(
        db.query(func.coalesce(func.sum(KasUmum.jumlah), 0))
        .filter(KasUmum.jenis == "masuk", KasUmum.tgl_transaksi == today)
        .scalar() or 0
    )
    kas_keluar_today = float(
        db.query(func.coalesce(func.sum(KasUmum.jumlah), 0))
        .filter(KasUmum.jenis == "keluar", KasUmum.tgl_transaksi == today)
        .scalar() or 0
    )

    # 2. Saldo Kas Yasinan
    yasin_masuk = float(
        db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0))
        .filter(KasYasinan.jenis == "masuk")
        .scalar() or 0
    )
    yasin_keluar = float(
        db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0))
        .filter(KasYasinan.jenis == "keluar")
        .scalar() or 0
    )
    saldo_yasinan = yasin_masuk - yasin_keluar

    yasin_masuk_today = float(
        db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0))
        .filter(KasYasinan.jenis == "masuk", KasYasinan.tgl_transaksi == today)
        .scalar() or 0
    )
    yasin_keluar_today = float(
        db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0))
        .filter(KasYasinan.jenis == "keluar", KasYasinan.tgl_transaksi == today)
        .scalar() or 0
    )

    # 3. Statistik Warga
    total_warga = db.query(func.count(Warga.id)).scalar() or 0
    total_warga_aktif = db.query(func.count(Warga.id)).filter(Warga.status == "aktif").scalar() or 0

    # Warga aktif yang sudah bayar bulan berjalan
    warga_lunas_bulan_ini = (
        db.query(func.count(func.distinct(PembayaranIuran.id_warga)))
        .join(Warga, PembayaranIuran.id_warga == Warga.id)
        .filter(
            Warga.status == "aktif",
            PembayaranIuran.tahun == today.year,
            PembayaranIuran.bulan == today.month,
        )
        .scalar() or 0
    )

    # 4. Grafik 6 bulan terakhir (efisien)
    labels = []
    saldo_umum_series = []
    saldo_yasinan_series = []

    for offset in range(-5, 1):
        y, m = _add_months(today.year, today.month, offset)
        last_day = calendar.monthrange(y, m)[1]
        cutoff_date = date(y, m, last_day)
        cutoff_dt = datetime(y, m, last_day, 23, 59, 59)

        labels.append(f"{BULAN_SHORT[m]} {y}")

        i_tot = float(
            db.query(func.coalesce(func.sum(PembayaranIuran.jumlah), 0))
            .filter(PembayaranIuran.tgl_bayar <= cutoff_dt)
            .scalar() or 0
        )
        km_tot = float(
            db.query(func.coalesce(func.sum(KasUmum.jumlah), 0))
            .filter(KasUmum.jenis == "masuk", KasUmum.tgl_transaksi <= cutoff_date)
            .scalar() or 0
        )
        kk_tot = float(
            db.query(func.coalesce(func.sum(KasUmum.jumlah), 0))
            .filter(KasUmum.jenis == "keluar", KasUmum.tgl_transaksi <= cutoff_date)
            .scalar() or 0
        )
        saldo_umum_series.append(int((i_tot + km_tot) - kk_tot))

        ym_tot = float(
            db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0))
            .filter(KasYasinan.jenis == "masuk", KasYasinan.tgl_transaksi <= cutoff_date)
            .scalar() or 0
        )
        yk_tot = float(
            db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0))
            .filter(KasYasinan.jenis == "keluar", KasYasinan.tgl_transaksi <= cutoff_date)
            .scalar() or 0
        )
        saldo_yasinan_series.append(int(ym_tot - yk_tot))

    # 5. Mutasi / Aktivitas Terakhir (BRImo-style feed)
    warga_map = {w.id: w.nama for w in db.query(Warga.id, Warga.nama).all()}
    mutations = []

    recent_iuran = (
        db.query(PembayaranIuran)
        .order_by(PembayaranIuran.tgl_bayar.desc(), PembayaranIuran.id.desc())
        .limit(8)
        .all()
    )
    for p in recent_iuran:
        nama = warga_map.get(p.id_warga, f"Warga #{p.id_warga}")
        mutations.append({
            "id": f"iuran-{p.id}",
            "sumber": "Iuran Warga",
            "judul": f"Iuran {nama}",
            "subjudul": f"{BULAN_SHORT[p.bulan]} {p.tahun}",
            "jenis": "masuk",
            "jumlah": int(p.jumlah),
            "tanggal": p.tgl_bayar.isoformat() if p.tgl_bayar else "",
        })

    recent_kas = (
        db.query(KasUmum)
        .order_by(KasUmum.tgl_transaksi.desc(), KasUmum.id.desc())
        .limit(6)
        .all()
    )
    for k in recent_kas:
        mutations.append({
            "id": f"kas-{k.id}",
            "sumber": "Kas Umum",
            "judul": k.keterangan or k.kategori or "Kas Umum",
            "subjudul": k.kategori or ("Pemasukan" if k.jenis == "masuk" else "Pengeluaran"),
            "jenis": k.jenis,
            "jumlah": int(k.jumlah),
            "tanggal": f"{k.tgl_transaksi.isoformat()}T00:00:00" if k.tgl_transaksi else "",
        })

    recent_yasin = (
        db.query(KasYasinan)
        .order_by(KasYasinan.tgl_transaksi.desc(), KasYasinan.id.desc())
        .limit(6)
        .all()
    )
    for y_row in recent_yasin:
        mutations.append({
            "id": f"yasin-{y_row.id}",
            "sumber": "Kas Yasinan",
            "judul": y_row.keterangan or "Kas Yasinan",
            "subjudul": "Kas Yasinan",
            "jenis": y_row.jenis,
            "jumlah": int(y_row.jumlah),
            "tanggal": f"{y_row.tgl_transaksi.isoformat()}T00:00:00" if y_row.tgl_transaksi else "",
        })

    mutations.sort(key=lambda x: x["tanggal"], reverse=True)

    setting = db.query(Setting).filter(Setting.id == 1).first()

    return {
        "tanggal": today.isoformat(),
        "nama_organisasi": setting.nama_organisasi if setting else "RKM & IURAN RT.06",
        "kas_rt": {
            "saldo": int(saldo_rt),
            "total_iuran": int(total_iuran),
            "total_kas_masuk": int(total_kas_masuk),
            "total_kas_keluar": int(total_kas_keluar),
            "pemasukan_hari_ini": int(iuran_today + kas_masuk_today),
            "iuran_hari_ini": int(iuran_today),
            "kas_masuk_hari_ini": int(kas_masuk_today),
            "kas_keluar_hari_ini": int(kas_keluar_today),
        },
        "kas_yasinan": {
            "saldo": int(saldo_yasinan),
            "total_masuk": int(yasin_masuk),
            "total_keluar": int(yasin_keluar),
            "masuk_hari_ini": int(yasin_masuk_today),
            "keluar_hari_ini": int(yasin_keluar_today),
        },
        "warga": {
            "total": total_warga,
            "aktif": total_warga_aktif,
            "lunas_bulan_ini": warga_lunas_bulan_ini,
            "bulan_ini": f"{BULAN_SHORT[today.month]} {today.year}",
        },
        "chart": {
            "labels": labels,
            "saldo_umum": saldo_umum_series,
            "saldo_yasinan": saldo_yasinan_series,
        },
        "recent_mutations": mutations[:12],
    }
