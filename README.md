# SI RKM & Iuran RT.06 — Paket Deploy & APK Release (v2.2.0)

Repositori publik berisi **paket deploy produksi lengkap** (Backend Python FastAPI + Web App `frontend/dist/` + Android APK) tanpa database pribadi, siap dijalankan di server Linux/aaPanel STB maupun diinstal di HP Android.

## Isi Paket Release
- `backend/` — Server API Python **FastAPI** + auto-seed database (`requirements.txt`, `migrate_from_sql.py`, aset logo default)
- `frontend/dist/` — Tampilan Web App responsif ala **BRImo** (siap pakai tanpa Node.js/npm build di server)
- `mobile apk/RKM_RT06_v2.0_BRImo.apk` — Aplikasi Android APK (`https://sirkm.arscomcopy.com`, ID `com.arscomcopy.sirkm`)
- `update.sh` — Skrip update satu perintah untuk server aaPanel STB
- `DEPLOY_SERVER.md` — Panduan instalasi & update di aaPanel STB

## Deploy Cepat di aaPanel STB
```bash
git clone https://github.com/antounba/sirkm-release.git /www/wwwroot/sirkm.arscomcopy.com
cd /www/wwwroot/sirkm.arscomcopy.com/backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 2
```
Lalu arahkan Reverse Proxy domain `https://sirkm.arscomcopy.com` di aaPanel ke `http://127.0.0.1:8000`.

## Update Aplikasi dari Repo Ini
- **Lewat Aplikasi (Admin):** Masuk menu **Akun → Update Aplikasi (Repo Release)** → klik **Update dari Repo Release**.
- **Lewat Terminal STB:** `bash update.sh`
  *(Database `backend/data/rt06.db` dan logo yang diupload admin tetap aman tidak tertimpa.)*

## Unduh APK Android
Klik file `mobile apk/RKM_RT06_v2.0_BRImo.apk` untuk mengunduh dan install di perangkat Android.
