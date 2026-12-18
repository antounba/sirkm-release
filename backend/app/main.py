from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from sqlalchemy import text

from .database import Base, engine, DATA_DIR, SessionLocal
from .models import User, Setting
from .auth import hash_password
from .routers import (
    auth_router,
    dashboard_router,
    warga_router,
    pembayaran_router,
    kas_router,
    laporan_router,
    settings_router,
    system_router,
)

# Pastikan semua tabel terbentuk otomatis
Base.metadata.create_all(bind=engine)


def _ensure_schema_migrations():
    with engine.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()}
        if "email" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN email VARCHAR(120) DEFAULT ''"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_users_email ON users (email)"))
        if "nama_lengkap" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN nama_lengkap VARCHAR(120) DEFAULT ''"))
        conn.execute(
            text(
                "UPDATE users SET nama_lengkap = username "
                "WHERE (nama_lengkap IS NULL OR trim(nama_lengkap) = '') AND instr(username, '@') = 0"
            )
        )
        conn.execute(
            text(
                "UPDATE settings "
                "SET website = replace(website, 'rt06.arscomcopy.com', 'sirkm.arscomcopy.com'), "
                "link_cek = replace(link_cek, 'rt06.arscomcopy.com', 'sirkm.arscomcopy.com') "
                "WHERE website LIKE '%rt06.arscomcopy.com%' OR link_cek LIKE '%rt06.arscomcopy.com%'"
            )
        )


_ensure_schema_migrations()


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

app = FastAPI(
    title="SI RKM & Iuran RT.06 API",
    version="2.2.0",
    description="API Python (FastAPI + SQLite) untuk Web & Android APK RT.06",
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


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "SI RKM & Iuran RT.06", "version": "2.2.0"}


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
