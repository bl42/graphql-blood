"""Create the synthetic data for the read-only SQLite experiment."""
import sqlite3
from pathlib import Path

db = Path(__file__).with_name("people.db")
if db.exists():
    raise SystemExit(f"Refusing to overwrite {db}")
with sqlite3.connect(db) as conn:
    conn.execute("CREATE TABLE people(tenant TEXT NOT NULL, id INTEGER NOT NULL, name TEXT NOT NULL, PRIMARY KEY(tenant,id))")
    conn.executemany("INSERT INTO people VALUES (?, ?, ?)", [
        (tenant, key, f"{tenant}:{key}")
        for tenant in ("north", "south-tenant-with-a-long-owned-name") for key in (1, 2, 7)
    ])
