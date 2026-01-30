import sqlite3
import time
import random
from typing import Optional, Dict, Any, List, Tuple, Callable

import os

DB_PATH = os.path.join(os.path.dirname(__file__), "trendbot.db")

def now_ts() -> int:
    return int(time.time())

def _connect() -> sqlite3.Connection:
    # timeout + WAL greatly reduce "database is locked" under concurrent bot handlers/jobs
    con = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    try:
        con.execute("PRAGMA journal_mode=WAL;")
        con.execute("PRAGMA synchronous=NORMAL;")
        con.execute("PRAGMA busy_timeout=5000;")
    except Exception:
        pass
    return con

def _run_write(fn: Callable[[sqlite3.Connection], None], tries: int = 6) -> None:
    last_err: Exception | None = None
    for i in range(tries):
        con = _connect()
        try:
            fn(con)
            con.commit()
            con.close()
            return
        except sqlite3.OperationalError as e:
            con.close()
            last_err = e
            msg = str(e).lower()
            if "locked" in msg or "busy" in msg:
                # small jittered backoff
                time.sleep(0.15 * (i + 1) + random.random() * 0.15)
                continue
            raise
    if last_err:
        raise last_err

def _run_read(fn: Callable[[sqlite3.Connection], Any]) -> Any:
    con = _connect()
    try:
        return fn(con)
    finally:
        con.close()

def init_db():
    def _w(con: sqlite3.Connection):
        cur = con.cursor()

        cur.execute('''
        CREATE TABLE IF NOT EXISTS bookings (
            id TEXT PRIMARY KEY,
            user_id INTEGER,
            username TEXT,
            token_input TEXT,
            telegram_link TEXT,
            chart_link TEXT,
            slot_type TEXT,
            slot_no INTEGER,
            hours INTEGER,
            price_ton REAL,
            memo TEXT,
            status TEXT,
            created_at INTEGER,
            start_at INTEGER,
            end_at INTEGER,
            paid_tx_hash TEXT
        )
        ''')

        # Simple migration: add missing columns if the DB already exists.
        try:
            cur.execute("PRAGMA table_info(bookings)")
            cols = set([r[1] for r in (cur.fetchall() or [])])
            if "telegram_link" not in cols:
                cur.execute("ALTER TABLE bookings ADD COLUMN telegram_link TEXT")
            if "chart_link" not in cols:
                cur.execute("ALTER TABLE bookings ADD COLUMN chart_link TEXT")
            if "slot_no" not in cols:
                cur.execute("ALTER TABLE bookings ADD COLUMN slot_no INTEGER")
        except Exception:
            pass

        cur.execute('''
        CREATE TABLE IF NOT EXISTS meta (
            k TEXT PRIMARY KEY,
            v TEXT
        )
        ''')
    _run_write(_w)

def set_meta(k: str, v: str):
    def _w(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute("INSERT OR REPLACE INTO meta(k,v) VALUES(?,?)", (k, v))
    _run_write(_w)

def get_meta(k: str) -> Optional[str]:
    def _r(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute("SELECT v FROM meta WHERE k=?", (k,))
        row = cur.fetchone()
        return row[0] if row else None
    return _run_read(_r)

def create_booking(b: Dict[str, Any]):
    def _w(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute('''
        INSERT INTO bookings(
            id,user_id,username,token_input,telegram_link,chart_link,slot_type,slot_no,hours,price_ton,memo,status,
            created_at,start_at,end_at,paid_tx_hash
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ''', (
            b["id"], b["user_id"], b["username"], b["token_input"],
            b.get("telegram_link", "") or "",
            b.get("chart_link", "") or "",
            b["slot_type"], int(b.get("slot_no", 0) or 0), b["hours"], b["price_ton"], b["memo"],
            b["status"], b["created_at"], b.get("start_at", 0), b.get("end_at", 0),
            b.get("paid_tx_hash", "")
        ))
    _run_write(_w)

def get_booking(booking_id: str) -> Optional[Dict[str, Any]]:
    cols = [
        "id","user_id","username","token_input","telegram_link","chart_link","slot_type","slot_no","hours","price_ton","memo",
        "status","created_at","start_at","end_at","paid_tx_hash"
    ]
    def _r(con: sqlite3.Connection):
        cur = con.cursor()
        # IMPORTANT: never use SELECT * here. Older DBs may have different column order
        # (e.g., telegram_link/chart_link added later), which breaks dict(zip(...)).
        cur.execute(
            """
            SELECT
              id,user_id,username,token_input,
              COALESCE(telegram_link,''),
              COALESCE(chart_link,''),
              slot_type,slot_no,hours,price_ton,memo,
              status,created_at,start_at,end_at,paid_tx_hash
            FROM bookings
            WHERE id=?
            """,
            (booking_id,),
        )
        row = cur.fetchone()
        return dict(zip(cols, row)) if row else None
    return _run_read(_r)

def update_booking_status(booking_id: str, status: str, start_at: int = 0, end_at: int = 0, tx_hash: str = ""):
    def _w(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute('''
            UPDATE bookings
            SET status=?, start_at=?, end_at=?, paid_tx_hash=?
            WHERE id=?
        ''', (status, start_at, end_at, tx_hash, booking_id))
    _run_write(_w)


def update_links_for_token(token_input: str, telegram_link: str = "", chart_link: str = ""):
    """Update stored links for all ACTIVE/PENDING bookings of a token."""
    def _w(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute(
            """
            UPDATE bookings
            SET telegram_link=?, chart_link=?
            WHERE token_input=? AND status IN ('ACTIVE','PENDING')
            """,
            (telegram_link or "", chart_link or "", token_input),
        )
    _run_write(_w)

def list_active_bookings() -> List[Dict[str, Any]]:
    cols = [
        "id","user_id","username","token_input","telegram_link","chart_link","slot_type","slot_no","hours","price_ton","memo",
        "status","created_at","start_at","end_at","paid_tx_hash"
    ]
    def _r(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute(
            """
            SELECT
              id,user_id,username,token_input,
              COALESCE(telegram_link,''),
              COALESCE(chart_link,''),
              slot_type,slot_no,hours,price_ton,memo,
              status,created_at,start_at,end_at,paid_tx_hash
            FROM bookings
            WHERE status='ACTIVE'
            ORDER BY start_at ASC
            """
        )
        rows = cur.fetchall()
        return [dict(zip(cols, r)) for r in rows]
    return _run_read(_r)

def expire_active_bookings():
    t = now_ts()
    def _w(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute('''
            UPDATE bookings
            SET status='EXPIRED'
            WHERE status='ACTIVE' AND end_at > 0 AND end_at <= ?
        ''', (t,))
    _run_write(_w)

def expire_pending_bookings(expire_seconds: int):
    t = now_ts()
    def _w(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute('''
            UPDATE bookings
            SET status='CANCELLED'
            WHERE status='PENDING' AND created_at <= ?
        ''', (t - expire_seconds,))
    _run_write(_w)

def list_pending_by_user(user_id: int) -> List[Dict[str, Any]]:
    cols = [
        "id","user_id","username","token_input","telegram_link","chart_link","slot_type","slot_no","hours","price_ton","memo",
        "status","created_at","start_at","end_at","paid_tx_hash"
    ]
    def _r(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute('''
            SELECT
              id,user_id,username,token_input,
              COALESCE(telegram_link,''),
              COALESCE(chart_link,''),
              slot_type,slot_no,hours,price_ton,memo,
              status,created_at,start_at,end_at,paid_tx_hash
            FROM bookings
            WHERE user_id=? AND status='PENDING'
            ORDER BY created_at DESC LIMIT 5
        ''', (user_id,))
        rows = cur.fetchall()
        return [dict(zip(cols, r)) for r in rows]
    return _run_read(_r)


def get_locked_by_slot(slot_no: int) -> Optional[Dict[str, Any]]:
    """Return ACTIVE/PENDING booking occupying a fixed slot_no."""
    cols = [
        "id","user_id","username","token_input","telegram_link","chart_link","slot_type","slot_no","hours","price_ton","memo",
        "status","created_at","start_at","end_at","paid_tx_hash"
    ]
    def _r(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute(
            """
            SELECT
              id,user_id,username,token_input,
              COALESCE(telegram_link,''),
              COALESCE(chart_link,''),
              slot_type,slot_no,hours,price_ton,memo,
              status,created_at,start_at,end_at,paid_tx_hash
            FROM bookings
            WHERE slot_no=? AND status IN ('ACTIVE','PENDING')
            ORDER BY start_at DESC LIMIT 1
            """,
            (int(slot_no),),
        )
        row = cur.fetchone()
        return dict(zip(cols, row)) if row else None
    return _run_read(_r)


def update_booking_times(booking_id: str, start_at: int, end_at: int):
    def _w(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute(
            """
            UPDATE bookings
            SET start_at=?, end_at=?, status='ACTIVE'
            WHERE id=?
            """,
            (int(start_at), int(end_at), booking_id),
        )
    _run_write(_w)


def expire_booking(booking_id: str):
    def _w(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute("UPDATE bookings SET status='EXPIRED' WHERE id=?", (booking_id,))
    _run_write(_w)

# -----------------------------
# SLOT LOCKING HELPERS ✅
# -----------------------------
def count_locked(slot_type: str) -> int:
    """Locked = ACTIVE + PENDING"""
    def _r(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute('''
            SELECT COUNT(*)
            FROM bookings
            WHERE slot_type=? AND status IN ('ACTIVE','PENDING')
        ''', (slot_type,))
        return int(cur.fetchone()[0] or 0)
    return _run_read(_r)

def earliest_unlock(slot_type: str) -> Optional[int]:
    """When next slot frees (earliest ACTIVE end_at)"""
    def _r(con: sqlite3.Connection):
        cur = con.cursor()
        cur.execute('''
            SELECT MIN(end_at)
            FROM bookings
            WHERE slot_type=? AND status='ACTIVE' AND end_at > 0
        ''', (slot_type,))
        row = cur.fetchone()
        if not row or not row[0]:
            return None
        return int(row[0])
    return _run_read(_r)

def fmt_wait(end_at: int) -> str:
    s = max(0, end_at - now_ts())
    h = s // 3600
    m = (s % 3600) // 60
    return f"{h}h {m}m"
