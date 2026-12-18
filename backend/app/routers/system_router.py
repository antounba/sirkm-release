import subprocess
from pathlib import Path
import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..auth import get_current_user, require_admin
from ..database import get_db
from ..models import User
from ..activity import log_activity

router = APIRouter(prefix="/api/system", tags=["System Update"])

APP_VERSION = "2.0.0"
RELEASE_REPO_URL = "https://github.com/antounba/rt06-release.git"
RELEASE_COMMITS_API = "https://api.github.com/repos/antounba/rt06-release/commits/main"
APK_DOWNLOAD_URL = "https://github.com/antounba/rt06-release/raw/main/mobile%20apk/RKM_RT06_v2.0_BRImo.apk"
ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


def _run_git(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        timeout=30,
    )


def _get_local_commit() -> str:
    if not (ROOT_DIR / ".git").exists():
        return "unknown"
    try:
        res = _run_git(["rev-parse", "--short", "HEAD"])
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return "unknown"


@router.get("/version")
def get_version(user: User = Depends(get_current_user)):
    return {
        "version": APP_VERSION,
        "local_commit": _get_local_commit(),
        "release_repo": RELEASE_REPO_URL,
        "apk_url": APK_DOWNLOAD_URL,
    }


@router.get("/check-update")
async def check_update(user: User = Depends(require_admin)):
    local_commit = _get_local_commit()
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                RELEASE_COMMITS_API,
                headers={"Accept": "application/vnd.github+json", "User-Agent": "RT06-App/2.0"},
            )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"Gagal memeriksa repo release (HTTP {resp.status_code}).",
            )
        data = resp.json()
        latest_commit = (data.get("sha") or "")[:7]
        commit_obj = data.get("commit") or {}
        latest_message = (commit_obj.get("message") or "").splitlines()[0]
        latest_date = ((commit_obj.get("committer") or {}).get("date")) or ""
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gagal terhubung ke GitHub: {exc}")

    update_available = bool(latest_commit and local_commit != latest_commit)
    return {
        "version": APP_VERSION,
        "local_commit": local_commit,
        "latest_commit": latest_commit,
        "latest_message": latest_message,
        "latest_date": latest_date,
        "update_available": update_available,
        "release_repo": RELEASE_REPO_URL,
        "apk_url": APK_DOWNLOAD_URL,
    }


@router.post("/update")
def apply_update(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if not (ROOT_DIR / ".git").exists():
        raise HTTPException(
            status_code=400,
            detail=f"Folder project bukan repository git. Deploy menggunakan: git clone {RELEASE_REPO_URL}",
        )

    fetch = _run_git(["fetch", RELEASE_REPO_URL, "main"])
    if fetch.returncode != 0:
        raise HTTPException(
            status_code=500,
            detail=f"Git fetch gagal: {(fetch.stderr or fetch.stdout).strip()}",
        )

    merge = _run_git(["merge", "--ff-only", "FETCH_HEAD"])
    if merge.returncode != 0:
        err = (merge.stderr or merge.stdout).strip()
        raise HTTPException(
            status_code=409,
            detail=(
                "Tidak bisa fast-forward otomatis dari repo release. "
                f"Detail: {err}. Jalankan 'bash update.sh' di server STB."
            ),
        )

    output = "\n".join(filter(None, [fetch.stdout.strip(), merge.stdout.strip()])).strip() or "Sudah versi terbaru."
    new_commit = _get_local_commit()
    log_activity(db, user, "Sistem", "Update Repo", f"Update dari antounba/rt06-release ke commit {new_commit}")
    return {
        "message": "Update dari repo release berhasil! Silakan restart service Python di aaPanel.",
        "output": output,
        "local_commit": new_commit,
        "restart_required": True,
    }
