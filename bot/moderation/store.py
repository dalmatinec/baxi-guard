"""База модерации: настройки чатов, предупреждения, журнал действий. Таблицы создаются сами при запуске
(db.connect зовёт init). Общее подключение берём из bot.db."""

import json
import time

from bot import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS mod_settings (
    chat_id     INTEGER PRIMARY KEY,
    data        TEXT    NOT NULL DEFAULT '{}'      -- настройки чата JSON, недостающие берутся из DEFAULTS
);
CREATE TABLE IF NOT EXISTS mod_warns (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    by_id       INTEGER NOT NULL DEFAULT 0,
    reason      TEXT    NOT NULL DEFAULT '',
    ts          REAL    NOT NULL,
    active      INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS mod_warns_user ON mod_warns (chat_id, user_id, active);
CREATE TABLE IF NOT EXISTS mod_actions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    by_id       INTEGER NOT NULL DEFAULT 0,       -- 0: автозащита
    kind        TEXT    NOT NULL,                 -- mute unmute warn unwarn ban unban kick del pin unpin
    until       REAL    NOT NULL DEFAULT 0,       -- 0: навсегда или не про срок
    reason      TEXT    NOT NULL DEFAULT '',
    ts          REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS mod_actions_chat ON mod_actions (chat_id, ts);
"""

JOURNAL_DAYS = 90

# настройки чата по умолчанию. Админ чата меняет их в /settings → 👮 Модерация
DEFAULTS = {
    "warn_limit": 3,          # на каком предупреждении наказание
    "warn_action": "mute24h",  # mute1h | mute24h | kick | ban
    "warn_ttl": 30,           # через сколько дней предупреждение сгорает, 0: никогда
}


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    await db.conn().execute("DELETE FROM mod_actions WHERE ts < ?", (time.time() - JOURNAL_DAYS * 86400,))
    await db.conn().commit()


# ---------- настройки ----------

async def settings(chat_id: int) -> dict:
    async with db.conn().execute("SELECT data FROM mod_settings WHERE chat_id = ?", (chat_id,)) as cur:
        row = await cur.fetchone()
    data = dict(DEFAULTS)
    if row:
        try:
            data.update(json.loads(row[0] or "{}"))
        except ValueError:
            pass
    return data


async def set_setting(chat_id: int, key: str, value) -> None:
    data = await settings(chat_id)
    data[key] = value
    await db.conn().execute("INSERT OR REPLACE INTO mod_settings (chat_id, data) VALUES (?, ?)",
                            (chat_id, json.dumps(data, ensure_ascii=False)))
    await db.conn().commit()


# ---------- предупреждения ----------

def _since(ttl_days: int) -> float:
    return time.time() - ttl_days * 86400 if ttl_days else 0


async def add_warn(chat_id: int, user_id: int, by_id: int, reason: str) -> int:
    cur = await db.conn().execute("INSERT INTO mod_warns (chat_id, user_id, by_id, reason, ts) VALUES (?, ?, ?, ?, ?)",
                                  (chat_id, user_id, by_id, reason, time.time()))
    await db.conn().commit()
    return cur.lastrowid


async def active_warns(chat_id: int, user_id: int, ttl_days: int) -> list:
    async with db.conn().execute(
            "SELECT * FROM mod_warns WHERE chat_id = ? AND user_id = ? AND active = 1 AND ts >= ? ORDER BY id",
            (chat_id, user_id, _since(ttl_days))) as cur:
        return await cur.fetchall()


async def get_warn(warn_id: int):
    async with db.conn().execute("SELECT * FROM mod_warns WHERE id = ?", (warn_id,)) as cur:
        return await cur.fetchone()


async def drop_warn(warn_id: int) -> None:
    await db.conn().execute("UPDATE mod_warns SET active = 0 WHERE id = ?", (warn_id,))
    await db.conn().commit()


async def clear_warns(chat_id: int, user_id: int) -> None:
    await db.conn().execute("UPDATE mod_warns SET active = 0 WHERE chat_id = ? AND user_id = ?", (chat_id, user_id))
    await db.conn().commit()


# ---------- журнал ----------

async def log(chat_id: int, user_id: int, by_id: int, kind: str, until: float = 0, reason: str = "") -> None:
    await db.conn().execute(
        "INSERT INTO mod_actions (chat_id, user_id, by_id, kind, until, reason, ts) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (chat_id, user_id, by_id, kind, until, reason, time.time()))
    await db.conn().commit()


# ---------- поиск людей ----------

async def find_by_username(chat_id: int, username: str):
    """Сначала среди тех, кого бот видел в этом чате, потом в других чатах, потом в личке."""
    u = username.lstrip("@").lower()
    for sql, args in (
            ("SELECT user_id, name, username FROM users WHERE chat_id = ? AND lower(username) = ? "
             "ORDER BY last_seen DESC LIMIT 1", (chat_id, u)),
            ("SELECT user_id, name, username FROM users WHERE lower(username) = ? ORDER BY last_seen DESC LIMIT 1",
             (u,)),
            ("SELECT user_id, name, username FROM dm_users WHERE lower(username) = ? LIMIT 1", (u,))):
        async with db.conn().execute(sql, args) as cur:
            row = await cur.fetchone()
        if row:
            return row
    return None


async def name_of(chat_id: int, user_id: int) -> str:
    """Имя, которое бот запомнил: в этом чате, где угодно или в личке. Пусто, если не видел."""
    for sql, args in (("SELECT name FROM users WHERE chat_id = ? AND user_id = ?", (chat_id, user_id)),
                      ("SELECT name FROM users WHERE user_id = ? ORDER BY last_seen DESC LIMIT 1", (user_id,)),
                      ("SELECT name FROM dm_users WHERE user_id = ?", (user_id,))):
        async with db.conn().execute(sql, args) as cur:
            row = await cur.fetchone()
        if row and row[0]:
            return row[0]
    return ""
