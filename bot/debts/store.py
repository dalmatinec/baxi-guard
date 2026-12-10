"""База долгов. Закрытый долг не удаляется, а помечается неактивным: видно в истории."""

import time

from bot import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS debts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    name        TEXT    NOT NULL DEFAULT '',
    what        TEXT    NOT NULL,
    by_id       INTEGER NOT NULL DEFAULT 0,
    ts          REAL    NOT NULL,
    closed      REAL    NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS debts_chat ON debts (chat_id, closed);
CREATE INDEX IF NOT EXISTS debts_user ON debts (chat_id, user_id, closed);
"""


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    await db.conn().commit()


async def add(chat_id: int, user_id: int, name: str, what: str, by_id: int) -> None:
    await db.conn().execute("INSERT INTO debts (chat_id, user_id, name, what, by_id, ts) VALUES (?, ?, ?, ?, ?, ?)",
                            (chat_id, user_id, name, what, by_id, time.time()))
    await db.conn().commit()


async def open_of(chat_id: int, user_id: int) -> list:
    async with db.conn().execute("SELECT * FROM debts WHERE chat_id = ? AND user_id = ? AND closed = 0 ORDER BY ts",
                                 (chat_id, user_id)) as cur:
        return await cur.fetchall()


async def close_all(chat_id: int, user_id: int) -> None:
    await db.conn().execute("UPDATE debts SET closed = ? WHERE chat_id = ? AND user_id = ? AND closed = 0",
                            (time.time(), chat_id, user_id))
    await db.conn().commit()


async def open_in_chat(chat_id: int) -> list:
    async with db.conn().execute("SELECT * FROM debts WHERE chat_id = ? AND closed = 0 ORDER BY user_id, ts",
                                 (chat_id,)) as cur:
        return await cur.fetchall()


async def debtors(chat_id: int) -> set[int]:
    async with db.conn().execute("SELECT DISTINCT user_id FROM debts WHERE chat_id = ? AND closed = 0",
                                 (chat_id,)) as cur:
        return {r[0] for r in await cur.fetchall()}
