"""SQLite-хранилище: настройки, правила, напоминания, сохранённое, кэш сообщений."""
import sqlite3
import time

from config import DATA_DIR

conn = sqlite3.connect(DATA_DIR / "assistant.db", check_same_thread=False)
conn.row_factory = sqlite3.Row
conn.executescript(
    """
    CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE IF NOT EXISTS rules (
        id INTEGER PRIMARY KEY, keyword TEXT UNIQUE, answer TEXT);
    CREATE TABLE IF NOT EXISTS reminders (
        id INTEGER PRIMARY KEY, text TEXT, due REAL, repeat TEXT, sched_msg_id INTEGER);
    CREATE TABLE IF NOT EXISTS saved (
        id INTEGER PRIMARY KEY, created REAL, chat TEXT, author TEXT, tag TEXT, text TEXT);
    CREATE TABLE IF NOT EXISTS cache (
        msg_id INTEGER, chat_id INTEGER, author TEXT, date REAL, text TEXT, media TEXT,
        PRIMARY KEY (chat_id, msg_id));
    CREATE TABLE IF NOT EXISTS ai_usage (chat_id INTEGER, day TEXT, n INTEGER,
        PRIMARY KEY (chat_id, day));
    CREATE TABLE IF NOT EXISTS ignored (chat_id INTEGER PRIMARY KEY);
    """
)
conn.commit()

DEFAULTS = {
    "away": "off",          # off / on / auto
    "auto_minutes": "30",   # для away=auto: сколько минут без вашей активности
    "away_text": "🤖 Это автоответчик. Сейчас не могу ответить, напишу, как только освобожусь.",
    "ai_reply": "off",      # on: в режиме «нет на месте» отвечает ИИ вместо шаблона
    "antidelete": "on",
    "mark_unread": "on",    # после автоответа помечать чат непрочитанным
    "owner_name": "",       # как автоответчик называет владельца (пусто — имя из Telegram)
}


def get(key: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else DEFAULTS.get(key, "")


def put(key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, value))
    conn.commit()


# --- правила автоответа ---
def add_rule(keyword: str, answer: str) -> None:
    conn.execute("INSERT OR REPLACE INTO rules (keyword, answer) VALUES (?, ?)",
                 (keyword.lower(), answer))
    conn.commit()


def del_rule(keyword: str) -> bool:
    cur = conn.execute("DELETE FROM rules WHERE keyword=?", (keyword.lower(),))
    conn.commit()
    return cur.rowcount > 0


def rules() -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM rules ORDER BY keyword").fetchall()


# --- напоминания ---
def add_reminder(text: str, due: float, repeat: str | None, sched_msg_id: int) -> int:
    cur = conn.execute(
        "INSERT INTO reminders (text, due, repeat, sched_msg_id) VALUES (?, ?, ?, ?)",
        (text, due, repeat, sched_msg_id))
    conn.commit()
    return cur.lastrowid


def reminders() -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM reminders ORDER BY due").fetchall()


def update_reminder(rid: int, due: float, sched_msg_id: int) -> None:
    conn.execute("UPDATE reminders SET due=?, sched_msg_id=? WHERE id=?", (due, sched_msg_id, rid))
    conn.commit()


def del_reminder(rid: int) -> sqlite3.Row | None:
    row = conn.execute("SELECT * FROM reminders WHERE id=?", (rid,)).fetchone()
    conn.execute("DELETE FROM reminders WHERE id=?", (rid,))
    conn.commit()
    return row


def purge_past_reminders() -> None:
    conn.execute("DELETE FROM reminders WHERE repeat IS NULL AND due < ?", (time.time(),))
    conn.commit()


# --- сохранённые сообщения ---
def add_saved(chat: str, author: str, tag: str, text: str) -> int:
    cur = conn.execute("INSERT INTO saved (created, chat, author, tag, text) VALUES (?,?,?,?,?)",
                       (time.time(), chat, author, tag, text))
    conn.commit()
    return cur.lastrowid


def find_saved(query: str) -> list[sqlite3.Row]:
    q = f"%{query.lower()}%"
    return conn.execute(
        "SELECT * FROM saved WHERE lower(text) LIKE ? OR lower(tag) LIKE ? OR lower(author) LIKE ?"
        " ORDER BY created DESC LIMIT 20", (q, q, q)).fetchall()


# --- кэш входящих (для удалённых сообщений) ---
def cache_put(chat_id: int, msg_id: int, author: str, date: float, text: str, media: str | None):
    conn.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?,?,?,?)",
                 (msg_id, chat_id, author, date, text, media))
    conn.commit()


def cache_pop(msg_id: int, chat_id: int | None) -> sqlite3.Row | None:
    if chat_id is None:  # в личках Telegram не сообщает чат, id сообщений там уникальны
        row = conn.execute("SELECT * FROM cache WHERE msg_id=? AND chat_id>0", (msg_id,)).fetchone()
    else:
        row = conn.execute("SELECT * FROM cache WHERE msg_id=? AND chat_id=?",
                           (msg_id, chat_id)).fetchone()
    if row:
        conn.execute("DELETE FROM cache WHERE msg_id=? AND chat_id=?", (row["msg_id"], row["chat_id"]))
        conn.commit()
    return row


def cache_prune(older_than: float) -> list[str]:
    media = [r["media"] for r in conn.execute(
        "SELECT media FROM cache WHERE date<? AND media IS NOT NULL", (older_than,))]
    conn.execute("DELETE FROM cache WHERE date<?", (older_than,))
    conn.commit()
    return media


# --- лимит ИИ-ответов ---
def ai_count_and_inc(chat_id: int, day: str) -> int:
    row = conn.execute("SELECT n FROM ai_usage WHERE chat_id=? AND day=?", (chat_id, day)).fetchone()
    n = (row["n"] if row else 0) + 1
    conn.execute("INSERT OR REPLACE INTO ai_usage VALUES (?,?,?)", (chat_id, day, n))
    conn.commit()
    return n


# --- чаты без автоответа ---
def toggle_ignored(chat_id: int) -> bool:
    if conn.execute("SELECT 1 FROM ignored WHERE chat_id=?", (chat_id,)).fetchone():
        conn.execute("DELETE FROM ignored WHERE chat_id=?", (chat_id,))
        conn.commit()
        return False
    conn.execute("INSERT INTO ignored VALUES (?)", (chat_id,))
    conn.commit()
    return True


def is_ignored(chat_id: int) -> bool:
    return conn.execute("SELECT 1 FROM ignored WHERE chat_id=?", (chat_id,)).fetchone() is not None
