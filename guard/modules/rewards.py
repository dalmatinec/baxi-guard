"""Монеты Бакси за игры модератора. Начисляет Бакси, модератор только сообщает, кому и за что.

    участие   PLAY за каждого в списке, когда игра закончена (если игроков не меньше MIN_PLAYERS)
    победа    WIN ведущий отвечает «победитель» (/win) на сообщение человека
    топ       TOP когда ведущий даёт «+топ»
За сутки Бакси начисляет одному человеку не больше 2000 за игры: что сверху, не начисляется.
Бакси не ответил: начисление ждёт в очереди и уходит позже (тот же номер не начислится дважды)."""

import logging

from guard import db
from guard.modules import baxi

log = logging.getLogger(__name__)

PLAY, WIN, TOP = 100, 500, 500
MIN_PLAYERS = 3        # игра на одного-двух не считается: иначе монеты накручиваются пустыми играми

SCHEMA = """
CREATE TABLE IF NOT EXISTS award_queue (
    ref      TEXT    PRIMARY KEY,
    user_id  INTEGER NOT NULL,
    amount   INTEGER NOT NULL,
    reason   TEXT    NOT NULL DEFAULT '',
    name     TEXT    NOT NULL DEFAULT '',
    ts       INTEGER NOT NULL
);
"""


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    await db.conn().commit()


async def give(user_id: int, amount: int, ref: str, reason: str, name: str = "") -> int:
    """Отправить начисление. Возвращает, сколько Бакси начислил (0: не ответил, ушло в очередь, или потолок)."""
    if not baxi.configured() or amount <= 0:
        return 0
    res = await baxi.award(user_id, amount, ref, reason, name)
    if res is None:
        await db._exec("INSERT OR IGNORE INTO award_queue (ref, user_id, amount, reason, name, ts) "
                       "VALUES (?, ?, ?, ?, ?, ?)", (ref, user_id, amount, reason, name, db.now()))
        return 0
    return int(res.get("given") or 0)


async def flush() -> None:
    """Очередь начислений: раз в минуту из планировщика."""
    if not baxi.configured():
        return
    for r in await db._all("SELECT * FROM award_queue ORDER BY ts LIMIT 50"):
        res = await baxi.award(r["user_id"], r["amount"], r["ref"], r["reason"], r["name"])
        if res is None:
            return   # Бакси всё ещё не отвечает: попробуем позже
        await db._exec("DELETE FROM award_queue WHERE ref = ?", (r["ref"],))


async def game_finished(game: dict, entries: list) -> int:
    """Всем в списке за участие. Возвращает, скольким начислено."""
    users = {e.user_id: e.name for e in entries}
    if len(users) < MIN_PLAYERS:
        return 0
    for uid, name in users.items():
        await give(uid, PLAY, f"play:{game['id']}:{uid}", "участие в игре", name)
    return len(users)


async def winner(game_id: int, user_id: int, name: str) -> int:
    return await give(user_id, WIN, f"win:{game_id}:{user_id}", "победа в игре", name)


async def top(chat_id: int, game_id: int, user_id: int, name: str) -> int:
    """Топ: один раз на игру (или на сутки, если игры нет)."""
    key = game_id or f"day{db.now() // 86400}"
    return await give(user_id, TOP, f"top:{chat_id}:{key}:{user_id}", "топ в игре", name)
