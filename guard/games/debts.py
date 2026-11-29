"""Долги: кому чат должен приз после игры. Рандом не всегда победитель (ещё условия, их проверяет админ),
поэтому победителем человек становится, когда админ записывает ему долг. В этот момент Бакси даёт
ему монеты за победу (rewards.WIN, раз на игру).

  /dolg, «долг» + текст        записать (ответом, @username или ID), дата и время ставятся сами
  /undolg, «-долг»             закрыть: ответом, @username, ID, номером из списка или по тексту
  /dolgi, «долги»              список открытых долгов с номерами

Закрытые долги остаются в базе (кто и когда закрыл). При переносе чата открытые долги переезжают."""

import datetime

from guard import config, db

SCHEMA = """
CREATE TABLE IF NOT EXISTS debts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    name        TEXT    NOT NULL DEFAULT '',
    text        TEXT    NOT NULL DEFAULT '',
    by_id       INTEGER NOT NULL DEFAULT 0,
    game_id     INTEGER NOT NULL DEFAULT 0,
    ts          INTEGER NOT NULL,
    closed_ts   INTEGER NOT NULL DEFAULT 0,
    closed_by   INTEGER NOT NULL DEFAULT 0,
    note        TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS debts_open ON debts (chat_id, closed_ts, ts);
"""
MAX_OPEN = 500          # открытых долгов на чат
GAME_FRESH = 12 * 3600  # долг записан в течение 12 часов после игры: это её победитель


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    await db.conn().commit()


def when(ts: int) -> str:
    return datetime.datetime.fromtimestamp(ts, config.TZ).strftime("%d.%m.%Y %H:%M")


async def add(chat_id: int, user_id: int, name: str, text: str, by_id: int, game_id: int = 0) -> dict | None:
    """Новый долг или None, если открытых уже MAX_OPEN."""
    if len(await open_of(chat_id)) >= MAX_OPEN:
        return None
    now = db.now()
    cur = await db.conn().execute(
        "INSERT INTO debts (chat_id, user_id, name, text, by_id, game_id, ts) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (chat_id, user_id, name[:64], text[:300], by_id, game_id, now))
    await db.conn().commit()
    return await get(cur.lastrowid)


async def get(debt_id: int) -> dict | None:
    return await db._one("SELECT * FROM debts WHERE id = ?", (debt_id,))


async def open_of(chat_id: int, user_id: int | None = None) -> list[dict]:
    """Открытые долги по порядку записи (номер в списке = позиция, с 1)."""
    if user_id is None:
        return await db._all("SELECT * FROM debts WHERE chat_id = ? AND closed_ts = 0 ORDER BY ts, id", (chat_id,))
    return await db._all("SELECT * FROM debts WHERE chat_id = ? AND user_id = ? AND closed_ts = 0 ORDER BY ts, id",
                         (chat_id, user_id))


async def close(debt_id: int, by_id: int, note: str = "") -> None:
    await db._exec("UPDATE debts SET closed_ts = ?, closed_by = ?, note = ? WHERE id = ? AND closed_ts = 0",
                   (db.now(), by_id, note[:200], debt_id))


async def by_number(chat_id: int, n: int) -> dict | None:
    items = await open_of(chat_id)
    return items[n - 1] if 1 <= n <= len(items) else None


async def by_text(chat_id: int, text: str) -> list[dict]:
    q = text.lower().replace("ё", "е").strip()
    return [d for d in await open_of(chat_id) if q and q in (d["text"] + " " + d["name"]).lower().replace("ё", "е")]


async def summary(chat_id: int, user_id: int) -> str:
    """Для профиля: «нет» или «2, последний 30.11.2026 21:05»."""
    items = await open_of(chat_id, user_id)
    if not items:
        return ""
    last = items[-1]
    return f"{len(items)}, последний {when(last['ts'])}" if len(items) > 1 else when(last["ts"])


async def move(src: int, dst: int) -> int:
    """Перенос чата: открытые долги переезжают (не копируются, чтобы не было двух одинаковых)."""
    cur = await db.conn().execute("UPDATE debts SET chat_id = ? WHERE chat_id = ? AND closed_ts = 0", (dst, src))
    return cur.rowcount or 0


def line(n: int, d: dict) -> str:
    from guard import out
    text = f" · {out.esc(d['text'])}" if d["text"] else ""
    return f"{n}. {out.mention(d['user_id'], d['name'])}{text} · {when(d['ts'])}"
