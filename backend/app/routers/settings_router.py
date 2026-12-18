import time
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db, DB_PATH, DATA_DIR
from ..models import User, Setting, MenuAccess
from ..auth import get_current_user, require_admin, hash_password

router = APIRouter(prefix="/api", tags=["Settings & Users"])


class SettingUpdate(BaseModel):
    nama_organisasi: Optional[str] = None
    alamat: Optional[str] = None
    website: Optional[str] = None
    link_cek: Optional[str] = None
    ketua: Optional[str] = None
    bendahara: Optional[str] = None
    api_fonnte: Optional[str] = None
    api_url: Optional[str] = None
    wa_status: Optional[str] = None
    biaya_iuran_bulanan: Optional[int] = None
    auto_backup: Optional[bool] = None
    no_hp_admin: Optional[str] = None


class UserCreate(BaseModel):
    username: str
    password: str
    role: str = "kolektor"
    no_hp: Optional[str] = ""


class UserUpdate(BaseModel):
    username: Optional[str] = None
    password: Optional[str] = None
    role: Optional[str] = None
    no_hp: Optional[str] = None


class MenuAccessToggle(BaseModel):
    id: int
    is_visible: bool


@router.get("/settings/public")
def get_public_settings(db: Session = Depends(get_db)):
    s = db.query(Setting).filter(Setting.id == 1).first()
    if not s:
        return {
            "nama_organisasi": "RKM & IURAN RT.06",
            "alamat": "",
            "biaya_iuran_bulanan": 10000,
            "wa_status": "off",
            "logo": "logo_1768532541.png",
        }
    return {
        "nama_organisasi": s.nama_organisasi or "RKM & IURAN RT.06",
        "alamat": s.alamat or "",
        "biaya_iuran_bulanan": int(s.biaya_iuran_bulanan or 10000),
        "wa_status": s.wa_status or "off",
        "logo": s.logo or "logo_1768532541.png",
    }


@router.get("/settings")
def get_settings(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = db.query(Setting).filter(Setting.id == 1).first()
    if not s:
        s = Setting(id=1)
        db.add(s)
        db.commit()
        db.refresh(s)
    return {
        "nama_organisasi": s.nama_organisasi or "",
        "alamat": s.alamat or "",
        "website": s.website or "",
        "link_cek": s.link_cek or "",
        "ketua": s.ketua or "",
        "bendahara": s.bendahara or "",
        "api_fonnte": s.api_fonnte or "" if user.role == "admin" else "",
        "api_url": s.api_url or "https://api.fonnte.com/send",
        "wa_status": s.wa_status or "off",
        "biaya_iuran_bulanan": int(s.biaya_iuran_bulanan or 10000),
        "logo": s.logo or "logo_1768532541.png",
        "auto_backup": bool(s.auto_backup),
        "no_hp_admin": s.no_hp_admin or "",
    }


@router.put("/settings")
def update_settings(req: SettingUpdate, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = db.query(Setting).filter(Setting.id == 1).first()
    if not s:
        s = Setting(id=1)
        db.add(s)
    for field, value in req.model_dump(exclude_none=True).items():
        setattr(s, field, value)
    db.commit()
    return {"message": "Pengaturan berhasil disimpan."}


@router.post("/settings/toggle-wa")
def toggle_wa(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = db.query(Setting).filter(Setting.id == 1).first()
    if not s:
        s = Setting(id=1, wa_status="on")
        db.add(s)
    else:
        s.wa_status = "off" if s.wa_status == "on" else "on"
    db.commit()
    return {"wa_status": s.wa_status}


@router.post("/settings/logo")
async def upload_logo(
    file: UploadFile = File(...),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        raise HTTPException(status_code=400, detail="Format logo harus PNG, JPG, JPEG, WEBP, atau GIF.")

    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Ukuran file logo maksimal 5 MB.")

    uploads_dir = DATA_DIR / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    filename = f"logo_{int(time.time())}{ext}"
    (uploads_dir / filename).write_bytes(content)

    s = db.query(Setting).filter(Setting.id == 1).first()
    if not s:
        s = Setting(id=1, logo=filename)
        db.add(s)
    else:
        s.logo = filename
    db.commit()

    return {"logo": filename, "url": f"/uploads/{filename}", "message": "Logo berhasil diperbarui."}


@router.get("/settings/menu-access")
def list_menu_access(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(MenuAccess).order_by(MenuAccess.role_name.asc(), MenuAccess.menu_label.asc()).all()
    return [
        {
            "id": r.id,
            "menu_name": r.menu_name,
            "menu_label": r.menu_label,
            "role_name": r.role_name,
            "is_visible": bool(r.is_visible),
        }
        for r in rows
    ]


@router.put("/settings/menu-access")
def update_menu_access(
    items: list[MenuAccessToggle],
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    for item in items:
        row = db.query(MenuAccess).filter(MenuAccess.id == item.id).first()
        if row:
            row.is_visible = item.is_visible
    db.commit()
    return {"message": "Hak akses menu berhasil diperbarui."}


@router.get("/settings/backup-db")
def download_backup_db(user: User = Depends(require_admin)):
    if not DB_PATH.exists():
        raise HTTPException(status_code=404, detail="File database belum tersedia.")
    return FileResponse(
        path=str(DB_PATH),
        filename="rt06_backup.db",
        media_type="application/octet-stream",
    )


# --- USERS CRUD ---

@router.get("/users")
def list_users(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(User).order_by(User.id.asc()).all()
    return [
        {"id": u.id, "username": u.username, "role": u.role, "no_hp": u.no_hp or ""}
        for u in rows
    ]


@router.post("/users")
def create_user(req: UserCreate, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if db.query(User).filter(User.username == req.username.strip()).first():
        raise HTTPException(status_code=400, detail="Username sudah digunakan.")
    u = User(
        username=req.username.strip(),
        password=hash_password(req.password),
        role=req.role if req.role in ("admin", "bendahara", "ketua", "kolektor") else "kolektor",
        no_hp=(req.no_hp or "").strip(),
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return {"id": u.id, "username": u.username, "role": u.role, "no_hp": u.no_hp}


@router.put("/users/{user_id}")
def update_user(user_id: int, req: UserUpdate, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User tidak ditemukan.")
    if req.username is not None:
        u.username = req.username.strip()
    if req.password:
        u.password = hash_password(req.password)
    if req.role in ("admin", "bendahara", "ketua", "kolektor"):
        u.role = req.role
    if req.no_hp is not None:
        u.no_hp = req.no_hp.strip()
    db.commit()
    return {"message": "User berhasil diperbarui."}


@router.delete("/users/{user_id}")
def delete_user(user_id: int, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if user_id == user.id:
        raise HTTPException(status_code=400, detail="Tidak bisa menghapus akun sendiri.")
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User tidak ditemukan.")
    db.delete(u)
    db.commit()
    return {"message": "User berhasil dihapus."}
