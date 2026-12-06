"""Organizer-only CLI export; works with either local SQLite or PostgreSQL."""
import csv
import json
from pathlib import Path
from app import store
from app.config import DATA_DIR
from app.main import safe_csv

if __name__ == "__main__":
    folder = DATA_DIR / "ux-export"
    folder.mkdir(exist_ok=True)
    for table in ("events", "feedback"):
        rows = store.query(f"SELECT * FROM {table} ORDER BY created_at")
        (folder / f"{table}.csv").write_bytes(safe_csv(rows))
    print(f"Выгрузки сохранены в {folder}")
