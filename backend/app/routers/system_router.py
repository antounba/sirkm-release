import json
import subprocess
import time
from pathlib import Path
import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..auth import get_current_user, require_admin
from ..database import get_db
from ..models import User
from ..activity import log_activity

router = APIRouter(prefix="/api/system", tags=["System Update"])

APP_VERSION = "2.2.0"
APK_VERSION = "2.2.0"
APK_VERSION_CODE = 3
RELEASE_REPO_URL = "https://github.com/antounba/sirkm-release.git"
RELEASE_COMMITS_API = "https://api.github.com/repos/antounba/sirkm-release/commits/main"
RELEASE_VERSION_URL = "https://raw.githubusercontent.com/antounba/sirkm-release/main/version.json"
APK_DOWNLOAD_URL = "https://github.com/antounba/sirkm-release/raw/main/mobile%20apk/RKM_RT06_v2.0_BRImo.apk"
ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent

_remote_cache = {"ts": 0.0, "data": None}


def _parse_semver(v: str) -> tuple[int, ...]:
    parts = []
    for p in str(v or "0").strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def _read_local_manifest() -> dict:
    fallback = {
        "web_version": APP_VERSION,
        "apk_version": APK_VERSION,
        "apk_version_code": APK_VERSION_CODE,
        "apk_url": APK_DOWNLOAD_URL,
        "notes": "",
    }
    manifest_path = ROOT_DIR / "version.json"
    if manifest_path.is_file():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                fallback.update(data)
        except Exception:
            pass
    return fallback


async def _fetch_remote_manifest(force: bool = False) -> dict:
    now = time.time()
    if not force and _remote_cache["data"] and (now - _remote_cache["ts"] < 300):
        return _remote_cache["data"]

    local = _read_local_manifest()
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(
                RELEASE_VERSION_URL,
                headers={"User-Agent": "SIRKM-App/2.2", "Cache-Control": "no-cache"},
            )
        if resp.status_code == 200:
            remote = resp.json()
            if isinstance(remote, dict):
                merged = {**local, **remote}
                _remote_cache["ts"] = now
                _remote_cache["data"] = merged
                return merged
    except Exception:
        pass
    return local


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
    manifest = _read_local_manifest()
    return {
        "version": manifest.get("web_version", APP_VERSION),
        "apk_version": manifest.get("apk_version", APK_VERSION),
        "apk_version_code": int(manifest.get("apk_version_code", APK_VERSION_CODE)),
        "local_commit": _get_local_commit(),
        "release_repo": RELEASE_REPO_URL,
        "apk_url": manifest.get("apk_url", APK_DOWNLOAD_URL),
    }


@router.get("/update-status")
async def get_update_status(
    platform: str = Query("web"),
    client_version: str = Query(APP_VERSION),
    client_version_code: int = Query(APK_VERSION_CODE),
    force: bool = Query(False),
    user: User = Depends(get_current_user),
):
    manifest = await _fetch_remote_manifest(force=force)
    local_manifest = _read_local_manifest()
    server_web_ver = str(local_manifest.get("web_version") or APP_VERSION)
    remote_web_ver = str(manifest.get("web_version") or server_web_ver)
    remote_apk_ver = str(manifest.get("apk_version") or APK_VERSION)
    remote_apk_code = int(manifest.get("apk_version_code") or APK_VERSION_CODE)
    apk_url = str(manifest.get("apk_url") or APK_DOWNLOAD_URL)
    notes = str(manifest.get("notes") or "")

    apk_update_available = (
        remote_apk_code > client_version_code
        or _parse_semver(remote_apk_ver) > _parse_semver(client_version)
    )
    browser_reload_needed = (platform == "web") and (
        _parse_semver(server_web_ver) > _parse_semver(client_version)
    )
    web_update_available = _parse_semver(remote_web_ver) > _parse_semver(server_web_ver)

    return {
        "platform": platform,
        "server_version": server_web_ver,
        "remote_web_version": remote_web_ver,
        "remote_apk_version": remote_apk_ver,
        "remote_apk_version_code": remote_apk_code,
        "apk_update_available": apk_update_available,
        "web_update_available": web_update_available,
        "browser_reload_needed": browser_reload_needed,
        "apk_url": apk_url,
        "notes": notes,
        "is_admin": user.role == "admin",
    }


@router.get("/check-update")
async def check_update(user: User = Depends(require_admin)):
    local_commit = _get_local_commit()
    manifest = await _fetch_remote_manifest(force=True)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                RELEASE_COMMITS_API,
                headers={"Accept": "application/vnd.github+json", "User-Agent": "SIRKM-App/2.2"},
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
        "remote_web_version": manifest.get("web_version", APP_VERSION),
        "remote_apk_version": manifest.get("apk_version", APK_VERSION),
        "local_commit": local_commit,
        "latest_commit": latest_commit,
        "latest_message": latest_message,
        "latest_date": latest_date,
        "update_available": update_available,
        "release_repo": RELEASE_REPO_URL,
        "apk_url": manifest.get("apk_url", APK_DOWNLOAD_URL),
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
    log_activity(db, user, "Sistem", "Update Repo", f"Update dari antounba/sirkm-release ke commit {new_commit}")
    return {
        "message": "Update dari repo release berhasil! Silakan restart service Python di aaPanel.",
        "output": output,
        "local_commit": new_commit,
        "restart_required": True,
    }
