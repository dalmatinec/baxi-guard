"""Хранение экономики в общей базе. Кошелёк, семья, дом и животные общие на человека во всех чатах:
в личке и в любом чате видно одно и то же.
Топы в чате считаются среди тех, кого бот видел в этом чате (таблица users)."""

import time

import aiosqlite

from bot.db import conn

SCHEMA = """
CREATE TABLE IF NOT EXISTS eco_users (
    user_id     INTEGER PRIMARY KEY,
    name        TEXT    NOT NULL DEFAULT '',
    coins       INTEGER NOT NULL DEFAULT 0,
    xp          INTEGER NOT NULL DEFAULT 0,
    level       INTEGER NOT NULL DEFAULT 1,
    last_award  REAL    NOT NULL DEFAULT 0,      -- когда последний раз дали опыт за сообщение
    bonus_day   TEXT    NOT NULL DEFAULT '',     -- день последнего бонуса
    streak      INTEGER NOT NULL DEFAULT 0,      -- сколько дней подряд забирал бонус
    earned      INTEGER NOT NULL DEFAULT 0,      -- всего заработано монет (для статистики)
    created     REAL    NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS eco_users_coins ON eco_users (coins DESC);

-- ранг в каждом чате отдельно: опыт за сообщения именно в этом чате
CREATE TABLE IF NOT EXISTS eco_chat (
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    name        TEXT    NOT NULL DEFAULT '',
    xp          INTEGER NOT NULL DEFAULT 0,
    level       INTEGER NOT NULL DEFAULT 1,
    last_award  REAL    NOT NULL DEFAULT 0,
    PRIMARY KEY (chat_id, user_id)
);
CREATE INDEX IF NOT EXISTS eco_chat_xp ON eco_chat (chat_id, xp DESC);

CREATE TABLE IF NOT EXISTS eco_pets (
    user_id     INTEGER PRIMARY KEY,
    owner       TEXT    NOT NULL DEFAULT '',
    species     TEXT    NOT NULL,                -- ключ из catalog.PETS
    name        TEXT    NOT NULL DEFAULT '',     -- кличка
    xp          INTEGER NOT NULL DEFAULT 0,
    satiety     REAL    NOT NULL DEFAULT 80,     -- сытость 0-100, падает со временем
    fed_at      REAL    NOT NULL DEFAULT 0,      -- когда считали сытость в последний раз
    fed_by      TEXT    NOT NULL DEFAULT '',     -- кто кормил последним и чем: Иван · Лосось 🍣
    warned      INTEGER NOT NULL DEFAULT 0,      -- уже написали хозяину, что питомец проголодался
    created     REAL    NOT NULL
);

-- Жизнь: дети пары (видны у обоих родителей) и животные (у хозяина)
CREATE TABLE IF NOT EXISTS eco_kids (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    parent1     INTEGER NOT NULL,
    parent2     INTEGER NOT NULL,
    name        TEXT    NOT NULL DEFAULT '',
    gender      TEXT    NOT NULL DEFAULT 'm',
    born        REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS eco_kids_p1 ON eco_kids (parent1);
CREATE INDEX IF NOT EXISTS eco_kids_p2 ON eco_kids (parent2);
CREATE TABLE IF NOT EXISTS eco_animals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id    INTEGER NOT NULL,
    species     TEXT    NOT NULL,                -- ключ из catalog.LIFE_PETS
    name        TEXT    NOT NULL DEFAULT '',
    price       INTEGER NOT NULL DEFAULT 0,      -- за сколько купили (продажа 70% от этого)
    created     REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS eco_animals_owner ON eco_animals (owner_id);
-- браки свои в каждом чате: по строке на каждого из двоих (так легко искать с любой стороны)
CREATE TABLE IF NOT EXISTS eco_marriages (
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    spouse      INTEGER NOT NULL,
    since       REAL    NOT NULL,
    PRIMARY KEY (chat_id, user_id)
);
CREATE INDEX IF NOT EXISTS eco_marriages_user ON eco_marriages (user_id);
-- ждут ребёнка: через 9 часов родится (или раньше, если ускорили за 💵)
CREATE TABLE IF NOT EXISTS eco_births (
    chat_id     INTEGER NOT NULL,
    p1          INTEGER NOT NULL,
    p2          INTEGER NOT NULL,
    due         REAL    NOT NULL,
    thread      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (chat_id, p1, p2)
);
"""

# новые поля кошелька: пол, брак, дом (покупатель владеет домом), оформление профиля
WALLET_COLUMNS = {
    "gender": "TEXT NOT NULL DEFAULT ''",          # m / f / '' (ещё не выбрал)
    "spouse": "INTEGER NOT NULL DEFAULT 0",
    "married_at": "REAL NOT NULL DEFAULT 0",
    "house": "TEXT NOT NULL DEFAULT ''",           # ключ из catalog.HOUSES
    "house_price": "INTEGER NOT NULL DEFAULT 0",   # за сколько купил
    "sticker": "TEXT NOT NULL DEFAULT ''",         # file_id стикера профиля
    "about": "TEXT NOT NULL DEFAULT ''",
    "title": "TEXT NOT NULL DEFAULT ''",
    "badge": "TEXT NOT NULL DEFAULT ''",
    "job": "TEXT NOT NULL DEFAULT ''",             # профессия (catalog.JOBS)
    "job_set": "REAL NOT NULL DEFAULT 0",          # когда выбрал (сменить можно раз в сутки)
    "job_shifts": "INTEGER NOT NULL DEFAULT 0",    # стаж: смен в этой профессии
    "last_work": "REAL NOT NULL DEFAULT 0",        # последняя смена (раз в 4 часа)
    "last_bet": "REAL NOT NULL DEFAULT 0",         # последняя ставка (пауза 10 секунд)
    "last_rob": "REAL NOT NULL DEFAULT 0",         # последнее ограбление (пауза из настроек)
}

_IN_CHAT = "user_id IN (SELECT user_id FROM users WHERE chat_id = ?)"


async def init() -> None:
    await conn().executescript(SCHEMA)
    async with conn().execute("PRAGMA table_info(eco_users)") as cur:
        have = {r[1] for r in await cur.fetchall()}
    for col, ddl in WALLET_COLUMNS.items():
        if col not in have:
            await conn().execute(f"ALTER TABLE eco_users ADD COLUMN {col} {ddl}")
    async with conn().execute("PRAGMA table_info(eco_kids)") as cur:
        if "chat_id" not in {r[1] for r in await cur.fetchall()}:
            await conn().execute("ALTER TABLE eco_kids ADD COLUMN chat_id INTEGER NOT NULL DEFAULT 0")
    await conn().commit()


# ---------- кошелёк ----------

async def wallet(user_id: int, name: str = "") -> aiosqlite.Row:
    await conn().execute("INSERT OR IGNORE INTO eco_users (user_id, name, created) VALUES (?, ?, ?)",
                         (user_id, name, time.time()))
    if name:
        await conn().execute("UPDATE eco_users SET name = ? WHERE user_id = ? AND name != ?", (name, user_id, name))
    await conn().commit()
    async with conn().execute("SELECT * FROM eco_users WHERE user_id = ?", (user_id,)) as cur:
        return await cur.fetchone()


async def update_wallet(user_id: int, **fields) -> None:
    sets = ", ".join(f"{k} = ?" for k in fields)
    await conn().execute(f"UPDATE eco_users SET {sets} WHERE user_id = ?", (*fields.values(), user_id))
    await conn().commit()


async def add_coins(user_id: int, amount: int, name: str = "") -> int:
    """Прибавляет (или отнимает) монеты. Возвращает новый баланс."""
    await wallet(user_id, name)
    await conn().execute("UPDATE eco_users SET coins = MAX(0, coins + ?), earned = earned + MAX(0, ?) "
                         "WHERE user_id = ?", (amount, amount, user_id))
    await conn().commit()
    return (await wallet(user_id))["coins"]


async def spend(user_id: int, amount: int) -> bool:
    """Списывает монеты, только если их хватает (одним запросом, без гонок)."""
    cur = await conn().execute("UPDATE eco_users SET coins = coins - ? WHERE user_id = ? AND coins >= ?",
                               (amount, user_id, amount))
    await conn().commit()
    return cur.rowcount > 0


# ---------- ранг в чате ----------

async def chat_rank(chat_id: int, user_id: int, name: str = "") -> aiosqlite.Row:
    await conn().execute("INSERT OR IGNORE INTO eco_chat (chat_id, user_id, name) VALUES (?, ?, ?)",
                         (chat_id, user_id, name))
    if name:
        await conn().execute("UPDATE eco_chat SET name = ? WHERE chat_id = ? AND user_id = ? AND name != ?",
                             (name, chat_id, user_id, name))
    await conn().commit()
    async with conn().execute("SELECT * FROM eco_chat WHERE chat_id = ? AND user_id = ?", (chat_id, user_id)) as cur:
        return await cur.fetchone()


async def update_chat_rank(chat_id: int, user_id: int, **fields) -> None:
    sets = ", ".join(f"{k} = ?" for k in fields)
    await conn().execute(f"UPDATE eco_chat SET {sets} WHERE chat_id = ? AND user_id = ?",
                         (*fields.values(), chat_id, user_id))
    await conn().commit()


async def chat_rank_top(chat_id: int, limit: int = 10) -> list[aiosqlite.Row]:
    async with conn().execute("SELECT * FROM eco_chat WHERE chat_id = ? AND xp > 0 ORDER BY xp DESC LIMIT ?",
                              (chat_id, limit)) as cur:
        return list(await cur.fetchall())


async def chat_rank_place(chat_id: int, user_id: int) -> tuple[int, int]:
    """(место в чате, сколько всего с рангом)."""
    async with conn().execute(
            "SELECT (SELECT COUNT(*) FROM eco_chat o WHERE o.chat_id = e.chat_id AND o.xp > e.xp) + 1, "
            "(SELECT COUNT(*) FROM eco_chat o WHERE o.chat_id = e.chat_id AND o.xp > 0) "
            "FROM eco_chat e WHERE e.chat_id = ? AND e.user_id = ?", (chat_id, user_id)) as cur:
        row = await cur.fetchone()
    return (row[0], row[1]) if row else (0, 0)


async def my_chat_ranks(user_id: int, limit: int = 8) -> list[aiosqlite.Row]:
    """Ранги человека во всех чатах (для профиля в личке)."""
    async with conn().execute(
            "SELECT e.chat_id, e.xp, e.level, COALESCE(c.title, '') AS title FROM eco_chat e "
            "LEFT JOIN chats c ON c.chat_id = e.chat_id WHERE e.user_id = ? AND e.xp > 0 "
            "ORDER BY e.xp DESC LIMIT ?", (user_id, limit)) as cur:
        return list(await cur.fetchall())


async def global_top(limit: int = 10) -> list[aiosqlite.Row]:
    async with conn().execute("SELECT * FROM eco_users WHERE xp > 0 ORDER BY xp DESC LIMIT ?", (limit,)) as cur:
        return list(await cur.fetchall())


async def global_place(user_id: int) -> int:
    async with conn().execute("SELECT COUNT(*) + 1 FROM eco_users WHERE xp > (SELECT xp FROM eco_users "
                              "WHERE user_id = ?)", (user_id,)) as cur:
        return (await cur.fetchone())[0]


async def rich_top(chat_id: int, limit: int = 10) -> list[aiosqlite.Row]:
    async with conn().execute(f"SELECT * FROM eco_users WHERE {_IN_CHAT} AND coins > 0 ORDER BY coins DESC LIMIT ?",
                              (chat_id, limit)) as cur:
        return list(await cur.fetchall())


async def level_top(chat_id: int, limit: int = 10) -> list[aiosqlite.Row]:
    async with conn().execute(f"SELECT * FROM eco_users WHERE {_IN_CHAT} AND xp > 0 ORDER BY xp DESC LIMIT ?",
                              (chat_id, limit)) as cur:
        return list(await cur.fetchall())


async def totals() -> dict:
    """Для админки: сколько людей с монетами, сколько монет и питомцев всего."""
    async with conn().execute("SELECT COUNT(*), COALESCE(SUM(coins), 0) FROM eco_users") as cur:
        people, coins = await cur.fetchone()
    async with conn().execute("SELECT COUNT(*) FROM eco_animals") as cur:
        pets = (await cur.fetchone())[0]
    return {"people": people, "coins": coins, "pets": pets}


# ---------- питомцы ----------

async def pet(user_id: int) -> aiosqlite.Row | None:
    async with conn().execute("SELECT * FROM eco_pets WHERE user_id = ?", (user_id,)) as cur:
        return await cur.fetchone()


async def set_pet(user_id: int, owner: str, species: str, name: str) -> None:
    """Новый питомец (старый заменяется: это апгрейд)."""
    now = time.time()
    await conn().execute("INSERT OR REPLACE INTO eco_pets (user_id, owner, species, name, xp, satiety, fed_at, created) "
                         "VALUES (?, ?, ?, ?, 0, 80, ?, ?)", (user_id, owner, species, name, now, now))
    await conn().commit()


async def update_pet(user_id: int, **fields) -> None:
    sets = ", ".join(f"{k} = ?" for k in fields)
    await conn().execute(f"UPDATE eco_pets SET {sets} WHERE user_id = ?", (*fields.values(), user_id))
    await conn().commit()


async def delete_pet(user_id: int) -> None:
    await conn().execute("DELETE FROM eco_pets WHERE user_id = ?", (user_id,))
    await conn().commit()


async def pets_in_chat(chat_id: int) -> list[aiosqlite.Row]:
    async with conn().execute(f"SELECT * FROM eco_pets WHERE {_IN_CHAT}", (chat_id,)) as cur:
        return list(await cur.fetchall())


async def all_pets() -> list[aiosqlite.Row]:
    async with conn().execute("SELECT * FROM eco_pets") as cur:
        return list(await cur.fetchall())


# ---------- Жизнь ----------

async def kids_of(user_id: int) -> list[aiosqlite.Row]:
    async with conn().execute("SELECT * FROM eco_kids WHERE parent1 = ? OR parent2 = ? ORDER BY born",
                              (user_id, user_id)) as cur:
        return list(await cur.fetchall())


async def add_kid(p1: int, p2: int, gender: str, name: str = "") -> int:
    cur = await conn().execute("INSERT INTO eco_kids (parent1, parent2, name, gender, born) VALUES (?, ?, ?, ?, ?)",
                               (p1, p2, name, gender, time.time()))
    await conn().commit()
    return cur.lastrowid


async def kid(kid_id: int) -> aiosqlite.Row | None:
    async with conn().execute("SELECT * FROM eco_kids WHERE id = ?", (kid_id,)) as cur:
        return await cur.fetchone()


async def name_kid(kid_id: int, name: str) -> None:
    await conn().execute("UPDATE eco_kids SET name = ? WHERE id = ?", (name, kid_id))
    await conn().commit()


async def delete_kids(a: int, b: int) -> int:
    cur = await conn().execute("DELETE FROM eco_kids WHERE (parent1 = ? AND parent2 = ?) OR (parent1 = ? AND parent2 = ?)",
                               (a, b, b, a))
    await conn().commit()
    return cur.rowcount


async def animals_of(*owners: int) -> list[aiosqlite.Row]:
    owners = [o for o in owners if o]
    if not owners:
        return []
    marks = ",".join("?" * len(owners))
    async with conn().execute(f"SELECT * FROM eco_animals WHERE owner_id IN ({marks}) ORDER BY created",
                              owners) as cur:
        return list(await cur.fetchall())


async def add_animal(owner_id: int, species: str, name: str, price: int) -> int:
    cur = await conn().execute("INSERT INTO eco_animals (owner_id, species, name, price, created) VALUES (?, ?, ?, ?, ?)",
                               (owner_id, species, name, price, time.time()))
    await conn().commit()
    return cur.lastrowid


async def animal(animal_id: int) -> aiosqlite.Row | None:
    async with conn().execute("SELECT * FROM eco_animals WHERE id = ?", (animal_id,)) as cur:
        return await cur.fetchone()


async def name_animal(animal_id: int, name: str) -> None:
    await conn().execute("UPDATE eco_animals SET name = ? WHERE id = ?", (name, animal_id))
    await conn().commit()


async def delete_animal(animal_id: int) -> None:
    await conn().execute("DELETE FROM eco_animals WHERE id = ?", (animal_id,))
    await conn().commit()


async def delete_animals(*owners: int) -> int:
    n = 0
    for o in owners:
        cur = await conn().execute("DELETE FROM eco_animals WHERE owner_id = ?", (o,))
        n += cur.rowcount
    await conn().commit()
    return n


async def life_totals() -> dict:
    async with conn().execute("SELECT COUNT(*) FROM eco_users WHERE spouse != 0") as cur:
        married = (await cur.fetchone())[0] // 2
    async with conn().execute("SELECT COUNT(*) FROM eco_kids") as cur:
        kids = (await cur.fetchone())[0]
    async with conn().execute("SELECT COUNT(*) FROM eco_animals") as cur:
        animals = (await cur.fetchone())[0]
    async with conn().execute("SELECT COUNT(*) FROM eco_users WHERE house != ''") as cur:
        houses = (await cur.fetchone())[0]
    return {"married": married, "kids": kids, "animals": animals, "houses": houses}


# ---------- браки по чатам ----------

def _pair(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


async def marriage(chat_id: int, user_id: int) -> aiosqlite.Row | None:
    async with conn().execute("SELECT * FROM eco_marriages WHERE chat_id = ? AND user_id = ?",
                              (chat_id, user_id)) as cur:
        return await cur.fetchone()


async def marry(chat_id: int, a: int, b: int) -> None:
    now = time.time()
    await conn().executemany("INSERT OR REPLACE INTO eco_marriages (chat_id, user_id, spouse, since) VALUES (?, ?, ?, ?)",
                             [(chat_id, a, b, now), (chat_id, b, a, now)])
    await conn().commit()


async def unmarry(chat_id: int, a: int, b: int) -> None:
    await conn().execute("DELETE FROM eco_marriages WHERE chat_id = ? AND user_id IN (?, ?)", (chat_id, a, b))
    p1, p2 = _pair(a, b)
    await conn().execute("DELETE FROM eco_births WHERE chat_id = ? AND p1 = ? AND p2 = ?", (chat_id, p1, p2))
    await conn().execute("DELETE FROM eco_kids WHERE chat_id = ? AND ((parent1 = ? AND parent2 = ?) OR "
                         "(parent1 = ? AND parent2 = ?))", (chat_id, a, b, b, a))
    await conn().commit()


async def marriages_of(user_id: int) -> list[aiosqlite.Row]:
    """Все браки человека по чатам (для профиля в личке)."""
    async with conn().execute(
            "SELECT m.chat_id, m.spouse, m.since, COALESCE(c.title, '') AS title, COALESCE(u.name, '') AS spouse_name "
            "FROM eco_marriages m LEFT JOIN chats c ON c.chat_id = m.chat_id "
            "LEFT JOIN eco_users u ON u.user_id = m.spouse WHERE m.user_id = ? ORDER BY m.since", (user_id,)) as cur:
        return list(await cur.fetchall())


async def marriages_top(chat_id: int | None, limit: int = 10) -> list[aiosqlite.Row]:
    """Самые долгие браки: в чате или во всех чатах (каждый брак один раз)."""
    where, args = ("m.chat_id = ? AND", (chat_id,)) if chat_id else ("", ())
    async with conn().execute(
            f"SELECT m.chat_id, m.user_id AS a, m.spouse AS b, m.since, COALESCE(ua.name, '') AS a_name, "
            f"COALESCE(ub.name, '') AS b_name, COALESCE(c.title, '') AS title, "
            f"(SELECT COUNT(*) FROM eco_kids k WHERE k.chat_id = m.chat_id AND ((k.parent1 = m.user_id AND "
            f"k.parent2 = m.spouse) OR (k.parent1 = m.spouse AND k.parent2 = m.user_id))) AS kids "
            f"FROM eco_marriages m LEFT JOIN eco_users ua ON ua.user_id = m.user_id "
            f"LEFT JOIN eco_users ub ON ub.user_id = m.spouse LEFT JOIN chats c ON c.chat_id = m.chat_id "
            f"WHERE {where} m.user_id < m.spouse ORDER BY m.since LIMIT ?", (*args, limit)) as cur:
        return list(await cur.fetchall())


async def chat_kids(chat_id: int, a: int, b: int) -> list[aiosqlite.Row]:
    async with conn().execute("SELECT * FROM eco_kids WHERE chat_id = ? AND ((parent1 = ? AND parent2 = ?) OR "
                              "(parent1 = ? AND parent2 = ?)) ORDER BY born", (chat_id, a, b, b, a)) as cur:
        return list(await cur.fetchall())


async def add_chat_kid(chat_id: int, a: int, b: int, gender: str) -> int:
    cur = await conn().execute("INSERT INTO eco_kids (parent1, parent2, name, gender, born, chat_id) "
                               "VALUES (?, ?, '', ?, ?, ?)", (a, b, gender, time.time(), chat_id))
    await conn().commit()
    return cur.lastrowid


async def unnamed_kid(chat_id: int, a: int, b: int) -> aiosqlite.Row | None:
    async with conn().execute("SELECT * FROM eco_kids WHERE chat_id = ? AND name = '' AND ((parent1 = ? AND parent2 = ?) "
                              "OR (parent1 = ? AND parent2 = ?)) ORDER BY born DESC LIMIT 1",
                              (chat_id, a, b, b, a)) as cur:
        return await cur.fetchone()


# ---------- ждут ребёнка ----------

async def birth(chat_id: int, a: int, b: int) -> aiosqlite.Row | None:
    p1, p2 = _pair(a, b)
    async with conn().execute("SELECT * FROM eco_births WHERE chat_id = ? AND p1 = ? AND p2 = ?",
                              (chat_id, p1, p2)) as cur:
        return await cur.fetchone()


async def add_birth(chat_id: int, a: int, b: int, due: float, thread: int = 0) -> None:
    p1, p2 = _pair(a, b)
    await conn().execute("INSERT OR REPLACE INTO eco_births (chat_id, p1, p2, due, thread) VALUES (?, ?, ?, ?, ?)",
                         (chat_id, p1, p2, due, thread))
    await conn().commit()


async def set_birth_due(chat_id: int, a: int, b: int, due: float) -> None:
    p1, p2 = _pair(a, b)
    await conn().execute("UPDATE eco_births SET due = ? WHERE chat_id = ? AND p1 = ? AND p2 = ?", (due, chat_id, p1, p2))
    await conn().commit()


async def due_births(now: float) -> list[aiosqlite.Row]:
    async with conn().execute("SELECT * FROM eco_births WHERE due <= ?", (now,)) as cur:
        return list(await cur.fetchall())


async def delete_birth(chat_id: int, p1: int, p2: int) -> None:
    await conn().execute("DELETE FROM eco_births WHERE chat_id = ? AND p1 = ? AND p2 = ?", (chat_id, p1, p2))
    await conn().commit()
