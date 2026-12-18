# Panduan Menjalankan & Deploy SI RKM RT.06 v2

## Struktur Project
- `backend/` — API Python (**FastAPI**) + Database **SQLite** (`backend/data/rt06.db`) + Logo Uploads (`backend/data/uploads/`)
- `frontend/` — Web App responsif ala **BRImo** (React + Vite + Tailwind) + project **Capacitor Android** (`frontend/android/`)
- `mobile apk/` — File `RKM_RT06_v2.0_BRImo.apk` siap install di Android

---

## 1. Uji Coba Lokal (PC Windows)
Klik ganda `run_server.bat`, atau jalankan di PowerShell:
```powershell
cd d:\EnvKit\www\sirkm\backend
.\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8088
```
Lalu buka di browser:
- Aplikasi Web: `http://127.0.0.1:8088`
- Dokumentasi API (Swagger): `http://127.0.0.1:8088/docs`

---

## 2. Deploy Production di aaPanel (STB / Armbian / Linux)
Domain production: **`https://sirkm.arscomcopy.com`**

Repo **`sirkm-release`** berisi paket deploy lengkap (Backend FastAPI + `frontend/dist` + APK + `update.sh`) **tanpa** database pribadi, sehingga aman dipull kapan saja.

1. **Clone repo release ke folder web aaPanel:**
   ```bash
   git clone https://github.com/antounba/sirkm-release.git /www/wwwroot/sirkm.arscomcopy.com
   ```
2. **Upload Database SQLite (Sekali Saja):**
   - Upload `backend/data/rt06.db` dari PC ke `/www/wwwroot/sirkm.arscomcopy.com/backend/data/rt06.db` melalui **aaPanel → Files** (jika tidak diupload, sistem otomatis membuat database baru dengan login default `admin` / `admin123`).
3. **Jalankan Python Service (aaPanel → Python Manager / Supervisor / systemd):**
   ```bash
   cd /www/wwwroot/sirkm.arscomcopy.com/backend
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 2
   ```
4. **Reverse Proxy & SSL (aaPanel → Website → `sirkm.arscomcopy.com`):**
   - Reverse Proxy ke target `http://127.0.0.1:8000`
   - Aktifkan **SSL (Let's Encrypt)** agar HTTPS aktif untuk Web dan APK Android.

---

## 3. Cara Update Aplikasi di STB dari Repo Release
* **Lewat Web / APK (Admin):** Buka menu **Akun → Update Aplikasi (Repo Release)** → klik **Cek Update** → klik **Update dari Repo Release**, lalu restart Python App di aaPanel.
* **Lewat Terminal STB:**
  ```bash
  cd /www/wwwroot/sirkm.arscomcopy.com
  bash update.sh
  ```
  *(Database `backend/data/rt06.db` dan logo upload tidak akan tertimpa saat update.)*

---

## 4. Repositori GitHub
- **Private Full Source:** `https://github.com/antounba/sirkm-master-full.git`
- **Public Deploy & APK Release:** `https://github.com/antounba/sirkm-release.git`
