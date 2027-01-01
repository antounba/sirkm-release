import asyncio
import html
import re
import time
from datetime import date, datetime
from typing import Optional
import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from .database import SessionLocal
from .models import Setting, Warga, PembayaranIuran, KasUmum, KasYasinan

BULAN_NAMES = [
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]
BULAN_SHORT = ["", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Ags", "Sep", "Okt", "Nov", "Des"]

# State percakapan ringan (misal sedang menunggu input Nama/ID untuk cek warga) -> {key: expire_ts}
_WAITING_CEK: dict[str, float] = {}

# Status runtime Telegram Bot poller (untuk dipantau di halaman Pengaturan)
TELEGRAM_BOT_STATE = {
    "running": False,
    "connected": False,
    "username": "",
    "first_name": "",
    "last_error": "",
    "last_poll_at": "",
    "registered_token": "",
}

TELEGRAM_COMMANDS = [
    {"command": "menu", "description": "Tampilkan Menu Utama Bot SIRKM"},
    {"command": "saldo", "description": "Lihat Saldo Akhir Kas RKM"},
    {"command": "yasinan", "description": "Lihat Saldo Kas Yasinan"},
    {"command": "cek", "description": "Cari Nama / ID Warga (Tunggakan & Status Tahun Ini)"},
    {"command": "warga_aktif", "description": "Daftar Warga Aktif"},
    {"command": "warga_nonaktif", "description": "Daftar Warga Tidak Aktif"},
    {"command": "link", "description": "Link Alamat Situs Aplikasi & APK"},
]


def _fmt_rp(n: int | float) -> str:
    return f"Rp {int(n or 0):,}".replace(",", ".")


def _escape(text: str, is_tg: bool) -> str:
    return html.escape(str(text or "")) if is_tg else str(text or "")


def _bold(text: str, is_tg: bool) -> str:
    t = _escape(text, is_tg)
    return f"<b>{t}</b>" if is_tg else f"*{t}*"


def _code(text: str, is_tg: bool) -> str:
    t = _escape(text, is_tg)
    return f"<code>{t}</code>" if is_tg else f"`{t}`"


def _main_inline_keyboard() -> list[list[dict]]:
    return [
        [
            {"text": "💰 Saldo Akhir RKM", "callback_data": "cmd:saldo_rkm"},
            {"text": "🕌 Saldo Yasinan", "callback_data": "cmd:saldo_yasin"},
        ],
        [
            {"text": "🔍 Cek Warga / Tunggakan", "callback_data": "cmd:cek_prompt"},
        ],
        [
            {"text": "👥 Warga Aktif", "callback_data": "cmd:warga_aktif"},
            {"text": "🚫 Warga Tidak Aktif", "callback_data": "cmd:warga_nonaktif"},
        ],
        [
            {"text": "🌐 Link Situs Aplikasi", "callback_data": "cmd:link"},
        ],
    ]


def _back_menu_keyboard() -> list[list[dict]]:
    return [
        [
            {"text": "📋 Menu Utama", "callback_data": "cmd:menu"},
            {"text": "🔍 Cek Warga Lain", "callback_data": "cmd:cek_prompt"},
        ]
    ]


def _persistent_reply_keyboard() -> dict:
    return {
        "keyboard": [
            [{"text": "💰 Saldo RKM"}, {"text": "🕌 Saldo Yasinan"}],
            [{"text": "🔍 Cek Warga / Tunggakan"}],
            [{"text": "👥 Warga Aktif"}, {"text": "🚫 Warga Tidak Aktif"}],
            [{"text": "🌐 Link Aplikasi"}, {"text": "📋 Menu"}],
        ],
        "resize_keyboard": True,
        "is_persistent": True,
    }


def _get_setting(db: Session) -> Setting:
    s = db.query(Setting).filter(Setting.id == 1).first()
    if not s:
        s = Setting(id=1, nama_organisasi="RKM & IURAN RT.06")
    return s


def _build_menu_reply(db: Session, is_tg: bool) -> dict:
    s = _get_setting(db)
    org = (s.nama_organisasi or "RKM & IURAN RT.06").upper()
    if is_tg:
        text = (
            f"🤖 {_bold(f'BOT INFORMASI {org}', True)}\n"
            f"Silakan pilih menu perintah di bawah ini:\n\n"
            f"• /saldo — Saldo Akhir Kas RKM\n"
            f"• /yasinan — Saldo Akhir Kas Yasinan\n"
            f"• /cek <code>nama/id</code> — Cari Warga (Tunggakan &amp; Status Tahun Ini)\n"
            f"• /warga_aktif — Daftar Warga Aktif\n"
            f"• /warga_nonaktif — Daftar Warga Tidak Aktif\n"
            f"• /link — Link Situs Aplikasi &amp; Cek Iuran"
        )
        return {
            "text": text,
            "inline_keyboard": _main_inline_keyboard(),
            "show_reply_keyboard": True,
            "parse_mode": "HTML",
        }

    text = (
        f"🤖 *BOT INFORMASI {org}*\n"
        f"Ketik *angka* atau *kata kunci* perintah:\n"
        f"--------------------------------\n"
        f"*1.* 💰 Saldo Akhir RKM  _(ketik: `1` atau `saldo`)_\n"
        f"*2.* 🕌 Saldo Kas Yasinan  _(ketik: `2` atau `yasinan`)_\n"
        f"*3.* 🔍 Cek Warga / Tunggakan  _(ketik: `3` atau `cek nama/id`)_\n"
        f"*4.* 👥 Daftar Warga Aktif  _(ketik: `4` atau `warga aktif`)_\n"
        f"*5.* 🚫 Daftar Warga Tidak Aktif  _(ketik: `5` atau `warga nonaktif`)_\n"
        f"*6.* 🌐 Link Situs Aplikasi  _(ketik: `6` atau `link`)_\n"
        f"--------------------------------\n"
        f"_Contoh cepat:_ ketik *cek agus* atau *cek 12*"
    )
    return {"text": text, "inline_keyboard": None, "parse_mode": None}


def _build_saldo_rkm_reply(db: Session, is_tg: bool) -> dict:
    s = _get_setting(db)
    org = (s.nama_organisasi or "RKM & IURAN RT.06").upper()
    today = date.today()
    tgl_str = today.strftime("%d/%m/%Y")

    total_iuran = int(db.query(func.coalesce(func.sum(PembayaranIuran.jumlah), 0)).scalar() or 0)
    kas_masuk = int(db.query(func.coalesce(func.sum(KasUmum.jumlah), 0)).filter(KasUmum.jenis == "masuk").scalar() or 0)
    kas_keluar = int(db.query(func.coalesce(func.sum(KasUmum.jumlah), 0)).filter(KasUmum.jenis == "keluar").scalar() or 0)
    saldo_rkm = (total_iuran + kas_masuk) - kas_keluar

    warga_aktif = int(db.query(func.count(Warga.id)).filter(Warga.status == "aktif").scalar() or 0)
    lunas_bln_ini = int(
        db.query(func.count(func.distinct(PembayaranIuran.id_warga)))
        .filter(PembayaranIuran.tahun == today.year, PembayaranIuran.bulan == today.month)
        .scalar() or 0
    )

    lines = [
        f"💰 {_bold(f'SALDO AKHIR KAS RKM — {org}', is_tg)}",
        f"📅 Per Tanggal: {tgl_str}",
        "--------------------------------",
        f"📥 Total Iuran Warga : {_bold(_fmt_rp(total_iuran), is_tg)}",
        f"📥 Pemasukan Lainnya : {_bold(_fmt_rp(kas_masuk), is_tg)}",
        f"📤 Total Pengeluaran : {_bold(_fmt_rp(kas_keluar), is_tg)}",
        "--------------------------------",
        f"🏦 {_bold(f'SALDO AKHIR RKM: {_fmt_rp(saldo_rkm)}', is_tg)}",
        f"✅ Lunas {BULAN_SHORT[today.month]} {today.year}: {_bold(f'{lunas_bln_ini}/{warga_aktif} warga', is_tg)}",
    ]
    if not is_tg:
        lines.append("\n_Ketik *menu* untuk kembali ke menu utama._")
    return {
        "text": "\n".join(lines),
        "inline_keyboard": _back_menu_keyboard() if is_tg else None,
        "parse_mode": "HTML" if is_tg else None,
    }


def _build_saldo_yasin_reply(db: Session, is_tg: bool) -> dict:
    s = _get_setting(db)
    org = (s.nama_organisasi or "RKM & IURAN RT.06").upper()
    wilayah = re.sub(r"^\s*RKM\s*&?\s*IURAN\s*", "", org, flags=re.IGNORECASE).strip() or "RT.06"
    tgl_str = date.today().strftime("%d/%m/%Y")

    y_in = int(db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0)).filter(KasYasinan.jenis == "masuk").scalar() or 0)
    y_out = int(db.query(func.coalesce(func.sum(KasYasinan.jumlah), 0)).filter(KasYasinan.jenis == "keluar").scalar() or 0)
    saldo_y = y_in - y_out

    lines = [
        f"🕌 {_bold(f'SALDO KAS YASINAN {wilayah}', is_tg)}",
        f"📅 Per Tanggal: {tgl_str}",
        "--------------------------------",
        f"📥 Total Masuk  : {_bold(_fmt_rp(y_in), is_tg)}",
        f"📤 Total Keluar : {_bold(_fmt_rp(y_out), is_tg)}",
        "--------------------------------",
        f"🏦 {_bold(f'SALDO YASINAN: {_fmt_rp(saldo_y)}', is_tg)}",
    ]
    if not is_tg:
        lines.append("\n_Ketik *menu* untuk kembali ke menu utama._")
    return {
        "text": "\n".join(lines),
        "inline_keyboard": _back_menu_keyboard() if is_tg else None,
        "parse_mode": "HTML" if is_tg else None,
    }


def _format_single_warga_status(w: Warga, db: Session, is_tg: bool) -> dict:
    s = _get_setting(db)
    today = date.today()
    tahun = today.year
    tarif = int(s.biaya_iuran_bulanan or 10000)

    paid_rows = (
        db.query(PembayaranIuran)
        .filter(PembayaranIuran.id_warga == w.id, PembayaranIuran.tahun == tahun)
        .order_by(PembayaranIuran.bulan.asc())
        .all()
    )
    paid_months = {int(r.bulan) for r in paid_rows if r.bulan}
    total_terbayar = sum(int(r.jumlah or 0) for r in paid_rows)

    batas_bulan = today.month
    bulan_tunggak = [m for m in range(1, batas_bulan + 1) if m not in paid_months]
    nominal_tunggak = len(bulan_tunggak) * tarif

    # Grid 12 bulan (3 baris x 4 bulan)
    grid_rows = []
    for row_start in (1, 5, 9):
        cells = []
        for m in range(row_start, row_start + 4):
            mark = "✅" if m in paid_months else ("❌" if m <= batas_bulan else "⬜")
            cells.append(f"{mark}{BULAN_SHORT[m]}")
        grid_rows.append("  ".join(cells))

    is_aktif = (w.status or "aktif").strip().lower() == "aktif"
    status_badge = "🟢 AKTIF" if is_aktif else "🔴 TIDAK AKTIF"
    link_cek = (s.link_cek or "").strip() or "https://sirkm.arscomcopy.com/cek"

    lines = [
        f"🔍 {_bold('STATUS IURAN & TUNGGAKAN WARGA', is_tg)}",
        "--------------------------------",
        f"🆔 No. ID : {_bold(str(w.id), is_tg)}",
        f"👤 Nama   : {_bold(w.nama or '-', is_tg)}",
        f"🏠 Alamat : {_escape(w.alamat or '-', is_tg)}",
        f"📌 Status : {status_badge}",
        "--------------------------------",
        f"📅 {_bold(f'Status Pembayaran Tahun {tahun}:', is_tg)}",
        *grid_rows,
        f"💵 Terbayar {tahun}: {_bold(f'{len(paid_months)}/12 bln ({_fmt_rp(total_terbayar)})', is_tg)}",
        "--------------------------------",
    ]
    if not is_aktif:
        lines.append("ℹ️ Status warga saat ini *TIDAK AKTIF*." if not is_tg else "ℹ️ Status warga saat ini <b>TIDAK AKTIF</b>.")
    elif bulan_tunggak:
        bln_list = ", ".join(BULAN_SHORT[m] for m in bulan_tunggak)
        lines.append(f"⚠️ {_bold(f'Tunggakan s.d. {BULAN_SHORT[batas_bulan]} {tahun}:', is_tg)}")
        lines.append(f"• Bulan : {_escape(bln_list, is_tg)} ({len(bulan_tunggak)} bln)")
        lines.append(f"• Total : {_bold(_fmt_rp(nominal_tunggak), is_tg)}")
    else:
        lines.append(f"🎉 {_bold(f'LUNAS s.d. {BULAN_NAMES[batas_bulan]} {tahun}!', is_tg)}")

    lines.append(f"\n🔗 Cek lengkap: {_escape(link_cek, is_tg)}")
    if not is_tg:
        lines.append("_Ketik *cek nama/id* untuk cari warga lain atau *menu*._")

    return {
        "text": "\n".join(lines),
        "inline_keyboard": _back_menu_keyboard() if is_tg else None,
        "parse_mode": "HTML" if is_tg else None,
    }


def _build_cek_warga_reply(query: str, db: Session, is_tg: bool) -> dict:
    q = (query or "").strip()
    if not q:
        return {
            "text": (
                f"🔍 {_bold('CARI WARGA (TUNGGAKAN & STATUS TAHUN INI)', is_tg)}\n"
                f"Silakan ketik {_bold('Nama', is_tg)} atau {_bold('No. ID Warga', is_tg)} sekarang.\n"
                f"Contoh: {_code('Agus', is_tg)} atau {_code('12', is_tg)}"
            ),
            "inline_keyboard": [[{"text": "📋 Batal / Menu Utama", "callback_data": "cmd:menu"}]] if is_tg else None,
            "parse_mode": "HTML" if is_tg else None,
        }

    # 1. Jika angka persis, cari berdasarkan No. ID
    if q.isdigit():
        w = db.query(Warga).filter(Warga.id == int(q)).first()
        if w:
            return _format_single_warga_status(w, db, is_tg)

    # 2. Cari berdasarkan Nama (case-insensitive)
    matches = (
        db.query(Warga)
        .filter(Warga.nama.ilike(f"%{q}%"))
        .order_by(Warga.status.asc(), Warga.nama.asc())
        .limit(15)
        .all()
    )
    if not matches:
        return {
            "text": (
                f"❌ Warga dengan kata kunci {_bold(q, is_tg)} tidak ditemukan.\n"
                f"Coba ketik sebagian nama atau No. ID warga."
            ),
            "inline_keyboard": _back_menu_keyboard() if is_tg else None,
            "parse_mode": "HTML" if is_tg else None,
        }

    if len(matches) == 1:
        return _format_single_warga_status(matches[0], db, is_tg)

    lines = [
        f"🔎 Ditemukan {_bold(str(len(matches)), is_tg)} warga untuk {_bold(q, is_tg)}:",
        "--------------------------------",
    ]
    kb = []
    for w in matches:
        st = "🟢" if (w.status or "aktif").lower() == "aktif" else "🔴"
        lines.append(f"{st} ID {_bold(str(w.id), is_tg)} — {_escape(w.nama, is_tg)}")
        if is_tg:
            kb.append([{"text": f"{st} #{w.id} {w.nama}", "callback_data": f"cekid:{w.id}"}])

    if is_tg:
        lines.append("\nTap salah satu nama di bawah untuk melihat detail:")
        kb.append([{"text": "📋 Menu Utama", "callback_data": "cmd:menu"}])
    else:
        lines.append(f"\nKetik *cek <ID>* untuk melihat detail, contoh: *cek {matches[0].id}*")

    return {
        "text": "\n".join(lines),
        "inline_keyboard": kb if is_tg else None,
        "parse_mode": "HTML" if is_tg else None,
    }


def _build_warga_list_reply(active: bool, db: Session, is_tg: bool) -> dict:
    status_val = "aktif" if active else "nonaktif"
    if active:
        rows = (
            db.query(Warga)
            .filter(func.lower(func.coalesce(Warga.status, "aktif")) == "aktif")
            .order_by(Warga.nama.asc())
            .all()
        )
        title = "👥 DAFTAR WARGA AKTIF"
        icon = "🟢"
    else:
        rows = (
            db.query(Warga)
            .filter(func.lower(func.coalesce(Warga.status, "aktif")) != "aktif")
            .order_by(Warga.nama.asc())
            .all()
        )
        title = "🚫 DAFTAR WARGA TIDAK AKTIF"
        icon = "🔴"

    lines = [
        f"{_bold(title, is_tg)} ({len(rows)} Warga)",
        "--------------------------------",
    ]
    if not rows:
        lines.append("Tidak ada data warga pada kategori ini.")
    else:
        for idx, w in enumerate(rows, start=1):
            addr = f" ({w.alamat})" if (w.alamat or "").strip() else ""
            lines.append(f"{idx}. {icon} [{w.id}] {_escape(w.nama, is_tg)}{_escape(addr, is_tg)}")

    if not is_tg:
        lines.append("\n_Ketik *cek <ID>* untuk cek iuran warga, atau *menu*._")

    return {
        "text": "\n".join(lines),
        "inline_keyboard": _back_menu_keyboard() if is_tg else None,
        "parse_mode": "HTML" if is_tg else None,
    }


def _build_link_reply(db: Session, is_tg: bool) -> dict:
    s = _get_setting(db)
    org = (s.nama_organisasi or "RKM & IURAN RT.06").upper()
    website = (s.website or "").strip() or "https://sirkm.arscomcopy.com"
    link_cek = (s.link_cek or "").strip() or "https://sirkm.arscomcopy.com/cek"
    apk_landing = "https://rt06.arscomcopy.com"

    lines = [
        f"🌐 {_bold(f'LINK SITUS APLIKASI — {org}', is_tg)}",
        "--------------------------------",
        f"💻 {_bold('Aplikasi Web:', is_tg)}\n{_escape(website, is_tg)}",
        "",
        f"🔎 {_bold('Cek Riwayat Iuran Warga (Tanpa Login):', is_tg)}\n{_escape(link_cek, is_tg)}",
        "",
        f"📱 {_bold('Download Aplikasi Android (APK):', is_tg)}\n{_escape(apk_landing, is_tg)}",
    ]
    kb = None
    if is_tg:
        kb = [
            [{"text": "💻 Buka Web Aplikasi", "url": website}],
            [{"text": "🔎 Buka Cek Iuran Warga", "url": link_cek}],
            [{"text": "📱 Download APK Android", "url": apk_landing}],
            [{"text": "📋 Menu Utama", "callback_data": "cmd:menu"}],
        ]
    else:
        lines.append("\n_Ketik *menu* untuk kembali ke menu utama._")

    return {
        "text": "\n".join(lines),
        "inline_keyboard": kb,
        "parse_mode": "HTML" if is_tg else None,
    }


def process_bot_command(
    raw_text: str,
    db: Session,
    channel: str = "whatsapp",
    sender_id: str = "",
) -> Optional[dict]:
    """Proses perintah teks / callback dari Telegram atau WhatsApp. Kembalikan None jika pesan tidak relevan."""
    is_tg = channel == "telegram"
    txt = (raw_text or "").strip()
    if not txt:
        return None

    state_key = f"{channel}:{sender_id}" if sender_id else ""
    now_ts = time.time()

    # Bersihkan state kadaluarsa (> 3 menit)
    if state_key and state_key in _WAITING_CEK and _WAITING_CEK[state_key] < now_ts:
        _WAITING_CEK.pop(state_key, None)

    # 1. Callback Telegram khusus
    if txt.startswith("cmd:"):
        cmd = txt[4:].strip().lower()
        if state_key:
            _WAITING_CEK.pop(state_key, None)
        if cmd == "menu":
            return _build_menu_reply(db, is_tg)
        if cmd == "saldo_rkm":
            return _build_saldo_rkm_reply(db, is_tg)
        if cmd == "saldo_yasin":
            return _build_saldo_yasin_reply(db, is_tg)
        if cmd == "cek_prompt":
            if state_key:
                _WAITING_CEK[state_key] = now_ts + 180
            return _build_cek_warga_reply("", db, is_tg)
        if cmd == "warga_aktif":
            return _build_warga_list_reply(True, db, is_tg)
        if cmd == "warga_nonaktif":
            return _build_warga_list_reply(False, db, is_tg)
        if cmd == "link":
            return _build_link_reply(db, is_tg)
        return _build_menu_reply(db, is_tg)

    if txt.startswith("cekid:"):
        wid = txt[6:].strip()
        if state_key:
            _WAITING_CEK.pop(state_key, None)
        return _build_cek_warga_reply(wid, db, is_tg)

    low = txt.lower().strip()
    # Normalisasi command Telegram dengan @botname (misal /saldo@SirkmBot)
    low_cmd = re.sub(r"^/([a-z0-9_]+)@[a-z0-9_]+", r"/\1", low)

    # 2. Menu Utama
    if low_cmd in ("/start", "/menu", "/help", "menu", "0", "help", "bantuan", "📋 menu", "halo", "hai", "hi", "assalamualaikum", "assalamu'alaikum", "p", "info"):
        if state_key:
            _WAITING_CEK.pop(state_key, None)
        return _build_menu_reply(db, is_tg)

    # 3. Saldo Akhir RKM
    if low_cmd in ("1", "/saldo", "/rkm", "saldo", "saldo rkm", "saldo akhir rkm", "rkm", "kas rkm", "💰 saldo rkm"):
        if state_key:
            _WAITING_CEK.pop(state_key, None)
        return _build_saldo_rkm_reply(db, is_tg)

    # 4. Saldo Kas Yasinan
    if low_cmd in ("2", "/yasinan", "/yasin", "yasin", "yasinan", "saldo yasinan", "kas yasinan", "🕌 saldo yasinan"):
        if state_key:
            _WAITING_CEK.pop(state_key, None)
        return _build_saldo_yasin_reply(db, is_tg)

    # 5. Daftar Warga Aktif
    if low_cmd in ("4", "/warga_aktif", "warga aktif", "aktif", "daftar warga aktif", "list warga aktif", "👥 warga aktif"):
        if state_key:
            _WAITING_CEK.pop(state_key, None)
        return _build_warga_list_reply(True, db, is_tg)

    # 6. Daftar Warga Tidak Aktif
    if low_cmd in (
        "5", "/warga_nonaktif", "warga nonaktif", "warga tidak aktif", "tidak aktif",
        "nonaktif", "daftar warga tidak aktif", "list warga tidak aktif", "🚫 warga tidak aktif",
    ):
        if state_key:
            _WAITING_CEK.pop(state_key, None)
        return _build_warga_list_reply(False, db, is_tg)

    # 7. Link Alamat Situs Aplikasi
    if low_cmd in ("6", "/link", "/aplikasi", "link", "aplikasi", "situs", "web", "apk", "🌐 link aplikasi"):
        if state_key:
            _WAITING_CEK.pop(state_key, None)
        return _build_link_reply(db, is_tg)

    # 8. Cek Warga / Tunggakan (dengan atau tanpa argumen)
    if low_cmd in ("3", "/cek", "cek", "tunggakan", "cari", "🔍 cek warga / tunggakan"):
        if state_key:
            _WAITING_CEK[state_key] = now_ts + 180
        return _build_cek_warga_reply("", db, is_tg)

    m_cek = re.match(r"^(?:/cek|/tunggakan|/cari|cek|tunggakan|cari)\s+(.+)$", txt, flags=re.IGNORECASE)
    if m_cek:
        if state_key:
            _WAITING_CEK.pop(state_key, None)
        return _build_cek_warga_reply(m_cek.group(1), db, is_tg)

    # 9. Jika sedang dalam mode menunggu input nama/ID dari prompt sebelumnya
    if state_key and state_key in _WAITING_CEK:
        _WAITING_CEK.pop(state_key, None)
        return _build_cek_warga_reply(txt, db, is_tg)

    # 10. Untuk Telegram private chat, jika pesan tak dikenali tampilkan menu; untuk WA abaikan chat biasa agar tidak spam
    if is_tg:
        return _build_cek_warga_reply(txt, db, is_tg) if len(txt) <= 40 else _build_menu_reply(db, is_tg)
    return None


def _split_text_chunks(text: str, max_len: int = 3900) -> list[str]:
    if len(text) <= max_len:
        return [text]
    chunks = []
    cur = []
    cur_len = 0
    for line in text.splitlines():
        add_len = len(line) + 1
        if cur and cur_len + add_len > max_len:
            chunks.append("\n".join(cur))
            cur = [line]
            cur_len = len(line)
        else:
            cur.append(line)
            cur_len += add_len
    if cur:
        chunks.append("\n".join(cur))
    return chunks


async def send_telegram_reply(client: httpx.AsyncClient, token: str, chat_id: int | str, reply: dict) -> None:
    base = f"https://api.telegram.org/bot{token}"
    chunks = _split_text_chunks(reply.get("text") or "", 3900)
    parse_mode = reply.get("parse_mode") or "HTML"
    inline_kb = reply.get("inline_keyboard")
    show_reply_kb = bool(reply.get("show_reply_keyboard"))

    for idx, chunk in enumerate(chunks):
        is_last = idx == len(chunks) - 1
        payload: dict = {
            "chat_id": chat_id,
            "text": chunk,
            "disable_web_page_preview": True,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if is_last and inline_kb:
            payload["reply_markup"] = {"inline_keyboard": inline_kb}
        elif idx == 0 and show_reply_kb and not inline_kb:
            payload["reply_markup"] = _persistent_reply_keyboard()
        await client.post(f"{base}/sendMessage", json=payload)

    # Jika /start menampilkan inline keyboard, kirim juga reply keyboard ringkas sekali saja jika diminta
    if show_reply_kb and inline_kb:
        await client.post(
            f"{base}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": "⌨️ Tombol cepat juga aktif di keyboard bawah.",
                "reply_markup": _persistent_reply_keyboard(),
            },
        )


async def test_telegram_bot(token: str) -> dict:
    tok = (token or "").strip()
    if not tok:
        return {"ok": False, "message": "Token Bot Telegram belum diisi."}
    base = f"https://api.telegram.org/bot{tok}"
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            r = await client.get(f"{base}/getMe")
            data = r.json()
            if not data.get("ok"):
                return {"ok": False, "message": data.get("description") or f"HTTP {r.status_code}"}
            bot_info = data.get("result") or {}
            # Daftarkan menu tombol '/' Telegram sekaligus
            await client.post(f"{base}/setMyCommands", json={"commands": TELEGRAM_COMMANDS})
            TELEGRAM_BOT_STATE["username"] = bot_info.get("username") or ""
            TELEGRAM_BOT_STATE["first_name"] = bot_info.get("first_name") or ""
            TELEGRAM_BOT_STATE["connected"] = True
            TELEGRAM_BOT_STATE["last_error"] = ""
            TELEGRAM_BOT_STATE["registered_token"] = tok
            return {
                "ok": True,
                "id": bot_info.get("id"),
                "username": bot_info.get("username") or "",
                "first_name": bot_info.get("first_name") or "",
                "message": f"Terhubung ke @{bot_info.get('username', '')} ({bot_info.get('first_name', '')}) & menu perintah '/' aktif!",
            }
    except Exception as exc:
        return {"ok": False, "message": f"Gagal terhubung ke API Telegram: {exc}"}


async def telegram_bot_loop() -> None:
    """Background long-polling worker untuk Telegram Bot (berjalan otomatis saat telegram_bot_enabled=True)."""
    offset = 0
    while True:
        db = SessionLocal()
        try:
            s = db.query(Setting).filter(Setting.id == 1).first()
            enabled = bool(s and s.telegram_bot_enabled)
            token = (s.telegram_bot_token or "").strip() if s else ""
        except Exception:
            enabled = False
            token = ""
        finally:
            db.close()

        if not enabled or not token:
            TELEGRAM_BOT_STATE["running"] = False
            TELEGRAM_BOT_STATE["connected"] = False
            await asyncio.sleep(4)
            continue

        TELEGRAM_BOT_STATE["running"] = True
        base = f"https://api.telegram.org/bot{token}"
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                if TELEGRAM_BOT_STATE["registered_token"] != token:
                    me_r = await client.get(f"{base}/getMe")
                    me_j = me_r.json()
                    if me_j.get("ok"):
                        res_me = me_j.get("result") or {}
                        TELEGRAM_BOT_STATE["username"] = res_me.get("username") or ""
                        TELEGRAM_BOT_STATE["first_name"] = res_me.get("first_name") or ""
                        TELEGRAM_BOT_STATE["connected"] = True
                        TELEGRAM_BOT_STATE["last_error"] = ""
                        TELEGRAM_BOT_STATE["registered_token"] = token
                        await client.post(f"{base}/setMyCommands", json={"commands": TELEGRAM_COMMANDS})
                        # Pastikan webhook lama dihapus agar getUpdates berjalan mulus
                        await client.post(f"{base}/deleteWebhook", json={"drop_pending_updates": False})
                    else:
                        TELEGRAM_BOT_STATE["connected"] = False
                        TELEGRAM_BOT_STATE["last_error"] = me_j.get("description") or "Token tidak valid"
                        await asyncio.sleep(10)
                        continue

                resp = await client.get(
                    f"{base}/getUpdates",
                    params={
                        "offset": offset,
                        "timeout": 20,
                        "allowed_updates": '["message","callback_query"]',
                    },
                )
                TELEGRAM_BOT_STATE["last_poll_at"] = datetime.now().strftime("%H:%M:%S")
                data = resp.json()
                if not data.get("ok"):
                    TELEGRAM_BOT_STATE["connected"] = False
                    TELEGRAM_BOT_STATE["last_error"] = data.get("description") or f"HTTP {resp.status_code}"
                    await asyncio.sleep(6)
                    continue

                TELEGRAM_BOT_STATE["connected"] = True
                TELEGRAM_BOT_STATE["last_error"] = ""

                for upd in data.get("result") or []:
                    upd_id = int(upd.get("update_id") or 0)
                    if upd_id >= offset:
                        offset = upd_id + 1

                    cb = upd.get("callback_query")
                    msg = upd.get("message")
                    chat_id = None
                    sender_id = ""
                    incoming_text = ""

                    if cb:
                        cb_id = cb.get("id")
                        if cb_id:
                            try:
                                await client.post(f"{base}/answerCallbackQuery", json={"callback_query_id": cb_id})
                            except Exception:
                                pass
                        cb_msg = cb.get("message") or {}
                        chat_id = (cb_msg.get("chat") or {}).get("id")
                        sender_id = str((cb.get("from") or {}).get("id") or chat_id or "")
                        incoming_text = str(cb.get("data") or "").strip()
                    elif msg:
                        chat_id = (msg.get("chat") or {}).get("id")
                        sender_id = str((msg.get("from") or {}).get("id") or chat_id or "")
                        incoming_text = str(msg.get("text") or "").strip()

                    if not chat_id or not incoming_text:
                        continue

                    db_cmd = SessionLocal()
                    try:
                        reply = process_bot_command(incoming_text, db_cmd, channel="telegram", sender_id=sender_id)
                    finally:
                        db_cmd.close()

                    if reply:
                        await send_telegram_reply(client, token, chat_id, reply)
        except asyncio.CancelledError:
            TELEGRAM_BOT_STATE["running"] = False
            raise
        except Exception as exc:
            TELEGRAM_BOT_STATE["connected"] = False
            TELEGRAM_BOT_STATE["last_error"] = str(exc)[:180]
            await asyncio.sleep(5)
