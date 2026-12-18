from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User, Setting
from ..auth import verify_password, hash_password, create_access_token, get_current_user, get_user_menus
from ..activity import log_activity

router = APIRouter(prefix="/api/auth", tags=["Auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


def _serialize_setting(s: Setting | None) -> dict:
    if not s:
        return {
            "nama_organisasi": "RKM & IURAN RT.06",
            "alamat": "",
            "website": "https://rt06.arscomcopy.com",
            "link_cek": "https://rt06.arscomcopy.com/cek",
            "ketua": "",
            "bendahara": "",
            "wa_status": "off",
            "biaya_iuran_bulanan": 10000,
            "logo": "logo_1768532541.png",
        }
    return {
        "nama_organisasi": s.nama_organisasi or "RKM & IURAN RT.06",
        "alamat": s.alamat or "",
        "website": s.website or "https://rt06.arscomcopy.com",
        "link_cek": s.link_cek or "https://rt06.arscomcopy.com/cek",
        "ketua": s.ketua or "",
        "bendahara": s.bendahara or "",
        "wa_status": s.wa_status or "off",
        "biaya_iuran_bulanan": int(s.biaya_iuran_bulanan or 10000),
        "logo": s.logo or "logo_1768532541.png",
    }


@router.post("/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == req.username.strip()).first()
    if not user or not verify_password(req.password, user.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Username atau password salah.",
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
    if len(req.new_password) < 4:
        raise HTTPException(status_code=400, detail="Password baru minimal 4 karakter.")
    user.password = hash_password(req.new_password)
    db.commit()
    log_activity(db, user, "Auth", "Ubah Password", f"User '{user.username}' mengubah password")
    return {"message": "Password berhasil diperbarui."}
