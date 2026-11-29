"""
Petite base SQLite (aucun serveur à installer) pour :
- garder l'historique des photos prises (par événement)
- compter les impressions et les envois mail (pour les quotas et les stats admin)
"""
from __future__ import annotations

import os
import sqlite3
import time
from contextlib import contextmanager

from paths import DATA_DIR

DB_PATH = os.path.join(DATA_DIR, "data", "photobooth.db")
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

SCHEMA = """
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    created_at REAL NOT NULL,
    email_sent_to TEXT,
    printed_copies INTEGER DEFAULT 0
);
"""


@contextmanager
def get_connection():
    conn = sqlite3.connect(DB_PATH)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_connection() as conn:
        conn.executescript(SCHEMA)
        columns = [row[1] for row in conn.execute("PRAGMA table_info(photos)")]
        for name, ddl in (("event_id", "TEXT"), ("cloud_status", "TEXT"), ("cloud_url", "TEXT"),
                          ("cloud_error", "TEXT"), ("cloud_attempts", "INTEGER DEFAULT 0")):
            if name not in columns:            # base créée par une ancienne version
                conn.execute(f"ALTER TABLE photos ADD COLUMN {name} {ddl}")


def record_photo(event_id: str, event_name: str, file_path: str) -> int:
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO photos (event_id, event_name, file_path, created_at) VALUES (?, ?, ?, ?)",
            (event_id, event_name, file_path, time.time()),
        )
        return cur.lastrowid


def rename_event_paths(event_id: str, old_dir: str, new_dir: str):
    """Après renommage du dossier d'un événement : met à jour les chemins enregistrés."""
    with get_connection() as conn:
        for row_id, path in conn.execute(
            "SELECT id, file_path FROM photos WHERE event_id = ?", (event_id,)
        ).fetchall():
            if path.startswith(old_dir):
                conn.execute("UPDATE photos SET file_path = ? WHERE id = ?", (new_dir + path[len(old_dir):], row_id))


def adopt_legacy_photos(event_id: str, event_name: str, new_dir: str):
    """Photos d'une ancienne version (sans identifiant d'événement) -> rattachées à cet événement."""
    with get_connection() as conn:
        for row_id, path in conn.execute(
            "SELECT id, file_path FROM photos WHERE event_id IS NULL AND event_name = ?", (event_name,)
        ).fetchall():
            conn.execute("UPDATE photos SET event_id = ?, file_path = ? WHERE id = ?",
                         (event_id, os.path.join(new_dir, os.path.basename(path)), row_id))


def record_email_sent(photo_id: int, email_address: str):
    with get_connection() as conn:
        conn.execute(
            "UPDATE photos SET email_sent_to = ? WHERE id = ?",
            (email_address, photo_id),
        )


def record_print(photo_id: int, copies: int):
    with get_connection() as conn:
        conn.execute(
            "UPDATE photos SET printed_copies = printed_copies + ? WHERE id = ?",
            (copies, photo_id),
        )


def count_prints_for_photo(photo_id: int) -> int:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT printed_copies FROM photos WHERE id = ?", (photo_id,)
        ).fetchone()
        return row[0] if row else 0


def get_photo(photo_id: int):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, event_id, event_name, file_path, cloud_status, cloud_url, cloud_error, cloud_attempts "
            "FROM photos WHERE id = ?", (photo_id,)).fetchone()
    keys = ("id", "event_id", "event_name", "file_path", "cloud_status", "cloud_url", "cloud_error", "cloud_attempts")
    return dict(zip(keys, row)) if row else None


def set_cloud_result(photo_id: int, status: str, url: str | None = None, error: str | None = None):
    """status : "pending" | "done" | "failed"."""
    with get_connection() as conn:
        if status == "failed":
            conn.execute("UPDATE photos SET cloud_status='failed', cloud_error=?, cloud_attempts=COALESCE(cloud_attempts,0)+1 "
                         "WHERE id=?", (error, photo_id))
        else:
            conn.execute("UPDATE photos SET cloud_status=?, cloud_url=COALESCE(?, cloud_url), cloud_error=NULL WHERE id=?",
                         (status, url, photo_id))


def photos_to_upload() -> list[int]:
    """Photos dont l'envoi dans le cloud n'a pas abouti (à reprendre après une coupure d'Internet)."""
    with get_connection() as conn:
        return [r[0] for r in conn.execute(
            "SELECT id FROM photos WHERE cloud_status IN ('pending','failed') ORDER BY id")]


def get_stats(event_id: str | None = None):
    with get_connection() as conn:
        where = "WHERE event_id = ?" if event_id else ""
        params = (event_id,) if event_id else ()
        total_photos = conn.execute(f"SELECT COUNT(*) FROM photos {where}", params).fetchone()[0]
        total_emails = conn.execute(
            f"SELECT COUNT(*) FROM photos {where}{' AND' if where else 'WHERE'} email_sent_to IS NOT NULL", params
        ).fetchone()[0]
        total_prints = conn.execute(
            f"SELECT COALESCE(SUM(printed_copies),0) FROM photos {where}", params
        ).fetchone()[0]
        pending = conn.execute(
            f"SELECT COUNT(*) FROM photos {where}{' AND' if where else 'WHERE'} cloud_status IN ('pending','failed')", params
        ).fetchone()[0]
        return {"total_photos": total_photos, "total_emails": total_emails, "total_prints": total_prints,
                "cloud_pending": pending}


init_db()
