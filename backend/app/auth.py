import os
import re
from datetime import datetime, timedelta, timezone
from typing import Optional
import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from .database import get_db
from .models import User, MenuAccess, UserSession, Setting

SECRET_KEY = os.getenv("JWT_SECRET", "rt06-rkm-super-secret-key-change-in-prod-2026")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = int(os.getenv("JWT_EXPIRE_HOURS", "720"))  # 30 days for mobile APK convenience

security = HTTPBearer(auto_error=False)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    if not hashed_password:
        return False
    # PHP password_hash uses $2y$, Python bcrypt expects $2b$
    normalized = hashed_password
    if normalized.startswith("$2y$"):
        normalized = "$2b$" + normalized[4:]
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), normalized.encode("utf-8"))
    except Exception:
        return plain_password == hashed_password


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def validate_password_policy(password: str) -> None:
    pw = password or ""
    if (
        len(pw) < 6
        or not re.search(r"[a-z]", pw)
        or not re.search(r"[A-Z]", pw)
        or not re.search(r"[0-9]", pw)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password minimal 6 karakter dan harus terdiri dari huruf kecil, huruf kapital, dan angka.",
        )


def create_access_token(user: User, jti: Optional[str] = None) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "username": user.username,
        "role": user.role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS)).timestamp()),
    }
    if jti:
        payload["jti"] = jti
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db),
) -> User:
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sesi tidak ditemukan. Silakan login kembali.",
        )
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = int(payload.get("sub", 0))
        jti = payload.get("jti")
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sesi telah berakhir. Silakan login ulang.")
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token tidak valid.")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User tidak ditemukan.")

    setattr(user, "_session_jti", jti or "")
    if jti:
        sess = db.query(UserSession).filter(UserSession.jti == jti).first()
        if sess:
            if not sess.is_active:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Sesi telah berakhir otomatis. Silakan login kembali.",
                )
            now_local = datetime.now()
            if not sess.last_seen_at or (now_local - sess.last_seen_at).total_seconds() >= 30:
                sess.last_seen_at = now_local
                db.commit()
    return user


def get_user_menus(user: User, db: Session) -> list[str]:
    all_menus = [
        "warga", "pembayaran", "kas", "kas_yasin",
        "laporan_warga", "daftar_bayar", "daftar_bayar_personal",
        "share_laporan", "share_rekap", "laporan_detail", "laporan_keuangan",
        "tunggakan", "cetak_kartu", "log_transaksi",
        "backup", "hak_akses", "reset", "users", "settings",
    ]
    if user.role == "admin":
        return all_menus
    rows = db.query(MenuAccess).filter(
        MenuAccess.role_name == user.role,
        MenuAccess.is_visible == True,  # noqa: E712
    ).all()
    return [r.menu_name for r in rows]


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Hanya Admin yang dapat mengakses fitur ini.")
    return user
