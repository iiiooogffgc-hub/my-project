import sqlite3
from pathlib import Path
from datetime import datetime

DB_PATH = Path("/root/ton_bot/tonbot.db")


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def now_str():
    return datetime.utcnow().isoformat(timespec="seconds")


def init_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        user_id INTEGER,
        deal_type TEXT,
        wallet TEXT,
        requested_rub REAL,
        final_rub REAL,
        final_ton REAL,
        pay_url TEXT,
        pay_id TEXT,
        status TEXT NOT NULL DEFAULT 'created',
        success_text TEXT,
        success_detected_at TEXT
    )
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS incoming_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        message_id INTEGER,
        text TEXT
    )
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS rate_cache (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        rate_rub_per_ton REAL,
        updated_at TEXT
    )
    """)
    conn.commit()
    conn.close()


def extract_pay_id(pay_url):
    if not pay_url:
        return None
    marker = "id="
    if marker not in pay_url:
        return None
    tail = pay_url.split(marker, 1)[1]
    return tail.split("&", 1)[0]


def create_payment(user_id, deal_type, wallet, requested_rub, final_rub, final_ton, pay_url):
    pay_id = extract_pay_id(pay_url)
    conn = get_conn()
    cur = conn.cursor()
    ts = now_str()
    cur.execute("""
    INSERT INTO payments (
        created_at, updated_at,
        user_id, deal_type, wallet,
        requested_rub, final_rub, final_ton,
        pay_url, pay_id, status
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        ts, ts, user_id, deal_type, wallet,
        requested_rub, final_rub, final_ton,
        pay_url, pay_id, "created",
    ))
    payment_id = cur.lastrowid
    conn.commit()
    conn.close()
    return payment_id


def log_incoming_message(message_id, text):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO incoming_messages (created_at, message_id, text) VALUES (?, ?, ?)",
        (now_str(), message_id, text),
    )
    conn.commit()
    conn.close()


def mark_payment_success(payment_row_id, success_text):
    conn = get_conn()
    cur = conn.cursor()
    ts = now_str()
    cur.execute("""
    UPDATE payments
    SET status = ?, success_text = ?, success_detected_at = ?, updated_at = ?
    WHERE id = ?
    """, ("paid", success_text, ts, ts, payment_row_id))
    conn.commit()
    conn.close()


def find_unpaid_payment_for_success(wallet, final_ton, tolerance=0.0002):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
    SELECT * FROM payments
    WHERE status = 'created'
      AND wallet = ?
      AND ABS(final_ton - ?) <= ?
    ORDER BY id ASC
    LIMIT 1
    """, (wallet, final_ton, tolerance))
    row = cur.fetchone()
    conn.close()
    return row


def get_user_stats(user_id):
    """Статистика конкретного пользователя — для кнопки Профиль."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
    SELECT deal_type,
           COUNT(*) AS cnt,
           COALESCE(SUM(final_ton), 0) AS ton_sum,
           COALESCE(SUM(final_rub), 0) AS rub_sum
    FROM payments
    WHERE status = 'paid' AND user_id = ?
    GROUP BY deal_type
    """, (user_id,))
    all_time = [dict(x) for x in cur.fetchall()]
    cur.execute("""
    SELECT deal_type,
           COUNT(*) AS cnt,
           COALESCE(SUM(final_ton), 0) AS ton_sum,
           COALESCE(SUM(final_rub), 0) AS rub_sum
    FROM payments
    WHERE status = 'paid'
      AND user_id = ?
      AND strftime('%Y-%m', success_detected_at) = strftime('%Y-%m', 'now')
    GROUP BY deal_type
    """, (user_id,))
    month = [dict(x) for x in cur.fetchall()]
    conn.close()
    return {"all_time": all_time, "month": month}


def get_admin_stats():
    """Общая статистика для админа."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
    SELECT deal_type,
           COUNT(*) AS cnt,
           COALESCE(SUM(final_ton), 0) AS ton_sum,
           COALESCE(SUM(final_rub), 0) AS rub_sum
    FROM payments
    WHERE status = 'paid'
    GROUP BY deal_type
    """)
    all_time = [dict(x) for x in cur.fetchall()]
    cur.execute("""
    SELECT deal_type,
           COUNT(*) AS cnt,
           COALESCE(SUM(final_ton), 0) AS ton_sum,
           COALESCE(SUM(final_rub), 0) AS rub_sum
    FROM payments
    WHERE status = 'paid'
      AND strftime('%Y-%m', success_detected_at) = strftime('%Y-%m', 'now')
    GROUP BY deal_type
    """)
    month = [dict(x) for x in cur.fetchall()]
    conn.close()
    return {"all_time": all_time, "month": month}


def set_rate(rate_rub_per_ton):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
    INSERT INTO rate_cache (id, rate_rub_per_ton, updated_at)
    VALUES (1, ?, ?)
    ON CONFLICT(id) DO UPDATE SET
        rate_rub_per_ton = excluded.rate_rub_per_ton,
        updated_at = excluded.updated_at
    """, (rate_rub_per_ton, now_str()))
    conn.commit()
    conn.close()


def get_rate():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT rate_rub_per_ton, updated_at FROM rate_cache WHERE id = 1")
    row = cur.fetchone()
    conn.close()
    return dict(row) if row else None
