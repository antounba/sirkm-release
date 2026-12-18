"""
Migrasi data dari file backup MySQL (.sql) ke database SQLite (backend/data/rt06.db).
Jalankan: python migrate_from_sql.py
"""
import re
import sqlite3
from pathlib import Path
from app.database import Base, engine, DB_PATH
import app.models  # noqa: F401 - register all SQLAlchemy tables

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SQL = ROOT_DIR / "backups" / "auto-backup-rt06-2026-12-18.sql"
FALLBACK_SQL = ROOT_DIR / "db" / "rt06_db_awal.sql"

TABLE_COLUMNS = {
    "kas_umum": ["id", "jenis", "kategori", "jumlah", "keterangan", "tgl_transaksi", "bukti", "id_admin"],
    "kas_yasinan": ["id", "tgl_transaksi", "keterangan", "jenis", "jumlah", "bukti", "created_at"],
    "menu_access": ["id", "menu_name", "menu_label", "role_name", "is_visible"],
    "pembayaran_iuran": ["id", "id_warga", "bulan", "tahun", "jumlah", "tgl_bayar", "id_admin"],
    "settings": [
        "id", "nama_organisasi", "alamat", "website", "link_cek", "ketua", "bendahara",
        "api_fonnte", "api_url", "wa_status", "biaya_iuran_bulanan", "logo",
        "auto_backup", "no_hp_admin", "terakhir_backup",
    ],
    "users": ["id", "username", "password", "role", "no_hp"],
    "warga": ["id", "nik", "nama", "no_hp", "password", "alamat", "status"],
}


def parse_sql_values(values_str: str) -> list:
    """Parse a single MySQL VALUES(...) tuple safely."""
    result = []
    i = 0
    n = len(values_str)
    while i < n:
        while i < n and values_str[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break
        if values_str[i] in ("'", '"'):
            quote = values_str[i]
            i += 1
            buf = []
            while i < n:
                ch = values_str[i]
                if ch == "\\" and i + 1 < n:
                    nxt = values_str[i + 1]
                    if nxt == "n":
                        buf.append("\n")
                    elif nxt == "r":
                        buf.append("\r")
                    elif nxt == "t":
                        buf.append("\t")
                    else:
                        buf.append(nxt)
                    i += 2
                    continue
                if ch == quote:
                    if i + 1 < n and values_str[i + 1] == quote:
                        buf.append(quote)
                        i += 2
                        continue
                    i += 1
                    break
                buf.append(ch)
                i += 1
            result.append("".join(buf))
        else:
            start = i
            while i < n and values_str[i] != ",":
                i += 1
            token = values_str[start:i].strip()
            if token.upper() == "NULL":
                result.append(None)
            else:
                result.append(token)
    return result


def migrate(sql_path: Path):
    if not sql_path.exists():
        raise FileNotFoundError(f"File SQL tidak ditemukan: {sql_path}")

    # Buat ulang tabel dari SQLAlchemy models
    if DB_PATH.exists():
        DB_PATH.unlink()
    Base.metadata.create_all(bind=engine)

    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    cur.execute("PRAGMA foreign_keys = OFF;")

    pattern = re.compile(r"^INSERT INTO `(\w+)`(?:\s*\([^)]*\))?\s*VALUES\s*\((.*)\);$", re.IGNORECASE)
    counts = {t: 0 for t in TABLE_COLUMNS}

    with open(sql_path, "r", encoding="utf-8", errors="replace") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line.upper().startswith("INSERT INTO"):
                continue
            m = pattern.match(line)
            if not m:
                continue
            table = m.group(1)
            if table not in TABLE_COLUMNS:
                continue
            vals = parse_sql_values(m.group(2))
            cols = TABLE_COLUMNS[table]
            if len(vals) != len(cols):
                continue

            # Bersihkan tanggal nol MySQL & konversi boolean/nik kosong
            cleaned = []
            for col, val in zip(cols, vals):
                if val in ("0000-00-00", "0000-00-00 00:00:00"):
                    val = None
                if table == "warga" and col == "nik" and (val is None or str(val).strip() == ""):
                    val = None
                if table == "settings" and col == "website":
                    val = "https://sirkm.arscomcopy.com"
                if table == "settings" and col == "link_cek":
                    val = "https://sirkm.arscomcopy.com/cek"
                cleaned.append(val)

            placeholders = ",".join(["?"] * len(cols))
            col_list = ",".join(cols)
            try:
                cur.execute(f"INSERT OR REPLACE INTO {table} ({col_list}) VALUES ({placeholders})", cleaned)
                counts[table] += 1
            except Exception as e:
                print(f"[SKIP] {table} row {cleaned[:2]}: {e}")

    conn.commit()
    conn.close()
    print(f"Migrasi selesai dari: {sql_path.name} -> {DB_PATH}")
    for t, c in counts.items():
        print(f"  - {t}: {c} baris")


if __name__ == "__main__":
    target = DEFAULT_SQL if DEFAULT_SQL.exists() else FALLBACK_SQL
    migrate(target)
