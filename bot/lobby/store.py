"""Игра чата лежит в базе целиком (JSON), чтобы пережить перезапуск бота. В чате одна игра за раз."""

import json

from bot import db
from bot.lobby.logic import Game

SCHEMA = """
CREATE TABLE IF NOT EXISTS lobby_games (
    chat_id     INTEGER PRIMARY KEY,
    data        TEXT    NOT NULL
);
"""
_games: dict[int, Game] = {}
_loaded = False


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    await db.conn().commit()


async def _load() -> None:
    global _loaded
    if _loaded:
        return
    async with db.conn().execute("SELECT chat_id, data FROM lobby_games") as cur:
        for chat_id, data in await cur.fetchall():
            try:
                _games[chat_id] = Game.from_dict(json.loads(data))
            except (ValueError, TypeError):
                pass
    _loaded = True


async def get(chat_id: int) -> Game | None:
    await _load()
    g = _games.get(chat_id)
    return g if g and g.status != "done" else None


async def save(chat_id: int, game: Game) -> None:
    await _load()
    _games[chat_id] = game
    await db.conn().execute("INSERT OR REPLACE INTO lobby_games (chat_id, data) VALUES (?, ?)",
                            (chat_id, json.dumps(game.to_dict(), ensure_ascii=False)))
    await db.conn().commit()


async def finish(chat_id: int) -> None:
    await _load()
    _games.pop(chat_id, None)
    await db.conn().execute("DELETE FROM lobby_games WHERE chat_id = ?", (chat_id,))
    await db.conn().commit()


async def running() -> dict[int, Game]:
    """Все идущие игры: после перезапуска бота заново заводим таймеры ходов."""
    await _load()
    return {cid: g for cid, g in _games.items() if g.status == "run"}
