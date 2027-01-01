import json
import re
import secrets
import sqlite3
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, File, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..database import get_db, DB_PATH, DATA_DIR, engine, SessionLocal
from ..models import User, Setting, MenuAccess, ActivityLog, UserResetToken
from ..auth import get_current_user, require_admin, hash_password, validate_password_policy
from ..activity import log_activity
from ..sql_restore import build_sqlite_from_mysql_dump, ensure_schema_migrations
from ..wa_service import (
    normalize_phone, send_wa_reset_account, send_wa,
    fetch_wa_gateway_qr, disconnect_wa_gateway, send_wa_backup_event,
)
from .auth_router import get_reset_base_url

router = APIRouter(prefix="/api", tags=["Settings & Users"])


DEFAULT_WA_CUSTOM_PRESETS = [
    {
        "id": "waig-arscom",
        "name": "WA AI Gateway (waig.arscomcopy.com)",
        "url": "https://waig.arscomcopy.com",
        "send_path": "/api/v1/send",
        "qr_path": "/status",
        "token": "",
        "session": "",
    },
    {
        "id": "wagw-arscom",
        "name": "WA-GW (wagw.arscomcopy.com)",
        "url": "https://wagw.arscomcopy.com",
        "send_path": "/send",
        "qr_path": "/status",
        "token": "",
        "session": "",
    },
    {
        "id": "wagw-stb-lokal",
        "name": "WA-GW Lokal STB (192.168.88.10:5250)",
        "url": "http://192.168.88.10:5250",
        "send_path": "/send",
        "qr_path": "/status",
        "token": "",
        "session": "",
    },
]


def _load_wa_presets(raw_json: Optional[str]) -> list[dict]:
    if raw_json is not None and raw_json.strip() != "":
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass
    return [dict(p) for p in DEFAULT_WA_CUSTOM_PRESETS]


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
    wa_gateway_mode: Optional[str] = None
    wa_custom_url: Optional[str] = None
    wa_custom_send_path: Optional[str] = None
    wa_custom_qr_path: Optional[str] = None
    wa_custom_token: Optional[str] = None
    wa_custom_session: Optional[str] = None
    wa_custom_presets: Optional[list[dict]] = None
    wa_notif_login: Optional[bool] = None
    wa_notif_logout: Optional[bool] = None
    wa_notif_roles: Optional[str] = None
    wa_notif_autobackup: Optional[bool] = None
    wa_notif_backup: Optional[bool] = None
    wa_notif_restore: Optional[bool] = None
    wa_notif_bayar: Optional[bool] = None
    biaya_iuran_bulanan: Optional[int] = None
    struk_tampil_logo: Optional[bool] = None
    auto_backup: Optional[bool] = None
    auto_logout_minutes: Optional[int] = None
    no_hp_admin: Optional[str] = None
    telegram_bot_enabled: Optional[bool] = None
    telegram_bot_token: Optional[str] = None
    wa_bot_enabled: Optional[bool] = None
    wa_bot_secret: Optional[str] = None
    wa_bot_allow_group: Optional[bool] = None


class UserCreate(BaseModel):
    nama_lengkap: Optional[str] = ""
    email: Optional[str] = ""
    username: Optional[str] = ""
    password: str
    role: str = "kolektor"
    no_hp: Optional[str] = ""


class UserUpdate(BaseModel):
    nama_lengkap: Optional[str] = None
    email: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    role: Optional[str] = None
    no_hp: Optional[str] = None


class MenuAccessToggle(BaseModel):
    id: int
    is_visible: bool


class WaTestRequest(BaseModel):
    no_hp: str
    message: Optional[str] = ""


class WaStatusCheckRequest(BaseModel):
    wa_gateway_mode: Optional[str] = None
    api_fonnte: Optional[str] = None
    wa_custom_url: Optional[str] = None
    wa_custom_qr_path: Optional[str] = None
    wa_custom_token: Optional[str] = None
    wa_custom_session: Optional[str] = None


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
            "struk_tampil_logo": True,
        }
    return {
        "nama_organisasi": s.nama_organisasi or "RKM & IURAN RT.06",
        "alamat": s.alamat or "",
        "biaya_iuran_bulanan": int(s.biaya_iuran_bulanan or 10000),
        "wa_status": s.wa_status or "off",
        "logo": s.logo or "logo_1768532541.png",
        "struk_tampil_logo": True if s.struk_tampil_logo is None else bool(s.struk_tampil_logo),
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
        "wa_gateway_mode": s.wa_gateway_mode or "fonnte",
        "wa_custom_url": s.wa_custom_url or "" if user.role == "admin" else "",
        "wa_custom_send_path": s.wa_custom_send_path or "/send",
        "wa_custom_qr_path": s.wa_custom_qr_path or "/status",
        "wa_custom_token": s.wa_custom_token or "" if user.role == "admin" else "",
        "wa_custom_session": s.wa_custom_session or "" if user.role == "admin" else "",
        "wa_custom_presets": _load_wa_presets(s.wa_custom_presets) if user.role == "admin" else [],
        "wa_notif_login": bool(s.wa_notif_login),
        "wa_notif_logout": bool(s.wa_notif_logout),
        "wa_notif_roles": s.wa_notif_roles if s.wa_notif_roles is not None else "admin,bendahara,ketua,kolektor",
        "wa_notif_autobackup": bool(s.wa_notif_autobackup),
        "wa_notif_backup": bool(s.wa_notif_backup),
        "wa_notif_restore": bool(s.wa_notif_restore),
        "wa_notif_bayar": bool(s.wa_notif_bayar),
        "biaya_iuran_bulanan": int(s.biaya_iuran_bulanan or 10000),
        "logo": s.logo or "logo_1768532541.png",
        "struk_tampil_logo": True if s.struk_tampil_logo is None else bool(s.struk_tampil_logo),
        "auto_backup": bool(s.auto_backup),
        "auto_logout_minutes": int(s.auto_logout_minutes or 10),
        "no_hp_admin": s.no_hp_admin or "",
        "telegram_bot_enabled": bool(s.telegram_bot_enabled),
        "telegram_bot_token": (s.telegram_bot_token or "") if user.role == "admin" else "",
        "wa_bot_enabled": bool(s.wa_bot_enabled),
        "wa_bot_secret": (s.wa_bot_secret or "") if user.role == "admin" else "",
        "wa_bot_allow_group": bool(s.wa_bot_allow_group),
    }


@router.put("/settings")
def update_settings(req: SettingUpdate, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = db.query(Setting).filter(Setting.id == 1).first()
    if not s:
        s = Setting(id=1)
        db.add(s)
    for field, value in req.model_dump(exclude_none=True).items():
        if field == "auto_logout_minutes":
            value = max(1, min(1440, int(value)))
        elif field == "wa_custom_presets":
            cleaned = []
            for idx, item in enumerate(value or []):
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                url = str(item.get("url") or "").strip()
                if not name or not url:
                    continue
                cleaned.append({
                    "id": str(item.get("id") or f"preset-{idx}-{int(time.time())}").strip()[:64],
                    "name": name[:80],
                    "url": url[:255],
                    "send_path": str(item.get("send_path") or "/api/v1/send").strip()[:120],
                    "qr_path": str(item.get("qr_path") or "/status").strip()[:120],
                    "token": str(item.get("token") or "").strip()[:150],
                    "session": str(item.get("session") or "").strip()[:80],
                })
            value = json.dumps(cleaned, ensure_ascii=False)
        setattr(s, field, value)
    db.commit()
    log_activity(db, user, "Pengaturan", "Simpan Pengaturan", f"Memperbarui pengaturan organisasi '{s.nama_organisasi}'")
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
    log_activity(db, user, "Pengaturan", "Toggle WA", f"Status WhatsApp Gateway diubah ke {s.wa_status.upper()}")
    return {"wa_status": s.wa_status}


@router.get("/settings/wa-gateway/qr")
async def get_wa_gateway_qr(
    fresh: bool = Query(False),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    s = db.query(Setting).filter(Setting.id == 1).first()
    return await fetch_wa_gateway_qr(s, fresh=fresh)


@router.post("/settings/wa-gateway/check-status")
async def check_wa_gateway_status_live(
    req: WaStatusCheckRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    s = db.query(Setting).filter(Setting.id == 1).first()
    probe = SimpleNamespace(
        wa_gateway_mode=req.wa_gateway_mode if req.wa_gateway_mode is not None else (s.wa_gateway_mode if s else "fonnte"),
        api_fonnte=req.api_fonnte if req.api_fonnte is not None else (s.api_fonnte if s else ""),
        wa_custom_url=req.wa_custom_url if req.wa_custom_url is not None else (s.wa_custom_url if s else ""),
        wa_custom_qr_path=req.wa_custom_qr_path if req.wa_custom_qr_path is not None else (s.wa_custom_qr_path if s else "/status"),
        wa_custom_token=req.wa_custom_token if req.wa_custom_token is not None else (s.wa_custom_token if s else ""),
        wa_custom_session=req.wa_custom_session if req.wa_custom_session is not None else (s.wa_custom_session if s else ""),
    )
    return await fetch_wa_gateway_qr(probe, fresh=False)


@router.post("/settings/wa-gateway/disconnect")
async def disconnect_wa_gateway_api(
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    s = db.query(Setting).filter(Setting.id == 1).first()
    res = await disconnect_wa_gateway(s)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("message") or "Gagal memutuskan WA.")
    log_activity(db, user, "Pengaturan", "Disconnect WA Gateway", "Memutuskan sesi WhatsApp pada server gateway")
    return res


@router.post("/settings/wa-gateway/test")
async def test_wa_gateway(
    req: WaTestRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    phone = normalize_phone(req.no_hp)
    if len(phone) < 10:
        raise HTTPException(status_code=400, detail="Nomor HP tujuan tidak valid.")
    s = db.query(Setting).filter(Setting.id == 1).first()
    org = (s.nama_organisasi if s and s.nama_organisasi else "RKM & IURAN RT.06")
    mode = (s.wa_gateway_mode if s and s.wa_gateway_mode else "fonnte").upper()
    msg = (req.message or "").strip() or (
        f"✅ *TES KONEKSI WHATSAPP GATEWAY*\n"
        f"*{org}*\n"
        f"Mode Gateway: *{mode}*\n"
        f"Waktu: {datetime.now().strftime('%d-%m-%Y %H:%M')}\n"
        f"Pesan uji berhasil dikirim dari sistem SI RKM."
    )
    res = await send_wa(phone, msg, db)
    if not res.get("status"):
        raise HTTPException(status_code=400, detail=res.get("reason") or "Gagal mengirim pesan tes WA.")
    log_activity(db, user, "Pengaturan", "Tes WA Gateway", f"Mengirim pesan tes WA ({mode}) ke {phone}")
    return {"status": True, "message": f"Pesan tes berhasil dikirim ke {phone} ({mode}).", "detail": res}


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
    log_activity(db, user, "Pengaturan", "Upload Logo", f"Mengunggah logo baru '{filename}'")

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
    log_activity(db, user, "Pengaturan", "Hak Akses Menu", f"Memperbarui {len(items)} aturan hak akses menu")
    return {"message": "Hak akses menu berhasil diperbarui."}


BACKUPS_DIR = DATA_DIR / "backups"


def _sqlite_online_backup(src_path: Path, dst_path: Path) -> None:
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(str(src_path), timeout=30.0)
    dst = sqlite3.connect(str(dst_path), timeout=30.0)
    try:
        src.backup(dst)
        dst.commit()
        try:
            dst.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except sqlite3.Error:
            pass
    finally:
        dst.close()
        src.close()


MAX_SERVER_BACKUPS = 10


def _prune_backups(max_files: int = MAX_SERVER_BACKUPS) -> None:
    """Pertahankan maksimal 10 file backup terbaru di folder server; hapus file paling lama."""
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(
        (p for p in BACKUPS_DIR.glob("*.db") if not p.name.startswith(".")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in files[max_files:]:
        old.unlink(missing_ok=True)


def _safe_backup_path(filename: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.db", filename):
        raise HTTPException(status_code=400, detail="Nama file backup tidak valid.")
    target = (BACKUPS_DIR / filename).resolve()
    if target.parent != BACKUPS_DIR.resolve():
        raise HTTPException(status_code=400, detail="Path backup tidak valid.")
    return target


def _restore_sqlite_from_file(backup_file: Path) -> str:
    if not backup_file.is_file():
        raise HTTPException(status_code=404, detail="File backup tidak ditemukan.")
    header = backup_file.read_bytes()[:16]
    if not header.startswith(b"SQLite format 3\x00"):
        raise HTTPException(status_code=400, detail="File bukan database SQLite (.db) yang valid.")

    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    pre_name = f"pre-restore-{stamp}.db"
    pre_path = BACKUPS_DIR / pre_name
    if pre_path.exists() or pre_path.resolve() == backup_file.resolve():
        seq = 1
        while (BACKUPS_DIR / f"pre-restore-{stamp}_{seq}.db").exists() or (BACKUPS_DIR / f"pre-restore-{stamp}_{seq}.db").resolve() == backup_file.resolve():
            seq += 1
        pre_name = f"pre-restore-{stamp}_{seq}.db"
        pre_path = BACKUPS_DIR / pre_name
    if DB_PATH.is_file():
        _sqlite_online_backup(DB_PATH, pre_path)

    engine.dispose()
    for suffix in ("-wal", "-shm"):
        try:
            Path(str(DB_PATH) + suffix).unlink(missing_ok=True)
        except OSError:
            pass
    _sqlite_online_backup(backup_file, DB_PATH)
    ensure_schema_migrations(engine)
    _prune_backups()
    return pre_name


@router.get("/settings/backup-db")
def download_backup_db(user: User = Depends(require_admin)):
    if not DB_PATH.exists():
        raise HTTPException(status_code=404, detail="File database belum tersedia.")
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    snap = BACKUPS_DIR / ".download_snap.db"
    _sqlite_online_backup(DB_PATH, snap)
    return FileResponse(
        path=str(snap),
        filename=f"sirkm_backup_{datetime.now().strftime('%Y-%m-%d_%H-%M')}.db",
        media_type="application/octet-stream",
    )


async def _bg_send_backup_wa(
    event_type: str,
    filename: str,
    size_bytes: int,
    actor: str,
    detail: str = "",
) -> None:
    db = SessionLocal()
    try:
        await send_wa_backup_event(event_type, filename, size_bytes, actor, db, detail=detail)
    except Exception:
        pass
    finally:
        db.close()


@router.get("/settings/backups")
def list_server_backups(
    background_tasks: BackgroundTasks,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    s = db.query(Setting).filter(Setting.id == 1).first()
    today = date.today()
    if s and s.auto_backup and s.terakhir_backup != today and DB_PATH.is_file():
        auto_name = f"auto-backup-sirkm-{today.isoformat()}.db"
        auto_dst = BACKUPS_DIR / auto_name
        _sqlite_online_backup(DB_PATH, auto_dst)
        s.terakhir_backup = today
        db.commit()
        background_tasks.add_task(
            _bg_send_backup_wa,
            "autobackup",
            auto_name,
            auto_dst.stat().st_size if auto_dst.is_file() else 0,
            "Sistem (Auto-Backup)",
            "Backup harian otomatis berhasil disimpan di server.",
        )
    _prune_backups()

    items = []
    for p in sorted(BACKUPS_DIR.glob("*.db"), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.name.startswith("."):
            continue
        st = p.stat()
        if p.name.startswith("auto-backup-"):
            cat = "Auto"
        elif p.name.startswith("pre-restore-"):
            cat = "Pre-Restore"
        else:
            cat = "Manual"
        items.append({
            "filename": p.name,
            "size": st.st_size,
            "created_at": datetime.fromtimestamp(st.st_mtime).isoformat(),
            "category": cat,
        })

    return {
        "auto_backup": bool(s.auto_backup) if s else True,
        "terakhir_backup": s.terakhir_backup.isoformat() if (s and s.terakhir_backup) else "",
        "items": items,
    }


@router.post("/settings/backups/toggle-auto")
def toggle_auto_backup(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = db.query(Setting).filter(Setting.id == 1).first()
    if not s:
        s = Setting(id=1, auto_backup=True)
        db.add(s)
    else:
        s.auto_backup = not bool(s.auto_backup)
    db.commit()
    log_activity(db, user, "Backup", "Toggle Auto-Backup", f"Auto-Backup harian {'ON' if s.auto_backup else 'OFF'}")
    return {"auto_backup": bool(s.auto_backup)}


@router.post("/settings/backups/create")
def create_server_backup(
    background_tasks: BackgroundTasks,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not DB_PATH.exists():
        raise HTTPException(status_code=404, detail="Database belum tersedia.")
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"backup-sirkm-{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.db"
    dst = BACKUPS_DIR / filename
    _sqlite_online_backup(DB_PATH, dst)
    size_bytes = dst.stat().st_size
    _prune_backups()
    s = db.query(Setting).filter(Setting.id == 1).first()
    if s:
        s.terakhir_backup = date.today()
        db.commit()
    log_activity(db, user, "Backup", "Backup Server", f"Menyimpan backup manual '{filename}'")
    background_tasks.add_task(
        _bg_send_backup_wa,
        "backup",
        filename,
        size_bytes,
        user.nama_lengkap or user.username,
        "Backup manual disimpan ke server.",
    )
    return {
        "filename": filename,
        "size": size_bytes,
        "message": f"Backup '{filename}' berhasil disimpan di server.",
    }


@router.get("/settings/backups/download/{filename}")
def download_specific_backup(filename: str, user: User = Depends(require_admin)):
    path = _safe_backup_path(filename)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File backup tidak ditemukan.")
    return FileResponse(path=str(path), filename=filename, media_type="application/octet-stream")


@router.delete("/settings/backups/{filename}")
def delete_server_backup(filename: str, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    path = _safe_backup_path(filename)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File backup tidak ditemukan.")
    path.unlink(missing_ok=True)
    log_activity(db, user, "Backup", "Hapus Backup", f"Menghapus arsip '{filename}'")
    return {"message": f"Backup '{filename}' dihapus."}


@router.post("/settings/backups/restore/{filename}")
def restore_from_server_backup(
    filename: str,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    path = _safe_backup_path(filename)
    size_bytes = path.stat().st_size if path.is_file() else 0
    actor_name = user.nama_lengkap or user.username
    actor = SimpleNamespace(id=user.id, username=user.username, role=user.role)
    db.close()
    pre_name = _restore_sqlite_from_file(path)
    log_db = SessionLocal()
    try:
        log_activity(log_db, actor, "Backup", "Restore Server", f"Restore database dari '{filename}' (pengaman: {pre_name})")
    finally:
        log_db.close()
    background_tasks.add_task(
        _bg_send_backup_wa,
        "restore",
        filename,
        size_bytes,
        actor_name,
        f"Restore dari arsip server (pengaman: {pre_name})",
    )
    return {
        "message": f"Database berhasil direstore dari '{filename}'. Backup pengaman '{pre_name}' telah dibuat.",
        "pre_restore_backup": pre_name,
    }


@router.post("/settings/backups/restore-upload")
async def restore_from_uploaded_backup(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    content = await file.read()
    if len(content) < 20:
        raise HTTPException(status_code=400, detail="File backup kosong atau tidak valid.")

    filename = file.filename or "upload"
    actor_name = user.nama_lengkap or user.username
    actor = SimpleNamespace(id=user.id, username=user.username, role=user.role)
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    tmp_db = BACKUPS_DIR / f".upload_restore_{int(time.time() * 1000)}.db"
    imported: dict[str, int] | None = None

    try:
        if len(content) >= 100 and content[:16].startswith(b"SQLite format 3\x00"):
            tmp_db.write_bytes(content)
            db.close()
            pre_name = _restore_sqlite_from_file(tmp_db)
        else:
            sql_text = content.decode("utf-8", errors="replace")
            is_sql_ext = filename.lower().endswith(".sql")
            has_sql_keywords = bool(
                re.search(r"\b(INSERT(?:\s+IGNORE)?|REPLACE)\s+INTO\b", sql_text, re.IGNORECASE)
                or re.search(r"\bCREATE\s+TABLE\b", sql_text, re.IGNORECASE)
            )
            if not (is_sql_ext or has_sql_keywords):
                raise HTTPException(
                    status_code=400,
                    detail="File harus berupa backup SQLite (.db) atau dump SQL lama (.sql) yang valid.",
                )
            try:
                imported = build_sqlite_from_mysql_dump(sql_text, tmp_db)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Gagal memproses file SQL: {exc}")

            db.close()
            pre_name = _restore_sqlite_from_file(tmp_db)
    finally:
        tmp_db.unlink(missing_ok=True)

    summary = ""
    if imported:
        summary = ", ".join(f"{k}: {v}" for k, v in imported.items())
        detail_msg = f"Restore SQL '{filename}' ({summary}) (pengaman: {pre_name})"
        response_msg = (
            f"Database berhasil direstore dari file SQL ({summary}). "
            f"Backup pengaman '{pre_name}' telah dibuat."
        )
    else:
        detail_msg = f"Restore database dari file '{filename}' (pengaman: {pre_name})"
        response_msg = f"Database berhasil direstore dari file upload. Backup pengaman '{pre_name}' telah dibuat."

    log_db = SessionLocal()
    try:
        log_activity(log_db, actor, "Backup", "Restore Upload", detail_msg)
    finally:
        log_db.close()

    background_tasks.add_task(
        _bg_send_backup_wa,
        "restore",
        filename,
        len(content),
        actor_name,
        detail_msg,
    )

    res = {
        "message": response_msg,
        "pre_restore_backup": pre_name,
    }
    if imported is not None:
        res["imported"] = imported
    return res


# --- USERS CRUD ---

def _ensure_unique_user_phone(db: Session, raw_no_hp: str, exclude_user_id: int | None = None) -> str:
    raw = (raw_no_hp or "").strip()
    if not raw:
        return ""
    norm = normalize_phone(raw)
    if not norm:
        return ""
    q = db.query(User)
    if exclude_user_id is not None:
        q = q.filter(User.id != exclude_user_id)
    for other in q.all():
        if normalize_phone(other.no_hp or "") == norm:
            label = other.nama_lengkap or other.username
            raise HTTPException(
                status_code=400,
                detail=f"Nomor HP sudah digunakan oleh akun lain ({label}).",
            )
    return raw


@router.get("/users")
def list_users(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(User).order_by(User.id.asc()).all()
    return [
        {
            "id": u.id,
            "username": u.username,
            "nama_lengkap": u.nama_lengkap or "",
            "email": u.email or "",
            "role": u.role,
            "no_hp": u.no_hp or "",
        }
        for u in rows
    ]


@router.post("/users")
def create_user(req: UserCreate, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    email_clean = (req.email or "").strip().lower()
    if email_clean and ("@" not in email_clean or "." not in email_clean.split("@")[-1]):
        raise HTTPException(status_code=400, detail="Format email tidak valid.")
    # Email otomatis dijadikan username login
    uname = email_clean or (req.username or "").strip()
    if not uname:
        raise HTTPException(status_code=400, detail="Email (Username Login) wajib diisi.")
    if db.query(User).filter(func.lower(User.username) == uname.lower()).first():
        raise HTTPException(status_code=400, detail="Email / Username sudah digunakan.")
    if email_clean and db.query(User).filter(func.lower(func.coalesce(User.email, "")) == email_clean).first():
        raise HTTPException(status_code=400, detail="Email sudah digunakan.")

    nama_clean = (req.nama_lengkap or "").strip() or uname.split("@")[0]
    no_hp_clean = _ensure_unique_user_phone(db, req.no_hp or "")
    validate_password_policy(req.password)

    u = User(
        username=uname,
        nama_lengkap=nama_clean,
        email=email_clean,
        password=hash_password(req.password),
        role=req.role if req.role in ("admin", "bendahara", "ketua", "kolektor") else "kolektor",
        no_hp=no_hp_clean,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    log_activity(
        db,
        user,
        "User",
        "Tambah User",
        f"Menambahkan user '{u.nama_lengkap}' ({u.username}, {u.role}, hp: {u.no_hp or '-'})",
    )
    return {
        "id": u.id,
        "username": u.username,
        "nama_lengkap": u.nama_lengkap or "",
        "email": u.email or "",
        "role": u.role,
        "no_hp": u.no_hp or "",
    }


@router.put("/users/{user_id}")
def update_user(user_id: int, req: UserUpdate, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User tidak ditemukan.")
    if req.nama_lengkap is not None:
        u.nama_lengkap = req.nama_lengkap.strip()
    if req.email is not None:
        email_clean = req.email.strip().lower()
        if email_clean:
            if "@" not in email_clean or "." not in email_clean.split("@")[-1]:
                raise HTTPException(status_code=400, detail="Format email tidak valid.")
            clash_e = (
                db.query(User)
                .filter(
                    User.id != u.id,
                    or_(
                        func.lower(func.coalesce(User.email, "")) == email_clean,
                        func.lower(User.username) == email_clean,
                    ),
                )
                .first()
            )
            if clash_e:
                raise HTTPException(status_code=400, detail="Email sudah digunakan akun lain.")
            u.email = email_clean
            u.username = email_clean
        else:
            u.email = ""
    elif req.username is not None and req.username.strip():
        new_uname = req.username.strip()
        clash_u = (
            db.query(User)
            .filter(User.id != u.id, func.lower(User.username) == new_uname.lower())
            .first()
        )
        if clash_u:
            raise HTTPException(status_code=400, detail="Username sudah digunakan akun lain.")
        u.username = new_uname
    if req.password:
        validate_password_policy(req.password)
        u.password = hash_password(req.password)
    if req.role in ("admin", "bendahara", "ketua", "kolektor"):
        u.role = req.role
    if req.no_hp is not None:
        u.no_hp = _ensure_unique_user_phone(db, req.no_hp, exclude_user_id=u.id)
    db.commit()
    log_activity(
        db,
        user,
        "User",
        "Edit User",
        f"Memperbarui user '{u.nama_lengkap or u.username}' ({u.username}, {u.role}, hp: {u.no_hp or '-'})",
    )
    return {"message": "User berhasil diperbarui."}


@router.post("/users/{user_id}/send-reset-wa")
async def send_user_reset_wa(
    user_id: int,
    request: Request,
    platform: str = Query("web"),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User tidak ditemukan.")
    if not (target.no_hp or "").strip():
        raise HTTPException(status_code=400, detail="Nomor HP user belum diisi. Silakan isi nomor HP terlebih dahulu.")

    db.query(UserResetToken).filter(
        UserResetToken.user_id == target.id,
        UserResetToken.used == False,
    ).update({"used": True})

    import random
    valid_minutes = 5
    include_link = (platform or "web").strip().lower() != "apk"
    token = secrets.token_urlsafe(24)
    otp_code = f"{random.randint(100000, 999999)}"
    rec = UserResetToken(
        user_id=target.id,
        token=token,
        otp_code=otp_code,
        purpose="migrate_email",
        expires_at=datetime.now() + timedelta(minutes=valid_minutes),
        used=False,
    )
    db.add(rec)
    db.commit()

    setting = db.query(Setting).filter(Setting.id == 1).first()
    reset_link = f"{get_reset_base_url(setting, request)}/?reset_token={token}" if include_link else ""
    wa_res = await send_wa_reset_account(
        target.no_hp or "",
        target.username,
        reset_link,
        otp_code,
        "migrate_email",
        db,
        include_link=include_link,
        valid_minutes=valid_minutes,
    )
    wa_sent = bool(wa_res.get("status"))
    wa_reason = str(wa_res.get("reason") or "")

    log_activity(
        db,
        user,
        "User",
        "Kirim Reset WA",
        f"Membuat {'link reset & OTP' if include_link else 'OTP reset (APK)'} migrasi email untuk '{target.username}' (WA terkirim: {wa_sent})",
    )
    if include_link:
        msg = (
            f"Link reset & OTP berhasil dikirim via WhatsApp ke {target.no_hp}."
            if wa_sent
            else f"Link reset dibuat (WA gagal terkirim: {wa_reason or 'WA OFF'}). Salin link manual di bawah."
        )
    else:
        msg = (
            f"Kode OTP reset berhasil dikirim via WhatsApp ke {target.no_hp} (berlaku {valid_minutes} menit)."
            if wa_sent
            else f"Kode OTP dibuat (WA gagal terkirim: {wa_reason or 'WA OFF'}). Lihat kode OTP di bawah."
        )
    return {
        "message": msg,
        "wa_sent": wa_sent,
        "wa_reason": wa_reason,
        "reset_link": reset_link,
        "otp_code": otp_code,
        "valid_minutes": valid_minutes,
    }


@router.delete("/users/{user_id}")
def delete_user(user_id: int, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if user_id == user.id:
        raise HTTPException(status_code=400, detail="Tidak bisa menghapus akun sendiri.")
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User tidak ditemukan.")
    uname = u.username
    db.delete(u)
    db.commit()
    log_activity(db, user, "User", "Hapus User", f"Menghapus user '{uname}'")
    return {"message": "User berhasil dihapus."}


# --- ADMIN ACTIVITY LOGS ---

@router.get("/activity-logs")
def list_activity_logs(
    search: str = Query(""),
    module: str = Query("all"),
    limit: int = Query(150, ge=1, le=500),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = db.query(ActivityLog)
    if module and module != "all":
        q = q.filter(ActivityLog.module == module)
    if search.strip():
        s = f"%{search.strip()}%"
        q = q.filter(
            or_(
                ActivityLog.username.ilike(s),
                ActivityLog.action.ilike(s),
                ActivityLog.detail.ilike(s),
                ActivityLog.module.ilike(s),
            )
        )
    total = q.count()
    rows = q.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc()).limit(limit).all()
    mods = [
        r[0]
        for r in db.query(ActivityLog.module).distinct().order_by(ActivityLog.module.asc()).all()
        if r[0]
    ]
    return {
        "total": total,
        "modules": mods,
        "items": [
            {
                "id": r.id,
                "username": r.username,
                "role": r.role or "",
                "module": r.module,
                "action": r.action,
                "detail": r.detail or "",
                "created_at": r.created_at.isoformat() if r.created_at else "",
            }
            for r in rows
        ],
    }


@router.delete("/activity-logs")
def clear_activity_logs(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    db.query(ActivityLog).delete()
    db.commit()
    log_activity(db, user, "Sistem", "Bersihkan Log", "Admin membersihkan riwayat log aktivitas")
    return {"message": "Log aktivitas berhasil dibersihkan."}
