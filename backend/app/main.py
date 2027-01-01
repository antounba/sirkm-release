import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from .database import engine, DATA_DIR, SessionLocal
from .models import User, Setting, UserSession
from .auth import hash_password
from .activity import log_activity
from .wa_service import should_notify_auth_wa, send_wa_auth_event
from .sql_restore import ensure_schema_migrations
from .routers import (
    auth_router,
    dashboard_router,
    warga_router,
    pembayaran_router,
    kas_router,
    laporan_router,
    settings_router,
    system_router,
    bot_router,
)
from .bot_service import telegram_bot_loop

# Pastikan semua tabel terbentuk otomatis dan migrasi skema dijalankan
ensure_schema_migrations(engine)


def _seed_defaults_if_empty():
    db = SessionLocal()
    try:
        if db.query(User).count() == 0:
            db.add(User(username="admin", password=hash_password("admin123"), role="admin", no_hp=""))
        if db.query(Setting).filter(Setting.id == 1).count() == 0:
            db.add(Setting(id=1, nama_organisasi="RKM & IURAN RT.06", logo="logo_1768532541.png"))
        db.commit()
    finally:
        db.close()


_seed_defaults_if_empty()


async def _expire_idle_sessions_once() -> int:
    """Logout sesi idle langsung di backend & kirim notifikasi WA tanpa menunggu user membuka aplikasi."""
    db = SessionLocal()
    expired_count = 0
    try:
        setting = db.query(Setting).filter(Setting.id == 1).first()
        timeout_minutes = max(1, int(setting.auto_logout_minutes or 10)) if setting else 10
        cutoff = datetime.now() - timedelta(minutes=timeout_minutes)

        expired = (
            db.query(UserSession)
            .filter(
                UserSession.is_active == True,  # noqa: E712
                UserSession.last_seen_at <= cutoff,
            )
            .all()
        )
        if not expired:
            return 0

        reason = f"Logout otomatis (idle {timeout_minutes} menit)"
        to_notify: list[tuple[str, str, str]] = []
        now_local = datetime.now()

        for sess in expired:
            sess.is_active = False
            sess.logged_out_at = now_local
            sess.logout_reason = reason
            expired_count += 1
            u = db.query(User).filter(User.id == sess.user_id).first()
            if u:
                log_activity(db, u, "Auth", "Auto-Logout", f"User '{u.username}' ({u.role}) {reason}")
                if should_notify_auth_wa(setting, u.role, "logout") and (u.no_hp or "").strip():
                    to_notify.append((u.no_hp or "", u.nama_lengkap or u.username, u.role))

        db.commit()

        for no_hp, nama, role in to_notify:
            try:
                await send_wa_auth_event(no_hp, nama, role, "logout", db, reason=reason)
            except Exception:
                pass
    except Exception:
        db.rollback()
    finally:
        db.close()
    return expired_count


async def _idle_session_watcher() -> None:
    while True:
        try:
            await _expire_idle_sessions_once()
        except Exception:
            pass
        await asyncio.sleep(15)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    watcher = asyncio.create_task(_idle_session_watcher())
    tg_worker = asyncio.create_task(telegram_bot_loop())
    try:
        yield
    finally:
        watcher.cancel()
        tg_worker.cancel()
        for t in (watcher, tg_worker):
            try:
                await t
            except asyncio.CancelledError:
                pass


app = FastAPI(
    title="SI RKM & Iuran RT.06 API",
    version="2.4.2",
    description="API Python (FastAPI + SQLite) untuk Web & Android APK RT.06",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router.router)
app.include_router(dashboard_router.router)
app.include_router(warga_router.router)
app.include_router(pembayaran_router.router)
app.include_router(kas_router.router)
app.include_router(laporan_router.router)
app.include_router(settings_router.router)
app.include_router(system_router.router)
app.include_router(bot_router.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "SI RKM & Iuran RT.06", "version": "2.2.1"}


# Serve uploaded logo & media files from backend/data/uploads
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
UPLOADS_DIR = DATA_DIR / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")

# Serve built React frontend if available (single-server deployment!)
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
