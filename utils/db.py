import os
import sqlite3
import json
from pathlib import Path
from contextlib import contextmanager

DATABASE_URL = os.environ.get("DATABASE_URL")
DB_PATH = Path(__file__).parent.parent / "data" / "tracker.db"
USE_PG = bool(DATABASE_URL)


@contextmanager
def _conn():
    if USE_PG:
        import psycopg2
        import psycopg2.extras
        conn = psycopg2.connect(DATABASE_URL, cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        DB_PATH.parent.mkdir(exist_ok=True)
        conn = sqlite3.connect(str(DB_PATH))
        conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ph():
    return "%s" if USE_PG else "?"


def _rows(rs):
    return [dict(r) for r in rs]


def _row(r):
    return dict(r) if r else None


def _normalize(d: dict) -> dict:
    """Coerce datetime objects to ISO strings so templates can slice them."""
    import datetime as _dt
    if not d:
        return d
    for k, v in list(d.items()):
        if isinstance(v, (_dt.datetime, _dt.date)):
            d[k] = v.isoformat()
    return d


# ── Schema ────────────────────────────────────────────────────────────────────

_EXPERIMENTS_DDL = """
CREATE TABLE IF NOT EXISTS experiments (
    id {pk},
    name TEXT NOT NULL,
    client TEXT NOT NULL,
    description TEXT,
    design_values TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)"""

_UPLOADS_DDL = """
CREATE TABLE IF NOT EXISTS uploads (
    id {pk},
    experiment_id INTEGER NOT NULL,
    data_type TEXT NOT NULL,
    filename TEXT NOT NULL,
    filepath TEXT,
    drive_file_id TEXT,
    row_count INTEGER,
    col_count INTEGER,
    columns TEXT,
    date_col TEXT,
    date_min TEXT,
    date_max TEXT,
    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)"""


def init_db():
    pk = "SERIAL PRIMARY KEY" if USE_PG else "INTEGER PRIMARY KEY AUTOINCREMENT"
    with _conn() as conn:
        cur = conn.cursor()
        cur.execute(_EXPERIMENTS_DDL.format(pk=pk))
        cur.execute(_UPLOADS_DDL.format(pk=pk))

        # migrate: add drive_file_id to existing SQLite DBs
        if not USE_PG:
            try:
                cur.execute("ALTER TABLE uploads ADD COLUMN drive_file_id TEXT")
            except Exception:
                pass
            try:
                cur.execute("ALTER TABLE uploads ADD COLUMN filepath TEXT")
            except Exception:
                pass


# ── Experiments ───────────────────────────────────────────────────────────────

def create_experiment(name, client, description, design_values: dict) -> int:
    ph = _ph()
    with _conn() as conn:
        cur = conn.cursor()
        sql = f"INSERT INTO experiments (name,client,description,design_values) VALUES ({ph},{ph},{ph},{ph})"
        if USE_PG:
            sql += " RETURNING id"
            cur.execute(sql, (name, client, description, json.dumps(design_values)))
            return cur.fetchone()["id"]
        else:
            cur.execute(sql, (name, client, description, json.dumps(design_values)))
            return cur.lastrowid


def get_experiments() -> list[dict]:
    with _conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM experiments ORDER BY created_at DESC")
        result = []
        for r in cur.fetchall():
            d = _normalize(dict(r))
            d["design_values"] = json.loads(d["design_values"] or "{}")
            result.append(d)
        return result


def get_experiment(eid: int) -> dict | None:
    ph = _ph()
    with _conn() as conn:
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM experiments WHERE id={ph}", (eid,))
        row = cur.fetchone()
        if not row:
            return None
        d = _normalize(dict(row))
        d["design_values"] = json.loads(d["design_values"] or "{}")
        return d


def update_experiment(eid, name, client, description, design_values: dict):
    ph = _ph()
    with _conn() as conn:
        cur = conn.cursor()
        cur.execute(
            f"UPDATE experiments SET name={ph},client={ph},description={ph},design_values={ph} WHERE id={ph}",
            (name, client, description, json.dumps(design_values), eid),
        )


def delete_experiment(eid):
    ph = _ph()
    with _conn() as conn:
        cur = conn.cursor()
        cur.execute(f"DELETE FROM uploads WHERE experiment_id={ph}", (eid,))
        cur.execute(f"DELETE FROM experiments WHERE id={ph}", (eid,))


# ── Uploads ───────────────────────────────────────────────────────────────────

def save_upload(experiment_id, data_type, filename, filepath, drive_file_id,
                row_count, col_count, columns, date_col, date_min, date_max) -> int:
    ph = _ph()
    sql = f"""INSERT INTO uploads
        (experiment_id,data_type,filename,filepath,drive_file_id,
         row_count,col_count,columns,date_col,date_min,date_max)
        VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})"""
    params = (experiment_id, data_type, filename, filepath, drive_file_id,
              row_count, col_count, json.dumps(columns), date_col, date_min, date_max)
    with _conn() as conn:
        cur = conn.cursor()
        if USE_PG:
            cur.execute(sql + " RETURNING id", params)
            return cur.fetchone()["id"]
        else:
            cur.execute(sql, params)
            return cur.lastrowid


def get_uploads(experiment_id: int = None, data_type: str = None) -> list[dict]:
    conditions, params = ["1=1"], []
    ph = _ph()
    if experiment_id is not None:
        conditions.append(f"experiment_id={ph}"); params.append(experiment_id)
    if data_type is not None:
        conditions.append(f"data_type={ph}"); params.append(data_type)
    with _conn() as conn:
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM uploads WHERE {' AND '.join(conditions)} ORDER BY uploaded_at DESC", params)
        result = []
        for r in cur.fetchall():
            d = _normalize(dict(r))
            d["columns"] = json.loads(d.get("columns") or "[]")
            result.append(d)
        return result


def get_upload(uid: int) -> dict | None:
    ph = _ph()
    with _conn() as conn:
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM uploads WHERE id={ph}", (uid,))
        row = cur.fetchone()
        if not row:
            return None
        d = _normalize(dict(row))
        d["columns"] = json.loads(d.get("columns") or "[]")
        return d


def delete_upload(uid: int):
    ph = _ph()
    with _conn() as conn:
        cur = conn.cursor()
        cur.execute(f"DELETE FROM uploads WHERE id={ph}", (uid,))
