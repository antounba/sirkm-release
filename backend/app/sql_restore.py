import re
import sqlite3
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text

from .database import Base

LEGACY_TABLE_COLUMNS: dict[str, list[str]] = {
    "kas_umum": ["id", "jenis", "kategori", "jumlah", "keterangan", "tgl_transaksi", "bukti", "id_admin"],
    "kas_yasinan": ["id", "tgl_transaksi", "keterangan", "jenis", "jumlah", "bukti", "created_at"],
    "menu_access": ["id", "menu_name", "menu_label", "role_name", "is_visible"],
    "pembayaran_iuran": ["id", "id_warga", "bulan", "tahun", "jumlah", "tgl_bayar", "id_admin"],
    "settings": [
        "id", "nama_organisasi", "alamat", "website", "link_cek",
        "ketua", "bendahara", "api_fonnte", "api_url", "wa_status",
        "biaya_iuran_bulanan", "logo", "auto_backup", "no_hp_admin", "terakhir_backup",
    ],
    "users": ["id", "username", "password", "role", "no_hp"],
    "warga": ["id", "nik", "nama", "no_hp", "password", "alamat", "status"],
    "activity_logs": ["id", "user_id", "username", "role", "module", "action", "detail", "created_at"],
    "user_reset_tokens": ["id", "user_id", "token", "otp_code", "purpose", "expires_at", "used", "created_at"],
}

DATE_COLUMNS = {"tgl_bayar", "tgl_transaksi", "created_at", "terakhir_backup", "expires_at"}
BOOL_COLUMNS = {
    "is_visible", "auto_backup", "used", "struk_tampil_logo",
    "wa_notif_login", "wa_notif_logout", "wa_notif_bayar",
    "wa_notif_autobackup", "wa_notif_backup", "wa_notif_restore",
}
INT_COLUMNS = {"id", "id_warga", "bulan", "tahun", "id_admin", "user_id"}
NON_NULL_INT_COLUMNS = {"id", "id_warga", "bulan", "tahun", "user_id"}
NUMERIC_COLUMNS = {"jumlah", "biaya_iuran_bulanan"}

_UNESCAPE_MAP = {
    "0": "\0",
    "b": "\b",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "Z": "\x1a",
    "\\": "\\",
    "'": "'",
    '"': '"',
}

_INSERT_HEADER_RE = re.compile(
    r"^\s*(?:INSERT(?:\s+IGNORE)?|REPLACE)\s+INTO\s+`?([A-Za-z_][A-Za-z0-9_]*)`?\s*(?:\(([^)]*)\))?\s*VALUES\s*(.*)$",
    re.IGNORECASE | re.DOTALL,
)
_CREATE_HEADER_RE = re.compile(
    r"^\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?([A-Za-z_][A-Za-z0-9_]*)`?\s*\((.*)\)\s*[^)]*$",
    re.IGNORECASE | re.DOTALL,
)


def ensure_schema_migrations(target_engine) -> None:
    """Create missing tables and backfill schema/domain upgrades on a SQLite DB."""
    Base.metadata.create_all(bind=target_engine)
    with target_engine.begin() as conn:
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
                "SET website = replace(replace(website, 'rt06.arscomcopy.com', 'sirkm.arscomcopy.com'), "
                "'rt06.arscomcopy.online', 'sirkm.arscomcopy.com') "
                "WHERE website LIKE '%rt06.arscomcopy.com%' OR website LIKE '%rt06.arscomcopy.online%'"
            )
        )
        conn.execute(
            text(
                "UPDATE settings "
                "SET link_cek = replace(replace(replace(link_cek, 'cekrt06.arscomcopy.online', 'sirkm.arscomcopy.com/cek'), "
                "'rt06.arscomcopy.com', 'sirkm.arscomcopy.com'), "
                "'rt06.arscomcopy.online', 'sirkm.arscomcopy.com') "
                "WHERE link_cek LIKE '%rt06.arscomcopy.com%' OR link_cek LIKE '%rt06.arscomcopy.online%' "
                "OR link_cek LIKE '%cekrt06.arscomcopy.online%'"
            )
        )
        conn.execute(
            text(
                "UPDATE settings SET api_url = 'https://api.fonnte.com/send' "
                "WHERE api_url IS NULL OR trim(api_url) = ''"
            )
        )
        scols = {row[1] for row in conn.execute(text("PRAGMA table_info(settings)")).fetchall()}
        if "auto_logout_minutes" not in scols:
            conn.execute(text("ALTER TABLE settings ADD COLUMN auto_logout_minutes INTEGER DEFAULT 10"))
        conn.execute(
            text(
                "UPDATE settings SET auto_logout_minutes = 10 "
                "WHERE auto_logout_minutes IS NULL OR auto_logout_minutes < 1"
            )
        )
        if "struk_tampil_logo" not in scols:
            conn.execute(text("ALTER TABLE settings ADD COLUMN struk_tampil_logo INTEGER DEFAULT 1"))
        conn.execute(
            text("UPDATE settings SET struk_tampil_logo = 1 WHERE struk_tampil_logo IS NULL")
        )

        wa_col_defs = [
            ("wa_gateway_mode", "VARCHAR(20) DEFAULT 'fonnte'"),
            ("wa_custom_url", "VARCHAR(255) DEFAULT ''"),
            ("wa_custom_send_path", "VARCHAR(120) DEFAULT '/send'"),
            ("wa_custom_qr_path", "VARCHAR(120) DEFAULT '/status'"),
            ("wa_custom_token", "VARCHAR(150) DEFAULT ''"),
            ("wa_custom_session", "VARCHAR(80) DEFAULT ''"),
            ("wa_custom_presets", "TEXT DEFAULT ''"),
            ("wa_notif_login", "INTEGER DEFAULT 0"),
            ("wa_notif_logout", "INTEGER DEFAULT 0"),
            ("wa_notif_roles", "VARCHAR(100) DEFAULT 'admin,bendahara,ketua,kolektor'"),
            ("wa_notif_autobackup", "INTEGER DEFAULT 0"),
            ("wa_notif_backup", "INTEGER DEFAULT 0"),
            ("wa_notif_restore", "INTEGER DEFAULT 0"),
            ("wa_notif_bayar", "INTEGER DEFAULT 0"),
            ("telegram_bot_enabled", "INTEGER DEFAULT 0"),
            ("telegram_bot_token", "VARCHAR(150) DEFAULT ''"),
            ("wa_bot_enabled", "INTEGER DEFAULT 0"),
            ("wa_bot_secret", "VARCHAR(100) DEFAULT ''"),
            ("wa_bot_allow_group", "INTEGER DEFAULT 0"),
        ]
        for col_name, col_ddl in wa_col_defs:
            if col_name not in scols:
                conn.execute(text(f"ALTER TABLE settings ADD COLUMN {col_name} {col_ddl}"))
        conn.execute(
            text(
                "UPDATE settings SET wa_gateway_mode = 'fonnte' "
                "WHERE wa_gateway_mode IS NULL OR trim(wa_gateway_mode) = ''"
            )
        )
        conn.execute(
            text(
                "UPDATE settings SET wa_notif_roles = 'admin,bendahara,ketua,kolektor' "
                "WHERE wa_notif_roles IS NULL"
            )
        )
        conn.execute(
            text(
                "UPDATE settings SET wa_custom_send_path = '/send' "
                "WHERE wa_custom_send_path IS NULL OR wa_custom_send_path = '/send-message'"
            )
        )
        conn.execute(
            text(
                "UPDATE settings SET wa_custom_qr_path = '/status' "
                "WHERE wa_custom_qr_path IS NULL OR wa_custom_qr_path = '/qr'"
            )
        )

        # Migrasi satu kali untuk konfigurasi default hak akses menu per role
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "name VARCHAR(64) PRIMARY KEY, "
                "applied_at DATETIME DEFAULT CURRENT_TIMESTAMP"
                ")"
            )
        )
        applied = conn.execute(
            text("SELECT 1 FROM schema_migrations WHERE name = 'hak_akses_v241'")
        ).fetchone()
        if not applied:
            menu_defs = [
                ("backup", "Backup & Restore"),
                ("cetak_kartu", "Cetak Kartu Warga"),
                ("daftar_bayar", "Daftar Pembayaran"),
                ("warga", "Data Warga"),
                ("reset", "Database Tools"),
                ("hak_akses", "Hak Akses Menu"),
                ("pembayaran", "Input Pembayaran"),
                ("kas", "Kas Umum"),
                ("kas_yasin", "Kas Yasinan"),
                ("laporan_warga", "Laporan Data Warga"),
                ("laporan_detail", "Laporan Detail"),
                ("laporan_keuangan", "Laporan Keuangan"),
                ("log_transaksi", "Log Transaksi"),
                ("users", "Manajemen User"),
                ("settings", "Pengaturan"),
                ("daftar_bayar_personal", "Rekap Bayar / Orang"),
                ("tunggakan", "Riwayat & Tunggakan"),
                ("share_laporan", "Share Laporan"),
                ("share_rekap", "Share Laporan"),
            ]
            role_hidden = {
                "bendahara": {"backup", "reset", "hak_akses", "users", "settings", "log_transaksi"},
                "ketua": {
                    "backup", "cetak_kartu", "reset", "hak_akses",
                    "pembayaran", "kas", "kas_yasin",
                    "share_laporan", "share_rekap", "users", "settings",
                },
                "kolektor": {
                    "backup", "cetak_kartu", "daftar_bayar_personal", "hak_akses",
                    "kas", "kas_yasin", "laporan_detail", "laporan_keuangan",
                    "laporan_warga", "log_transaksi", "reset", "settings",
                    "share_laporan", "share_rekap", "tunggakan", "users", "warga",
                },
            }
            for role_name, hidden_set in role_hidden.items():
                for menu_name, menu_label in menu_defs:
                    vis = 0 if menu_name in hidden_set else 1
                    existing = conn.execute(
                        text(
                            "SELECT id FROM menu_access "
                            "WHERE role_name = :role AND menu_name = :menu LIMIT 1"
                        ),
                        {"role": role_name, "menu": menu_name},
                    ).fetchone()
                    if existing:
                        conn.execute(
                            text("UPDATE menu_access SET is_visible = :vis WHERE id = :id"),
                            {"vis": vis, "id": existing[0]},
                        )
                    else:
                        conn.execute(
                            text(
                                "INSERT INTO menu_access (menu_name, menu_label, role_name, is_visible) "
                                "VALUES (:menu, :label, :role, :vis)"
                            ),
                            {"menu": menu_name, "label": menu_label, "role": role_name, "vis": vis},
                        )
            conn.execute(
                text("INSERT INTO schema_migrations (name) VALUES ('hak_akses_v241')")
            )

        applied_logout_10m = conn.execute(
            text("SELECT 1 FROM schema_migrations WHERE name = 'auto_logout_10m_v242'")
        ).fetchone()
        if not applied_logout_10m:
            conn.execute(text("UPDATE settings SET auto_logout_minutes = 10"))
            conn.execute(
                text("INSERT INTO schema_migrations (name) VALUES ('auto_logout_10m_v242')")
            )


def _iter_sql_statements(sql_text: str):
    """Yield complete SQL statements terminated by ';' while ignoring comments and respecting quotes."""
    text_body = sql_text.lstrip("\ufeff")
    n = len(text_body)
    buf: list[str] = []
    i = 0
    in_quote: str | None = None

    while i < n:
        ch = text_body[i]
        if in_quote is not None:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(text_body[i + 1])
                i += 2
                continue
            if ch == in_quote:
                if i + 1 < n and text_body[i + 1] == in_quote:
                    buf.append(text_body[i + 1])
                    i += 2
                    continue
                in_quote = None
            i += 1
            continue

        # Comments outside quotes
        if ch == "-" and i + 1 < n and text_body[i + 1] == "-":
            nl = text_body.find("\n", i)
            if nl == -1:
                break
            i = nl + 1
            continue
        if ch == "#":
            nl = text_body.find("\n", i)
            if nl == -1:
                break
            i = nl + 1
            continue
        if ch == "/" and i + 1 < n and text_body[i + 1] == "*":
            # MySQL conditional comment /*!40101 ... */ or standard block comment /* ... */
            end = text_body.find("*/", i + 2)
            if end == -1:
                break
            i = end + 2
            continue

        if ch in ("'", '"'):
            in_quote = ch
            buf.append(ch)
            i += 1
            continue

        if ch == ";":
            stmt = "".join(buf).strip()
            buf.clear()
            if stmt:
                yield stmt
            i += 1
            continue

        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        yield tail


def _extract_create_columns(body: str) -> list[str]:
    """Extract ordered column names from a CREATE TABLE (...) body."""
    cols: list[str] = []
    depth = 0
    in_quote: str | None = None
    items: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(body)

    while i < n:
        ch = body[i]
        if in_quote is not None:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(body[i + 1])
                i += 2
                continue
            if ch == in_quote:
                if i + 1 < n and body[i + 1] == in_quote:
                    buf.append(body[i + 1])
                    i += 2
                    continue
                in_quote = None
            i += 1
            continue

        if ch in ("'", '"', "`"):
            in_quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "(":
            depth += 1
            buf.append(ch)
            i += 1
            continue
        if ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
            i += 1
            continue
        if ch == "," and depth == 0:
            items.append("".join(buf).strip())
            buf.clear()
            i += 1
            continue
        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        items.append(tail)

    skip_prefixes = ("PRIMARY ", "UNIQUE ", "KEY ", "INDEX ", "CONSTRAINT ", "FULLTEXT ", "SPATIAL ", "CHECK ")
    for item in items:
        upper = item.lstrip().upper()
        if any(upper.startswith(p) for p in skip_prefixes):
            continue
        m = re.match(r"^\s*`?([A-Za-z_][A-Za-z0-9_]*)`?\s+", item)
        if m:
            cols.append(m.group(1))
    return cols


def _parse_values_tuples(values_sql: str) -> list[list[Any]]:
    """Parse one or more (...), (...) row tuples from an INSERT VALUES clause."""
    rows: list[list[Any]] = []
    n = len(values_sql)
    i = 0

    while i < n:
        while i < n and values_sql[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break
        if values_sql[i] != "(":
            break
        i += 1  # skip '('

        row: list[Any] = []
        while i < n:
            while i < n and values_sql[i] in " \t\r\n":
                i += 1
            if i >= n:
                break
            if values_sql[i] == ")":
                i += 1
                break

            if values_sql[i] == "'":
                i += 1
                chars: list[str] = []
                while i < n:
                    ch = values_sql[i]
                    if ch == "\\" and i + 1 < n:
                        nxt = values_sql[i + 1]
                        chars.append(_UNESCAPE_MAP.get(nxt, nxt))
                        i += 2
                        continue
                    if ch == "'":
                        if i + 1 < n and values_sql[i + 1] == "'":
                            chars.append("'")
                            i += 2
                            continue
                        i += 1
                        break
                    chars.append(ch)
                    i += 1
                row.append("".join(chars))
            else:
                start = i
                while i < n and values_sql[i] not in (",", ")"):
                    i += 1
                token = values_sql[start:i].strip()
                if token.upper() == "NULL" or token == "":
                    row.append(None)
                else:
                    row.append(token)

            while i < n and values_sql[i] in " \t\r\n":
                i += 1
            if i < n and values_sql[i] == ",":
                i += 1
                continue
            if i < n and values_sql[i] == ")":
                i += 1
                break

        rows.append(row)
    return rows


def _sanitize_value(table: str, col: str, val: Any) -> Any:
    if col in DATE_COLUMNS:
        if val is None:
            return None
        s = str(val).strip()
        if not s or s.startswith("0000-00-00"):
            return None
        return s

    if table == "warga" and col == "nik":
        if val is None or str(val).strip() == "":
            return None
        return str(val).strip()

    if col in BOOL_COLUMNS:
        if val is None:
            return 0
        s = str(val).strip().lower()
        return 1 if s in ("1", "true", "yes", "on") else 0

    if col in INT_COLUMNS:
        if val is None or str(val).strip() == "":
            return 0 if col in NON_NULL_INT_COLUMNS else None
        try:
            return int(float(str(val).strip()))
        except ValueError:
            return 0 if col in NON_NULL_INT_COLUMNS else None

    if col in NUMERIC_COLUMNS:
        if val is None or str(val).strip() == "":
            return 0
        try:
            f = float(str(val).strip())
            return int(f) if f.is_integer() else f
        except ValueError:
            return 0

    if val is None:
        if table == "warga" and col == "status":
            return "aktif"
        if table == "settings" and col == "wa_status":
            return "off"
        if table == "users" and col == "role":
            return "kolektor"
        return None

    return str(val)


def build_sqlite_from_mysql_dump(sql_text: str, output_db_path: Path) -> dict[str, int]:
    """Parse a legacy MySQL .sql dump into a ready-to-use SQLite database file."""
    valid_tables = {name: list(tbl.columns.keys()) for name, tbl in Base.metadata.tables.items()}
    table_columns_map: dict[str, list[str]] = {k: list(v) for k, v in LEGACY_TABLE_COLUMNS.items()}
    parsed_rows: dict[str, tuple[list[str], list[tuple[Any, ...]]]] = {}

    for stmt in _iter_sql_statements(sql_text):
        cm = _CREATE_HEADER_RE.match(stmt)
        if cm:
            tbl = cm.group(1).lower()
            if tbl in valid_tables:
                cols = _extract_create_columns(cm.group(2))
                if cols:
                    table_columns_map[tbl] = cols
            continue

        im = _INSERT_HEADER_RE.match(stmt)
        if not im:
            continue

        tbl = im.group(1).lower()
        if tbl not in valid_tables:
            continue

        explicit_cols = im.group(2)
        if explicit_cols:
            raw_cols = [c.strip().strip("`\" ") for c in explicit_cols.split(",") if c.strip()]
        else:
            raw_cols = table_columns_map.get(tbl, valid_tables[tbl])

        target_cols_set = set(valid_tables[tbl])
        keep_indices = [idx for idx, col in enumerate(raw_cols) if col in target_cols_set]
        keep_cols = [raw_cols[idx] for idx in keep_indices]
        if not keep_cols:
            continue

        tuples = _parse_values_tuples(im.group(3))
        if not tuples:
            continue

        if tbl not in parsed_rows:
            parsed_rows[tbl] = (keep_cols, [])
        existing_cols, bucket = parsed_rows[tbl]

        if existing_cols == keep_cols:
            for row in tuples:
                if len(row) < len(raw_cols):
                    row = row + [None] * (len(raw_cols) - len(row))
                bucket.append(tuple(_sanitize_value(tbl, raw_cols[idx], row[idx]) for idx in keep_indices))
        else:
            # Handle rare mixed column-order inserts in the same dump
            for row in tuples:
                if len(row) < len(raw_cols):
                    row = row + [None] * (len(raw_cols) - len(row))
                row_map = {raw_cols[idx]: _sanitize_value(tbl, raw_cols[idx], row[idx]) for idx in keep_indices}
                bucket.append(tuple(row_map.get(col) for col in existing_cols))

    total_rows = sum(len(rows) for _, rows in parsed_rows.values())
    if total_rows == 0:
        raise ValueError("File .sql tidak berisi data tabel RKM yang valid.")

    output_db_path.parent.mkdir(parents=True, exist_ok=True)
    output_db_path.unlink(missing_ok=True)

    tmp_engine = create_engine(
        f"sqlite:///{output_db_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    try:
        Base.metadata.create_all(bind=tmp_engine)
    finally:
        tmp_engine.dispose()

    counts: dict[str, int] = {}
    conn = sqlite3.connect(str(output_db_path))
    try:
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute("PRAGMA synchronous = OFF;")
        for tbl, (cols, rows) in parsed_rows.items():
            if not rows:
                continue
            col_sql = ", ".join(f'"{c}"' for c in cols)
            placeholders = ", ".join("?" for _ in cols)
            conn.executemany(
                f'INSERT OR REPLACE INTO "{tbl}" ({col_sql}) VALUES ({placeholders})',
                rows,
            )
            counts[tbl] = len(rows)
        conn.commit()
    except Exception:
        conn.rollback()
        conn.close()
        output_db_path.unlink(missing_ok=True)
        raise
    finally:
        try:
            conn.close()
        except Exception:
            pass

    mig_engine = create_engine(
        f"sqlite:///{output_db_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    try:
        ensure_schema_migrations(mig_engine)
    finally:
        mig_engine.dispose()

    return counts
