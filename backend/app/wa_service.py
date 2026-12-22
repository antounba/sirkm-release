import base64
from datetime import datetime
import httpx
from sqlalchemy.orm import Session
from .models import Setting


def _join_gateway_url(base_url: str, path: str) -> str:
    p = (path or "").strip()
    if p.startswith(("http://", "https://")):
        return p
    b = (base_url or "").strip().rstrip("/")
    if not b:
        return ""
    if not p:
        return b
    return f"{b}/{p.lstrip('/')}"


def _custom_headers(setting: Setting) -> dict:
    headers = {"Content-Type": "application/json", "Accept": "application/json, image/*, */*"}
    tok = (setting.wa_custom_token or "").strip()
    if tok:
        headers["Authorization"] = tok if tok.lower().startswith("bearer ") else f"Bearer {tok}"
        headers["X-Api-Key"] = tok
    return headers


async def send_wa(target: str, message: str, db: Session) -> dict:
    setting = db.query(Setting).filter(Setting.id == 1).first()
    if not setting or setting.wa_status != "on":
        return {"status": False, "reason": "Fitur WhatsApp sedang OFF"}
    if not target or not str(target).strip():
        return {"status": False, "reason": "Nomor tujuan kosong"}

    mode = (setting.wa_gateway_mode or "fonnte").strip().lower()

    if mode == "custom":
        base_url = (setting.wa_custom_url or "").strip()
        send_url = _join_gateway_url(base_url, setting.wa_custom_send_path or "/send")
        if not send_url:
            return {"status": False, "reason": "Alamat Server WA Gateway sendiri belum diisi"}

        phone = normalize_phone(target)
        payload = {
            "number": phone,
            "target": phone,
            "phone": phone,
            "to": phone,
            "chatId": f"{phone}@c.us",
            "message": message,
            "text": message,
        }
        sess = (setting.wa_custom_session or "").strip()
        if sess:
            payload["session"] = sess
            payload["sender"] = sess
            payload["device"] = sess
        tok = (setting.wa_custom_token or "").strip()
        if tok:
            payload["api_key"] = tok
            payload["token"] = tok

        try:
            async with httpx.AsyncClient(timeout=15.0, verify=False) as client:
                resp = await client.post(send_url, headers=_custom_headers(setting), json=payload)
                if resp.status_code == 404 and base_url and not send_url.rstrip("/").endswith("/send"):
                    fallback_send = _join_gateway_url(base_url, "/send")
                    resp = await client.post(fallback_send, headers=_custom_headers(setting), json=payload)
                ok_http = 200 <= resp.status_code < 300
                try:
                    body = resp.json()
                    if isinstance(body, dict):
                        if body.get("ok") is False or body.get("status") is False or body.get("success") is False:
                            return {
                                "status": False,
                                "reason": body.get("message") or body.get("reason") or body.get("error") or f"HTTP {resp.status_code}",
                                "raw": body,
                            }
                        return {"status": ok_http, "raw": body}
                    return {"status": ok_http, "raw": body}
                except Exception:
                    return {
                        "status": ok_http,
                        "reason": "" if ok_http else f"HTTP {resp.status_code}: {resp.text[:160]}",
                        "raw": resp.text[:200],
                    }
        except Exception as exc:
            return {"status": False, "reason": f"Gagal terhubung ke server WA: {exc}"}

    # Mode default: Fonnte
    if not setting.api_fonnte:
        return {"status": False, "reason": "Token Fonnte belum diisi"}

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


def should_notify_auth_wa(setting: Setting | None, role: str, event: str) -> bool:
    if not setting or setting.wa_status != "on":
        return False
    if event == "login" and not bool(setting.wa_notif_login):
        return False
    if event == "logout" and not bool(setting.wa_notif_logout):
        return False
    raw_roles = (setting.wa_notif_roles or "").strip()
    if not raw_roles:
        return False
    allowed = {r.strip().lower() for r in raw_roles.split(",") if r.strip()}
    return (role or "").strip().lower() in allowed


async def send_wa_auth_event(
    no_hp: str,
    nama: str,
    role: str,
    event: str,
    db: Session,
    reason: str = "",
) -> dict:
    setting = db.query(Setting).filter(Setting.id == 1).first()
    nama_org = setting.nama_organisasi if setting else "RKM & IURAN RT.06"
    waktu = datetime.now().strftime("%d-%m-%Y %H:%M")
    role_label = (role or "user").upper()
    display_name = (nama or "Pengurus").strip()

    if event == "logout":
        ket_line = f"📝 Keterangan: {reason}\n" if reason else ""
        pesan = (
            f"👋 *NOTIFIKASI LOGOUT SISTEM*\n"
            f"*{nama_org}*\n"
            f"--------------------------------\n"
            f"Halo *{display_name}*,\n"
            f"Anda telah *KELUAR (LOGOUT)* dari sistem.\n"
            f"👤 Role: *{role_label}*\n"
            f"🕒 Waktu: {waktu}\n"
            f"{ket_line}"
            f"--------------------------------\n"
            f"Terima kasih telah bertugas hari ini."
        )
    else:
        pesan = (
            f"👋 *SELAMAT DATANG DI SISTEM*\n"
            f"*{nama_org}*\n"
            f"--------------------------------\n"
            f"Halo *{display_name}*,\n"
            f"Anda berhasil *LOGIN* ke aplikasi.\n"
            f"👤 Role: *{role_label}*\n"
            f"🕒 Waktu: {waktu}\n"
            f"--------------------------------\n"
            f"_Jika ini bukan aktivitas Anda, segera hubungi Admin._"
        )
    return await send_wa(no_hp, pesan, db)


async def send_wa_backup_event(
    event_type: str,
    filename: str,
    size_bytes: int,
    actor: str,
    db: Session,
    detail: str = "",
) -> dict:
    setting = db.query(Setting).filter(Setting.id == 1).first()
    if not setting or setting.wa_status != "on":
        return {"status": False, "reason": "Fitur WhatsApp sedang OFF"}

    if event_type == "autobackup" and not bool(setting.wa_notif_autobackup):
        return {"status": False, "reason": "Notifikasi WA Auto-Backup nonaktif"}
    if event_type == "backup" and not bool(setting.wa_notif_backup):
        return {"status": False, "reason": "Notifikasi WA Backup Manual nonaktif"}
    if event_type == "restore" and not bool(setting.wa_notif_restore):
        return {"status": False, "reason": "Notifikasi WA Restore nonaktif"}

    admin_hp = normalize_phone(setting.no_hp_admin or "")
    if len(admin_hp) < 9:
        return {"status": False, "reason": "No WA Admin belum diisi"}

    nama_org = setting.nama_organisasi if setting else "RKM & IURAN RT.06"
    waktu = datetime.now().strftime("%d-%m-%Y %H:%M")
    if size_bytes >= 1024 * 1024:
        size_str = f"{size_bytes / (1024 * 1024):.2f} MB"
    elif size_bytes > 0:
        size_str = f"{size_bytes / 1024:.1f} KB"
    else:
        size_str = "-"

    if event_type == "autobackup":
        judul = "AUTO-BACKUP DATABASE HARIAN"
        ikon = "🤖"
    elif event_type == "restore":
        judul = "RESTORE DATABASE"
        ikon = "♻️"
    else:
        judul = "BACKUP DATABASE MANUAL"
        ikon = "💾"

    detail_line = f"📝 Info: {detail}\n" if detail else ""
    pesan = (
        f"{ikon} *{judul}*\n"
        f"*{nama_org}*\n"
        f"--------------------------------\n"
        f"📁 File: *{filename}*\n"
        f"📦 Ukuran: {size_str}\n"
        f"👤 Oleh: *{actor or 'Admin'}*\n"
        f"🕒 Waktu: {waktu}\n"
        f"{detail_line}"
        f"--------------------------------\n"
        f"_Notifikasi keamanan otomatis sistem SI RKM._"
    )
    return await send_wa(admin_hp, pesan, db)


def _extract_qr_from_json(obj) -> tuple[bool, str, str, str]:
    """Return (connected, qr_data_url, qr_text, message) from arbitrary gateway JSON."""
    if not isinstance(obj, dict):
        return False, "", "", ""

    status_str = str(
        obj.get("status")
        or obj.get("state")
        or obj.get("connection")
        or (obj.get("data", {}).get("status") if isinstance(obj.get("data"), dict) else "")
        or ""
    ).strip().lower()
    connected = bool(
        obj.get("connected") is True
        or obj.get("ready") is True
        or obj.get("authenticated") is True
        or status_str in ("connected", "open", "ready", "working", "authenticated", "paired", "online")
    )
    msg = str(
        obj.get("message")
        or obj.get("detail")
        or obj.get("reason")
        or (obj.get("data", {}).get("message") if isinstance(obj.get("data"), dict) else "")
        or ""
    ).strip()

    candidates = [
        obj.get("qr_data_url"),
        obj.get("qrDataUrl"),
        obj.get("qr"),
        obj.get("qrcode"),
        obj.get("qrCode"),
        obj.get("qr_code"),
        obj.get("image"),
        obj.get("url"),
    ]
    if isinstance(obj.get("data"), dict):
        d = obj["data"]
        candidates.extend([
            d.get("qr_data_url"), d.get("qrDataUrl"),
            d.get("qr"), d.get("qrcode"), d.get("qrCode"), d.get("qr_code"), d.get("image"), d.get("url"),
        ])

    for val in candidates:
        if not val or not isinstance(val, str):
            continue
        s = val.strip()
        if s.startswith("data:image/"):
            return connected, s, "", msg
        if len(s) > 100 and not s.startswith(("http://", "https://")) and " " not in s and s.startswith(("iVBOR", "/9j/", "PHN2")):
            mime = "image/png" if s.startswith("iVBOR") else ("image/jpeg" if s.startswith("/9j/") else "image/svg+xml")
            return connected, f"data:{mime};base64,{s}", "", msg
        if len(s) >= 20 and not s.startswith(("http://", "https://")):
            return connected, "", s, msg

    return connected, "", "", msg


async def fetch_wa_gateway_qr(setting: Setting | None, fresh: bool = False) -> dict:
    if not setting:
        return {"ok": False, "mode": "fonnte", "message": "Pengaturan belum tersedia."}

    mode = (setting.wa_gateway_mode or "fonnte").strip().lower()
    if mode == "fonnte":
        tok = (setting.api_fonnte or "").strip()
        if not tok:
            return {
                "ok": False,
                "mode": "fonnte",
                "connected": False,
                "message": "Token API Fonnte belum diisi.",
            }
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.post(
                    "https://api.fonnte.com/qr",
                    headers={"Authorization": tok},
                    data={"type": "qr"},
                )
                body = resp.json() if "json" in (resp.headers.get("content-type") or "").lower() else {}
                connected, qr_data_url, qr_text, msg = _extract_qr_from_json(body)
                if not connected and isinstance(body, dict):
                    reason = str(body.get("reason") or "").lower()
                    if "already connect" in reason or "connected" in reason:
                        connected = True
                return {
                    "ok": True,
                    "mode": "fonnte",
                    "connected": connected,
                    "qr_data_url": qr_data_url,
                    "qr_text": qr_text,
                    "message": msg or ("Perangkat Fonnte sudah terhubung." if connected else "Scan QR dengan WhatsApp di HP Anda."),
                    "open_url": "https://md.fonnte.com/new/device.php",
                }
        except Exception as exc:
            return {
                "ok": False,
                "mode": "fonnte",
                "connected": False,
                "message": f"Gagal mengambil QR Fonnte: {exc}",
                "open_url": "https://md.fonnte.com/new/device.php",
            }

    # Mode custom / server sendiri (mendukung pos-wa-gateway & WA-GW umum)
    base_url = (setting.wa_custom_url or "").strip().rstrip("/")
    qr_url = _join_gateway_url(base_url, setting.wa_custom_qr_path or "/status")
    if not qr_url:
        return {
            "ok": False,
            "mode": "custom",
            "connected": False,
            "message": "Alamat Server WA Gateway belum diisi.",
        }
    sess = (setting.wa_custom_session or "").strip()
    params = {"session": sess} if sess else None
    try:
        async with httpx.AsyncClient(timeout=20.0, verify=False, follow_redirects=True) as client:
            if fresh and base_url:
                try:
                    c_resp = await client.post(
                        f"{base_url}/connect",
                        headers=_custom_headers(setting),
                        json={"fresh": True},
                    )
                    if 200 <= c_resp.status_code < 300 and "json" in (c_resp.headers.get("content-type") or "").lower():
                        body = c_resp.json()
                        connected, qr_data_url, qr_text, msg = _extract_qr_from_json(body)
                        phone = str(body.get("phone") or "").strip() if isinstance(body, dict) else ""
                        name = str(body.get("name") or "").strip() if isinstance(body, dict) else ""
                        return {
                            "ok": True,
                            "mode": "custom",
                            "connected": connected,
                            "phone": phone,
                            "name": name,
                            "qr_data_url": qr_data_url,
                            "qr_text": qr_text,
                            "can_disconnect": True,
                            "message": (
                                f"Terhubung ke WhatsApp: {name or 'Device'} ({phone})" if (connected and phone)
                                else ("Gateway terhubung & siap kirim." if connected
                                else (msg or "Scan QR baru dengan WhatsApp (Perangkat Tertaut)."))
                            ),
                            "open_url": qr_url,
                        }
                except Exception:
                    pass

            resp = await client.get(qr_url, headers=_custom_headers(setting), params=params)
            if resp.status_code == 404 and base_url and not qr_url.rstrip("/").endswith("/status"):
                qr_url = _join_gateway_url(base_url, "/status")
                resp = await client.get(qr_url, headers=_custom_headers(setting), params=params)
            ctype = (resp.headers.get("content-type") or "").lower()
            if ctype.startswith("image/"):
                mime = ctype.split(";")[0].strip()
                b64 = base64.b64encode(resp.content).decode("ascii")
                return {
                    "ok": True,
                    "mode": "custom",
                    "connected": False,
                    "qr_data_url": f"data:{mime};base64,{b64}",
                    "qr_text": "",
                    "message": "Scan QR di bawah menggunakan WhatsApp (Perangkat Tertaut).",
                    "open_url": qr_url,
                }
            if "json" in ctype:
                body = resp.json()
                is_pos_gw = isinstance(body, dict) and body.get("service") == "pos-wa-gateway"
                connected, qr_data_url, qr_text, msg = _extract_qr_from_json(body)
                # Jika pos-wa-gateway sedang disconnected & belum ada QR, otomatis panggil POST /connect
                if is_pos_gw and not connected and not qr_data_url and base_url:
                    try:
                        c_resp = await client.post(
                            f"{base_url}/connect",
                            headers=_custom_headers(setting),
                            json={"fresh": False},
                        )
                        if 200 <= c_resp.status_code < 300 and "json" in (c_resp.headers.get("content-type") or "").lower():
                            body = c_resp.json()
                            connected, qr_data_url, qr_text, msg = _extract_qr_from_json(body)
                    except Exception:
                        pass

                phone = str(body.get("phone") or "").strip() if isinstance(body, dict) else ""
                name = str(body.get("name") or "").strip() if isinstance(body, dict) else ""
                last_err = str(body.get("last_error") or "").strip() if isinstance(body, dict) else ""
                ok_flag = not (isinstance(body, dict) and body.get("ok") is False)
                return {
                    "ok": ok_flag and (200 <= resp.status_code < 400),
                    "mode": "custom",
                    "connected": connected,
                    "phone": phone,
                    "name": name,
                    "can_disconnect": is_pos_gw,
                    "qr_data_url": qr_data_url,
                    "qr_text": qr_text,
                    "message": (
                        f"Terhubung ke WhatsApp: {name or 'Device'} ({phone})" if (connected and phone)
                        else ("Gateway terhubung & siap kirim." if connected
                        else (msg or last_err or ("Scan QR dengan WhatsApp (Perangkat Tertaut)." if (qr_data_url or qr_text) else f"Server merespons (HTTP {resp.status_code}).")))
                    ),
                    "open_url": qr_url,
                }
            return {
                "ok": 200 <= resp.status_code < 400,
                "mode": "custom",
                "connected": False,
                "qr_data_url": "",
                "qr_text": "",
                "is_html": "html" in ctype,
                "message": "Server gateway menyediakan halaman scan web. Klik tombol Buka Halaman Scan di bawah." if "html" in ctype else f"Server merespons HTTP {resp.status_code}.",
                "open_url": qr_url,
            }
    except Exception as exc:
        return {
            "ok": False,
            "mode": "custom",
            "connected": False,
            "message": f"Gagal terhubung ke {qr_url}: {exc}",
            "open_url": qr_url,
        }


async def disconnect_wa_gateway(setting: Setting | None) -> dict:
    if not setting:
        return {"ok": False, "message": "Pengaturan belum tersedia."}
    base_url = (setting.wa_custom_url or "").strip().rstrip("/")
    if not base_url:
        return {"ok": False, "message": "Alamat Server WA Gateway belum diisi."}
    try:
        async with httpx.AsyncClient(timeout=12.0, verify=False) as client:
            resp = await client.post(f"{base_url}/disconnect", headers=_custom_headers(setting), json={})
            body = resp.json() if "json" in (resp.headers.get("content-type") or "").lower() else {}
            ok = 200 <= resp.status_code < 300 and not (isinstance(body, dict) and body.get("ok") is False)
            return {
                "ok": ok,
                "message": (body.get("message") if isinstance(body, dict) else None) or ("Sesi WhatsApp diputuskan." if ok else f"HTTP {resp.status_code}"),
            }
    except Exception as exc:
        return {"ok": False, "message": f"Gagal memutuskan sesi WA: {exc}"}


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
