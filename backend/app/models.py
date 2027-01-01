from datetime import datetime, date
from sqlalchemy import Column, Integer, String, Text, Numeric, Date, DateTime, Boolean, Index
from .database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(120), unique=True, nullable=False, index=True)
    nama_lengkap = Column(String(120), nullable=True, default="")
    email = Column(String(120), nullable=True, default="", index=True)
    password = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False, default="kolektor")  # admin, bendahara, ketua, kolektor
    no_hp = Column(String(25), nullable=True, default="", index=True)


class Warga(Base):
    __tablename__ = "warga"

    id = Column(Integer, primary_key=True, autoincrement=True)
    nik = Column(String(20), unique=True, nullable=True, index=True)
    nama = Column(String(100), nullable=False, index=True)
    no_hp = Column(String(20), nullable=True, index=True)
    password = Column(String(255), nullable=True)
    alamat = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default="aktif")  # aktif, tidak aktif


class PembayaranIuran(Base):
    __tablename__ = "pembayaran_iuran"

    id = Column(Integer, primary_key=True, autoincrement=True)
    id_warga = Column(Integer, nullable=False, index=True)
    bulan = Column(Integer, nullable=False)
    tahun = Column(Integer, nullable=False, index=True)
    jumlah = Column(Numeric(12, 0), nullable=False, default=10000)
    tgl_bayar = Column(DateTime, nullable=False, default=datetime.now, index=True)
    id_admin = Column(Integer, nullable=True)

    __table_args__ = (
        Index("ix_pembayaran_warga_tahun_bulan", "id_warga", "tahun", "bulan"),
    )


class KasUmum(Base):
    __tablename__ = "kas_umum"

    id = Column(Integer, primary_key=True, autoincrement=True)
    jenis = Column(String(10), nullable=False, index=True)  # masuk, keluar
    kategori = Column(String(50), nullable=True)
    jumlah = Column(Numeric(12, 0), nullable=False, default=0)
    keterangan = Column(Text, nullable=True)
    tgl_transaksi = Column(Date, nullable=False, default=date.today, index=True)
    bukti = Column(String(255), nullable=True, default="")
    id_admin = Column(Integer, nullable=True)


class KasYasinan(Base):
    __tablename__ = "kas_yasinan"

    id = Column(Integer, primary_key=True, autoincrement=True)
    tgl_transaksi = Column(Date, nullable=False, default=date.today, index=True)
    keterangan = Column(String(255), nullable=False)
    jenis = Column(String(10), nullable=False, index=True)  # masuk, keluar
    jumlah = Column(Numeric(15, 2), nullable=False, default=0)
    bukti = Column(String(255), nullable=True, default="")
    created_at = Column(DateTime, nullable=True, default=datetime.now)


class MenuAccess(Base):
    __tablename__ = "menu_access"

    id = Column(Integer, primary_key=True, autoincrement=True)
    menu_name = Column(String(50), nullable=False, index=True)
    menu_label = Column(String(100), nullable=False)
    role_name = Column(String(20), nullable=False, index=True)
    is_visible = Column(Boolean, nullable=False, default=False)


class Setting(Base):
    __tablename__ = "settings"

    id = Column(Integer, primary_key=True, default=1)
    nama_organisasi = Column(String(100), nullable=True, default="RKM & IURAN RT.06")
    alamat = Column(Text, nullable=True)
    website = Column(String(255), nullable=True, default="https://sirkm.arscomcopy.com")
    link_cek = Column(String(255), nullable=True, default="https://sirkm.arscomcopy.com/cek")
    ketua = Column(String(100), nullable=True)
    bendahara = Column(String(100), nullable=True)
    api_fonnte = Column(String(100), nullable=True)
    api_url = Column(String(255), nullable=True, default="https://api.fonnte.com/send")
    wa_status = Column(String(10), nullable=False, default="off")  # on, off
    wa_gateway_mode = Column(String(20), nullable=False, default="fonnte")  # fonnte, custom
    wa_custom_url = Column(String(255), nullable=True, default="")
    wa_custom_send_path = Column(String(120), nullable=True, default="/send")
    wa_custom_qr_path = Column(String(120), nullable=True, default="/status")
    wa_custom_token = Column(String(150), nullable=True, default="")
    wa_custom_session = Column(String(80), nullable=True, default="")
    wa_custom_presets = Column(Text, nullable=True, default="")
    wa_notif_login = Column(Boolean, nullable=False, default=False)
    wa_notif_logout = Column(Boolean, nullable=False, default=False)
    wa_notif_roles = Column(String(100), nullable=True, default="admin,bendahara,ketua,kolektor")
    wa_notif_autobackup = Column(Boolean, nullable=False, default=False)
    wa_notif_backup = Column(Boolean, nullable=False, default=False)
    wa_notif_restore = Column(Boolean, nullable=False, default=False)
    wa_notif_bayar = Column(Boolean, nullable=False, default=False)
    biaya_iuran_bulanan = Column(Numeric(12, 0), nullable=False, default=10000)
    logo = Column(String(255), nullable=True, default="logo.png")
    struk_tampil_logo = Column(Boolean, nullable=False, default=True)
    auto_backup = Column(Boolean, nullable=False, default=True)
    auto_logout_minutes = Column(Integer, nullable=False, default=10)
    no_hp_admin = Column(String(20), nullable=True, default="")
    terakhir_backup = Column(Date, nullable=True)
    telegram_bot_enabled = Column(Boolean, nullable=False, default=False)
    telegram_bot_token = Column(String(150), nullable=True, default="")
    wa_bot_enabled = Column(Boolean, nullable=False, default=False)
    wa_bot_secret = Column(String(100), nullable=True, default="")
    wa_bot_allow_group = Column(Boolean, nullable=False, default=False)


class ActivityLog(Base):
    __tablename__ = "activity_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=True, index=True)
    username = Column(String(50), nullable=False, index=True)
    role = Column(String(20), nullable=False, default="")
    module = Column(String(40), nullable=False, index=True)
    action = Column(String(50), nullable=False)
    detail = Column(Text, nullable=True, default="")
    created_at = Column(DateTime, nullable=False, default=datetime.now, index=True)


class UserResetToken(Base):
    __tablename__ = "user_reset_tokens"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=False, index=True)
    token = Column(String(64), unique=True, nullable=False, index=True)
    otp_code = Column(String(10), nullable=False)
    purpose = Column(String(30), nullable=False, default="reset")
    expires_at = Column(DateTime, nullable=False)
    used = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=datetime.now)


class UserSession(Base):
    __tablename__ = "user_sessions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=False, index=True)
    jti = Column(String(64), unique=True, nullable=False, index=True)
    is_active = Column(Boolean, nullable=False, default=True, index=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)
    last_seen_at = Column(DateTime, nullable=False, default=datetime.now, index=True)
    logged_out_at = Column(DateTime, nullable=True)
    logout_reason = Column(String(120), nullable=True, default="")


class RekapSetoranHistory(Base):
    __tablename__ = "rekap_setoran_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    tgl_mulai = Column(String(20), nullable=False)
    tgl_selesai = Column(String(20), nullable=False)
    periode_label = Column(String(60), nullable=False, default="")
    generated_at = Column(String(40), nullable=False, default="")
    items_json = Column(Text, nullable=False, default="[]")
    pengeluaran_json = Column(Text, nullable=False, default="[]")
    jumlah_iuran = Column(Integer, nullable=False, default=0)
    total_pengeluaran = Column(Integer, nullable=False, default=0)
    jumlah_setor = Column(Integer, nullable=False, default=0)
    nama_penyetor = Column(String(100), nullable=False, default="")
    paper_width = Column(Integer, nullable=False, default=58)
    created_by = Column(String(100), nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=datetime.now, index=True)
