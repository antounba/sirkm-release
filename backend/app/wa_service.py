from datetime import datetime
import httpx
from sqlalchemy.orm import Session
from .models import Setting


async def send_wa(target: str, message: str, db: Session) -> dict:
    setting = db.query(Setting).filter(Setting.id == 1).first()
    if not setting or setting.wa_status != "on":
        return {"status": False, "reason": "Fitur WhatsApp sedang OFF"}
    if not setting.api_fonnte or not target:
        return {"status": False, "reason": "Token Fonnte atau nomor tujuan kosong"}

    url = (setting.api_url or "").strip() or "https://api.fonnte.com/send"
    headers = {"Authorization": setting.api_fonnte}
    data = {"target": target, "message": message, "countryCode": "62"}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, headers=headers, data=data)
            try:
                return resp.json()
            except Exception:
                return {"status": resp.status_code == 200, "raw": resp.text}
    except Exception as exc:
        return {"status": False, "reason": str(exc)}


def normalize_phone(hp: str) -> str:
    digits = "".join(ch for ch in (hp or "") if ch.isdigit())
    if not digits:
        return ""
    if digits.startswith("0"):
        return "62" + digits[1:]
    if digits.startswith("8"):
        return "62" + digits
    return digits


async def send_wa_payment_receipt(
    no_hp: str,
    nama_warga: str,
    bulan_names: list[str],
    tahun: int,
    total: int,
    petugas: str,
    db: Session,
    warga_id: int | str | None = None,
) -> dict:
    setting = db.query(Setting).filter(Setting.id == 1).first()
    nama_org = setting.nama_organisasi if setting else "RKM & IURAN RT.06"
    link_cek = setting.link_cek if setting else "https://sirkm.arscomcopy.com/cek"
    waktu = datetime.now().strftime("%d-%m-%Y %H:%M")
    total_str = f"Rp {total:,.0f}".replace(",", ".")
    id_line = f"🆔 No. ID: *{warga_id}*\n" if warga_id not in (None, "") else ""

    pesan = (
        f"✅ *BUKTI PEMBAYARAN IURAN*\n"
        f"*{nama_org}*\n"
        f"--------------------------------\n"
        f"{id_line}"
        f"👤 Nama: *{nama_warga}*\n"
        f"📅 Bulan: {', '.join(bulan_names)} {tahun}\n"
        f"💰 Total: *{total_str}*\n"
        f"🕒 Waktu: {waktu}\n"
        f"🧾 Petugas: {petugas}\n"
        f"--------------------------------\n"
        f"Cek riwayat iuran Anda di:\n{link_cek}\n"
        f"Terima kasih atas partisipasi Anda."
    )
    return await send_wa(no_hp, pesan, db)


async def send_wa_reset_account(
    no_hp: str,
    username: str,
    reset_link: str,
    otp_code: str,
    purpose: str,
    db: Session,
    include_link: bool = True,
    valid_minutes: int = 5,
) -> dict:
    setting = db.query(Setting).filter(Setting.id == 1).first()
    nama_org = setting.nama_organisasi if setting else "RKM & IURAN RT.06"
    if purpose == "reset_password":
        judul = "RESET PASSWORD AKUN"
        aksi = "membuat Password baru Anda"
    else:
        judul = "RESET / UBAH EMAIL (USERNAME) AKUN"
        aksi = "memperbarui Email (Username Login) Anda"

    header = (
        f"🔐 *{judul}*\n"
        f"*{nama_org}*\n"
        f"--------------------------------\n"
        f"👤 Akun Saat Ini: *{username}*\n"
        f"🔑 Kode OTP: *{otp_code}*\n"
        f"⏳ Berlaku: {valid_minutes} menit\n"
        f"--------------------------------\n"
    )
    if include_link and reset_link:
        body = (
            f"Klik link berikut untuk {aksi}:\n"
            f"{reset_link}\n\n"
            f"Atau masukkan Kode OTP di atas pada menu *Lupa Password / Reset Email* di aplikasi.\n"
            f"_Jangan bagikan link atau kode OTP ini kepada siapapun._"
        )
    else:
        body = (
            f"Masukkan Kode OTP di atas pada menu *Lupa Password / Reset Email* di aplikasi untuk {aksi}.\n"
            f"_Jangan bagikan kode OTP ini kepada siapapun._"
        )
    return await send_wa(no_hp, header + body, db)
