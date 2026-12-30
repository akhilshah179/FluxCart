"""
Safe SQLite online backup & restore verification script for FluxCart.

Usage:
  python scripts/backup_db.py backup [db_path] [backup_dir]
  python scripts/backup_db.py restore <backup_file> [target_db_path]
"""

import os
import sqlite3
import sys
from datetime import datetime, timezone


def backup_db(db_path: str = "test.db", backup_dir: str = "backups") -> str:
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"Database not found: {db_path}")
    os.makedirs(backup_dir, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = os.path.join(backup_dir, f"fluxcart_backup_{ts}.db")

    src_conn = sqlite3.connect(db_path)
    dst_conn = sqlite3.connect(dest)
    try:
        src_conn.backup(dst_conn)
        check = dst_conn.execute("PRAGMA integrity_check;").fetchone()[0]
        if check != "ok":
            raise RuntimeError(f"Backup integrity check failed: {check}")
    finally:
        dst_conn.close()
        src_conn.close()

    print(f"Backup verified and saved to: {dest}")
    return dest


def restore_db(backup_file: str, target_db_path: str = "test.db") -> None:
    if not os.path.exists(backup_file):
        raise FileNotFoundError(f"Backup file not found: {backup_file}")

    src_conn = sqlite3.connect(backup_file)
    try:
        check = src_conn.execute("PRAGMA integrity_check;").fetchone()[0]
        if check != "ok":
            raise RuntimeError(f"Refusing to restore corrupt backup: {check}")
    finally:
        src_conn.close()

    dst_conn = sqlite3.connect(target_db_path)
    src_conn = sqlite3.connect(backup_file)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    print(f"Restored {backup_file} -> {target_db_path}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "backup"
    if cmd == "backup":
        db_p = sys.argv[2] if len(sys.argv) > 2 else "test.db"
        bdir = sys.argv[3] if len(sys.argv) > 3 else "backups"
        backup_db(db_p, bdir)
    elif cmd == "restore":
        if len(sys.argv) < 3:
            print("Usage: python scripts/backup_db.py restore <backup_file> [target_db_path]")
            sys.exit(1)
        target = sys.argv[3] if len(sys.argv) > 3 else "test.db"
        restore_db(sys.argv[2], target)
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)
