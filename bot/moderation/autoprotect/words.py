"""Стоп-слова: свои у каждого чата (chat_id) и общие на все чаты (chat_id = 0, задаёт владелец в /admin).
Скам-фразы для антиспама: общие, владелец дополняет в /admin, по умолчанию из logic.DEFAULT_SCAM."""

from bot import db
from bot.moderation.autoprotect.logic import DEFAULT_SCAM

SCHEMA = """
CREATE TABLE IF NOT EXISTS mod_words (
    chat_id     INTEGER NOT NULL,                 -- 0: общие для всех чатов
    word        TEXT    NOT NULL,
    PRIMARY KEY (chat_id, word)
);
"""
_cache: dict[int, list[str]] = {}


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    await db.conn().commit()


async def words(chat_id: int) -> list[str]:
    if chat_id not in _cache:
        async with db.conn().execute("SELECT word FROM mod_words WHERE chat_id = ? ORDER BY word", (chat_id,)) as cur:
            _cache[chat_id] = [r[0] for r in await cur.fetchall()]
    return _cache[chat_id]


async def all_for(chat_id: int) -> list[str]:
    return await words(chat_id) + await words(0)


async def add(chat_id: int, items: list[str]) -> int:
    clean = [w.strip().lower()[:60] for w in items if w.strip()]
    await db.conn().executemany("INSERT OR IGNORE INTO mod_words (chat_id, word) VALUES (?, ?)",
                                [(chat_id, w) for w in clean])
    await db.conn().commit()
    _cache.pop(chat_id, None)
    return len(clean)


async def remove(chat_id: int, word: str) -> None:
    await db.conn().execute("DELETE FROM mod_words WHERE chat_id = ? AND word = ?", (chat_id, word))
    await db.conn().commit()
    _cache.pop(chat_id, None)


async def scam_phrases() -> list[str]:
    own = await db.kv_get("mod_scam")
    return [p.strip() for p in own.split("\n") if p.strip()] if own else list(DEFAULT_SCAM)
