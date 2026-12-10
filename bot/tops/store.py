"""База статуса Топ."""

import time

from bot import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS tops (
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    name        TEXT    NOT NULL DEFAULT '',
    by_id       INTEGER NOT NULL DEFAULT 0,
    ts          REAL    NOT NULL,
    PRIMARY KEY (chat_id, user_id)
);
"""


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    await db.conn().commit()


async def add(chat_id: int, user_id: int, name: str, by_id: int) -> None:
    await db.conn().execute("INSERT OR REPLACE INTO tops (chat_id, user_id, name, by_id, ts) VALUES (?, ?, ?, ?, ?)",
                            (chat_id, user_id, name, by_id, time.time()))
    await db.conn().commit()


async def remove(chat_id: int, user_id: int) -> bool:
    cur = await db.conn().execute("DELETE FROM tops WHERE chat_id = ? AND user_id = ?", (chat_id, user_id))
    await db.conn().commit()
    return cur.rowcount > 0


async def listing(chat_id: int) -> list:
    async with db.conn().execute("SELECT * FROM tops WHERE chat_id = ? ORDER BY ts", (chat_id,)) as cur:
        return await cur.fetchall()


async def ids(chat_id: int) -> set[int]:
    return {r["user_id"] for r in await listing(chat_id)}
