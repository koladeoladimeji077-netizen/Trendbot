import sqlite3
import time
from typing import Optional, Dict, Any, List

DB_PATH = "trendbot.db"

def now_ts() -> int:
    return int(time.time())

def db():
    return sqlite3.connect(DB_PATH, check_same_thread=False)

def init_db():
    con = db()
    cur = con.cursor()

    cur.execute('''
    CREATE TABLE IF NOT EXISTS bookings (
        id TEXT PRIMARY KEY,
        user_id INTEGER,
        username TEXT,
        token_input TEXT,
        slot_type TEXT,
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

    # Used to store the one trending message id
    cur.execute('''
    CREATE TABLE IF NOT EXISTS meta (
        k TEXT PRIMARY KEY,
        v TEXT
    )
    ''')

    con.commit()
    con.close()

def set_meta(k: str, v: str):
    con = db()
    cur = con.cursor()
    cur.execute("INSERT OR REPLACE INTO meta(k,v) VALUES(?,?)", (k, v))
    con.commit()
    con.close()

def get_meta(k: str) -> Optional[str]:
    con = db()
    cur = con.cursor()
    cur.execute("SELECT v FROM meta WHERE k=?", (k,))
    row = cur.fetchone()
    con.close()
    return row[0] if row else None

def create_booking(b: Dict[str, Any]):
    con = db()
    cur = con.cursor()
    cur.execute('''
    INSERT INTO bookings(
        id,user_id,username,token_input,slot_type,hours,price_ton,memo,status,
        created_at,start_at,end_at,paid_tx_hash
    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
    ''', (
        b["id"], b["user_id"], b["username"], b["token_input"],
        b["slot_type"], b["hours"], b["price_ton"], b["memo"],
        b["status"], b["created_at"], b.get("start_at", 0), b.get("end_at", 0),
        b.get("paid_tx_hash", "")
    ))
    con.commit()
    con.close()

def get_booking(booking_id: str) -> Optional[Dict[str, Any]]:
    con = db()
    cur = con.cursor()
    cur.execute("SELECT * FROM bookings WHERE id=?", (booking_id,))
    row = cur.fetchone()
    con.close()
    if not row:
        return None
    cols = [
        "id","user_id","username","token_input","slot_type","hours","price_ton","memo",
        "status","created_at","start_at","end_at","paid_tx_hash"
    ]
    return dict(zip(cols, row))

def update_booking_status(booking_id: str, status: str, start_at: int = 0, end_at: int = 0, tx_hash: str = ""):
    con = db()
    cur = con.cursor()
    cur.execute('''
        UPDATE bookings
        SET status=?, start_at=?, end_at=?, paid_tx_hash=?
        WHERE id=?
    ''', (status, start_at, end_at, tx_hash, booking_id))
    con.commit()
    con.close()

def list_active_bookings() -> List[Dict[str, Any]]:
    con = db()
    cur = con.cursor()
    cur.execute("SELECT * FROM bookings WHERE status='ACTIVE' ORDER BY start_at ASC")
    rows = cur.fetchall()
    con.close()

    cols = [
        "id","user_id","username","token_input","slot_type","hours","price_ton","memo",
        "status","created_at","start_at","end_at","paid_tx_hash"
    ]
    return [dict(zip(cols, r)) for r in rows]

def expire_active_bookings():
    t = now_ts()
    con = db()
    cur = con.cursor()
    cur.execute('''
        UPDATE bookings
        SET status='EXPIRED'
        WHERE status='ACTIVE' AND end_at > 0 AND end_at <= ?
    ''', (t,))
    con.commit()
    con.close()

def expire_pending_bookings(expire_seconds: int):
    t = now_ts()
    con = db()
    cur = con.cursor()
    cur.execute('''
        UPDATE bookings
        SET status='CANCELLED'
        WHERE status='PENDING' AND created_at <= ?
    ''', (t - expire_seconds,))
    con.commit()
    con.close()

def list_pending_by_user(user_id: int) -> List[Dict[str, Any]]:
    con = db()
    cur = con.cursor()
    cur.execute('''
        SELECT * FROM bookings
        WHERE user_id=? AND status='PENDING'
        ORDER BY created_at DESC LIMIT 5
    ''', (user_id,))
    rows = cur.fetchall()
    con.close()

    cols = [
        "id","user_id","username","token_input","slot_type","hours","price_ton","memo",
        "status","created_at","start_at","end_at","paid_tx_hash"
    ]
    return [dict(zip(cols, r)) for r in rows]

# -----------------------------
# SLOT LOCKING HELPERS ✅
# -----------------------------
def count_locked(slot_type: str) -> int:
    """Locked = ACTIVE + PENDING"""
    con = db()
    cur = con.cursor()
    cur.execute('''
        SELECT COUNT(*)
        FROM bookings
        WHERE slot_type=? AND status IN ('ACTIVE','PENDING')
    ''', (slot_type,))
    n = int(cur.fetchone()[0] or 0)
    con.close()
    return n

def earliest_unlock(slot_type: str) -> Optional[int]:
    """When next slot frees (earliest ACTIVE end_at)"""
    con = db()
    cur = con.cursor()
    cur.execute('''
        SELECT MIN(end_at)
        FROM bookings
        WHERE slot_type=? AND status='ACTIVE' AND end_at > 0
    ''', (slot_type,))
    row = cur.fetchone()
    con.close()
    if not row or not row[0]:
        return None
    return int(row[0])

def fmt_wait(end_at: int) -> str:
    s = max(0, end_at - now_ts())
    h = s // 3600
    m = (s % 3600) // 60
    return f"{h}h {m}m"
