import random
import secrets
from datetime import datetime, timedelta
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User, Setting, UserResetToken
from ..auth import (
    verify_password, hash_password, validate_password_policy,
    create_access_token, get_current_user, get_user_menus,
)
from ..activity import log_activity
from ..wa_service import normalize_phone, send_wa_reset_account

router = APIRouter(prefix="/api/auth", tags=["Auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


class VerifyAdminPasswordRequest(BaseModel):
    password: str


class RequestResetBody(BaseModel):
    no_hp: str
    purpose: str = "reset_password"  # reset_password | reset_email
    platform: str = "web"  # web | apk


class ConfirmResetBody(BaseModel):
    token: Optional[str] = None
    no_hp: Optional[str] = None
    otp_code: Optional[str] = None
    email: Optional[str] = None
    new_password: Optional[str] = None
    use_email_as_username: bool = True


def _serialize_setting(s: Setting | None) -> dict:
    if not s:
        return {
            "nama_organisasi": "RKM & IURAN RT.06",
            "alamat": "",
            "website": "https://sirkm.arscomcopy.com",
            "link_cek": "https://sirkm.arscomcopy.com/cek",
            "ketua": "",
            "bendahara": "",
            "wa_status": "off",
            "biaya_iuran_bulanan": 10000,
            "logo": "logo_1768532541.png",
            "struk_tampil_logo": True,
            "auto_logout_minutes": 15,
        }
    return {
        "nama_organisasi": s.nama_organisasi or "RKM & IURAN RT.06",
        "alamat": s.alamat or "",
        "website": s.website or "https://sirkm.arscomcopy.com",
        "link_cek": s.link_cek or "https://sirkm.arscomcopy.com/cek",
        "ketua": s.ketua or "",
        "bendahara": s.bendahara or "",
        "wa_status": s.wa_status or "off",
        "biaya_iuran_bulanan": int(s.biaya_iuran_bulanan or 10000),
        "logo": s.logo or "logo_1768532541.png",
        "struk_tampil_logo": True if s.struk_tampil_logo is None else bool(s.struk_tampil_logo),
        "auto_logout_minutes": int(s.auto_logout_minutes or 15),
    }


def _mask_phone(hp: str) -> str:
    s = "".join(ch for ch in (hp or "") if ch.isdigit())
    if len(s) <= 5:
        return s or "-"
    return f"{s[:4]}****{s[-3:]}"


def get_reset_base_url(setting: Setting | None, request: Request) -> str:
    if setting and setting.website and setting.website.strip().startswith(("http://", "https://")):
        return setting.website.strip().rstrip("/")
    req_base = str(request.base_url or "").strip().rstrip("/")
    return req_base or "https://sirkm.arscomcopy.com"


def _find_user_by_phone(db: Session, no_hp: str) -> Optional[User]:
    norm = normalize_phone(no_hp)
    if len(norm) < 9:
        return None
    for u in db.query(User).all():
        if normalize_phone(u.no_hp or "") == norm:
            return u
    return None


@router.post("/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    ident = req.username.strip().lower()
    if not ident:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email / Username atau password salah.",
        )

    user = (
        db.query(User)
        .filter(
            or_(
                func.lower(User.username) == ident,
                (func.length(func.trim(func.coalesce(User.email, ""))) > 0)
                & (func.lower(User.email) == ident),
            )
        )
        .first()
    )
    if not user or not verify_password(req.password, user.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email / Username atau password salah.",
        )

    token = create_access_token(user)
    menus = get_user_menus(user, db)
    setting = db.query(Setting).filter(Setting.id == 1).first()
    log_activity(db, user, "Auth", "Login", f"User '{user.username}' ({user.role}) masuk ke sistem")

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "username": user.username,
            "nama_lengkap": user.nama_lengkap or "",
            "email": user.email or "",
            "role": user.role,
            "no_hp": user.no_hp or "",
        },
        "menus": menus,
        "settings": _serialize_setting(setting),
    }


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    setting = db.query(Setting).filter(Setting.id == 1).first()
    return {
        "user": {
            "id": user.id,
            "username": user.username,
            "nama_lengkap": user.nama_lengkap or "",
            "email": user.email or "",
            "role": user.role,
            "no_hp": user.no_hp or "",
        },
        "menus": get_user_menus(user, db),
        "settings": _serialize_setting(setting),
    }


@router.put("/password")
def change_password(
    req: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(req.old_password, user.password):
        raise HTTPException(status_code=400, detail="Password lama tidak sesuai.")
    validate_password_policy(req.new_password)
    user.password = hash_password(req.new_password)
    db.commit()
    log_activity(db, user, "Auth", "Ubah Password", f"User '{user.username}' mengubah password")
    return {"message": "Password berhasil diperbarui."}


@router.post("/verify-admin-password")
def verify_admin_password(
    req: VerifyAdminPasswordRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    pw = req.password or ""
    if not pw:
        raise HTTPException(status_code=400, detail="Password Admin wajib diisi.")
    admins = db.query(User).filter(User.role == "admin").all()
    for adm in admins:
        if verify_password(pw, adm.password):
            log_activity(
                db,
                user,
                "Dashboard",
                "Buka Saldo Kolektor",
                f"User '{user.username}' membuka tampilan angka dashboard dengan verifikasi password admin '{adm.username}'",
            )
            return {"verified": True, "admin_name": adm.nama_lengkap or adm.username}
    raise HTTPException(status_code=403, detail="Password Admin salah.")


@router.post("/request-reset")
async def request_reset_via_wa(
    req: RequestResetBody,
    request: Request,
    db: Session = Depends(get_db),
):
    user = _find_user_by_phone(db, req.no_hp)
    if not user:
        raise HTTPException(
            status_code=404,
            detail="Nomor HP tidak terdaftar di sistem. Hubungi Admin RT untuk mendaftarkan nomor HP Anda.",
        )

    purpose = req.purpose if req.purpose in ("reset_password", "reset_email") else "reset_password"
    include_link = (req.platform or "web").strip().lower() != "apk"
    valid_minutes = 5

    db.query(UserResetToken).filter(
        UserResetToken.user_id == user.id,
        UserResetToken.used == False,
    ).update({"used": True})

    token = secrets.token_urlsafe(24)
    otp_code = f"{random.randint(100000, 999999)}"
    expires_at = datetime.now() + timedelta(minutes=valid_minutes)
    rec = UserResetToken(
        user_id=user.id,
        token=token,
        otp_code=otp_code,
        purpose=purpose,
        expires_at=expires_at,
        used=False,
    )
    db.add(rec)
    db.commit()

    setting = db.query(Setting).filter(Setting.id == 1).first()
    reset_link = f"{get_reset_base_url(setting, request)}/?reset_token={token}" if include_link else ""
    wa_res = await send_wa_reset_account(
        user.no_hp or "",
        user.username,
        reset_link,
        otp_code,
        purpose,
        db,
        include_link=include_link,
        valid_minutes=valid_minutes,
    )
    if not bool(wa_res.get("status")):
        reason = wa_res.get("reason") or "Periksa status WA Gateway / Token Fonnte"
        raise HTTPException(status_code=400, detail=f"Gagal mengirim WhatsApp: {reason}")

    log_activity(
        db,
        user,
        "Auth",
        "Request Reset WA",
        f"Mengirim {'link & OTP' if include_link else 'OTP (APK)'} {purpose} ke WhatsApp {_mask_phone(user.no_hp or '')}",
    )
    return {
        "message": (
            f"Link reset & kode OTP telah dikirim ke WhatsApp Anda (berlaku {valid_minutes} menit)."
            if include_link
            else f"Kode OTP reset telah dikirim ke WhatsApp Anda (berlaku {valid_minutes} menit)."
        ),
        "masked_hp": _mask_phone(user.no_hp or ""),
        "username": user.username,
        "nama_lengkap": user.nama_lengkap or "",
        "purpose": purpose,
        "valid_minutes": valid_minutes,
    }


@router.get("/reset-info")
def get_reset_info(token: str = Query(...), db: Session = Depends(get_db)):
    rec = (
        db.query(UserResetToken)
        .filter(
            UserResetToken.token == token.strip(),
            UserResetToken.used == False,
            UserResetToken.expires_at > datetime.now(),
        )
        .first()
    )
    if not rec:
        raise HTTPException(status_code=400, detail="Link reset tidak valid atau sudah kadaluarsa.")
    user = db.query(User).filter(User.id == rec.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Akun pengguna tidak ditemukan.")
    return {
        "valid": True,
        "username": user.username,
        "nama_lengkap": user.nama_lengkap or "",
        "email": user.email or "",
        "role": user.role,
        "masked_hp": _mask_phone(user.no_hp or ""),
        "purpose": rec.purpose,
    }


@router.post("/confirm-reset")
def confirm_reset_account(req: ConfirmResetBody, db: Session = Depends(get_db)):
    rec = None
    user = None

    if req.token and req.token.strip():
        rec = (
            db.query(UserResetToken)
            .filter(
                UserResetToken.token == req.token.strip(),
                UserResetToken.used == False,
                UserResetToken.expires_at > datetime.now(),
            )
            .first()
        )
        if rec:
            user = db.query(User).filter(User.id == rec.user_id).first()
    elif req.no_hp and req.otp_code:
        user = _find_user_by_phone(db, req.no_hp)
        if user:
            rec = (
                db.query(UserResetToken)
                .filter(
                    UserResetToken.user_id == user.id,
                    UserResetToken.otp_code == req.otp_code.strip(),
                    UserResetToken.used == False,
                    UserResetToken.expires_at > datetime.now(),
                )
                .order_by(UserResetToken.id.desc())
                .first()
            )

    if not rec or not user:
        raise HTTPException(
            status_code=400,
            detail="Token atau kode OTP reset tidak valid / sudah kadaluarsa.",
        )

    purpose = rec.purpose or "reset_email"
    email_clean = (req.email or "").strip().lower()
    new_pw = (req.new_password or "").strip()
    old_username = user.username

    if purpose == "reset_password":
        validate_password_policy(new_pw)
        user.password = hash_password(new_pw)
        if email_clean:
            if "@" not in email_clean or "." not in email_clean.split("@")[-1]:
                raise HTTPException(status_code=400, detail="Format email tidak valid.")
            clash = (
                db.query(User)
                .filter(
                    User.id != user.id,
                    or_(
                        func.lower(func.coalesce(User.email, "")) == email_clean,
                        func.lower(User.username) == email_clean,
                    ),
                )
                .first()
            )
            if clash:
                raise HTTPException(status_code=400, detail="Email tersebut sudah digunakan akun lain.")
            user.email = email_clean
            if req.use_email_as_username:
                user.username = email_clean
    else:
        if "@" not in email_clean or "." not in email_clean.split("@")[-1]:
            raise HTTPException(status_code=400, detail="Format email baru tidak valid.")
        clash = (
            db.query(User)
            .filter(
                User.id != user.id,
                or_(
                    func.lower(func.coalesce(User.email, "")) == email_clean,
                    func.lower(User.username) == email_clean,
                ),
            )
            .first()
        )
        if clash:
            raise HTTPException(status_code=400, detail="Email tersebut sudah digunakan akun lain.")
        user.email = email_clean
        if req.use_email_as_username:
            user.username = email_clean
        if new_pw:
            validate_password_policy(new_pw)
            user.password = hash_password(new_pw)

    rec.used = True
    db.commit()

    log_activity(
        db,
        user,
        "Auth",
        "Reset Password" if purpose == "reset_password" else "Reset Email/Akun",
        f"User '{old_username}' melakukan {purpose} -> '{user.username}' (email: {user.email or '-'})",
    )
    msg = (
        "Password berhasil diperbarui. Silakan login."
        if purpose == "reset_password"
        else "Email (Username Login) berhasil diperbarui. Silakan login."
    )
    return {
        "message": msg,
        "username": user.username,
        "nama_lengkap": user.nama_lengkap or "",
        "email": user.email or "",
        "purpose": purpose,
    }
