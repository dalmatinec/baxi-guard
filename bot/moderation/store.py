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
CREATE TABLE IF NOT EXISTS mod_people (
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    kind        TEXT    NOT NULL,                 -- wl: белый список, fwd: можно пересылать
    by_id       INTEGER NOT NULL DEFAULT 0,
    ts          REAL    NOT NULL,
    PRIMARY KEY (chat_id, user_id, kind)
);
CREATE TABLE IF NOT EXISTS mod_strikes (
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    kind        TEXT    NOT NULL,                 -- fwd: пересылки без разрешения
    ts          REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS mod_strikes_user ON mod_strikes (chat_id, user_id, kind, ts);
CREATE INDEX IF NOT EXISTS mod_strikes_ts ON mod_strikes (ts);
CREATE INDEX IF NOT EXISTS mod_actions_ts ON mod_actions (ts);
CREATE INDEX IF NOT EXISTS mod_people_kind ON mod_people (chat_id, kind);
-- поиск цели по @username: без индекса это проход по всей таблице людей
CREATE INDEX IF NOT EXISTS users_uname ON users (lower(username));
CREATE INDEX IF NOT EXISTS dm_users_uname ON dm_users (lower(username));
"""

JOURNAL_DAYS = 90

# настройки чата по умолчанию. Админ чата меняет их в /settings → 👮 Модерация
DEFAULTS = {
    "warn_limit": 3,          # на каком предупреждении наказание
    "warn_action": "mute24h",  # mute1h | mute24h | kick | ban
    "warn_ttl": 30,           # через сколько дней предупреждение сгорает, 0: никогда
    "fwd_on": False,          # 📨 пересылки: удалять любые пересылки без разрешения
    "fwd_limit": 3,           # на какой пересылке за сутки мут
    "fwd_mute": 3600,         # срок мута за пересылки, сек
    "spam_on": False,         # 🧹 антиспам: ссылки, приглашения, кнопки, скам-фразы
    "spam_action": "warn",    # delete | warn | mute | ban
    "spam_links": True,       # ссылки на сайты удалять у всех (выкл: только у новичков)
    "spam_domains": [],       # разрешённые сайты чата
    "spam_newbie_h": 24,      # новичкам столько часов любая ссылка удаляется, 0: без строгости
    "stop_on": False,         # 🚫 стоп-слова
    "stop_action": "delete",  # delete | warn | mute
    "flood_on": False,        # 🌊 антифлуд: больше 5 сообщений за 10 сек или 3 одинаковых подряд
    "flood_mute": 1800,
    "svc_join": False, "svc_left": False, "svc_pin": False, "svc_photo": False, "svc_title": False,   # служебные
    "attack_auto": False,     # 🛡 сам включать режим атаки при набеге
    "attack_until": 0,        # до какого времени режим атаки включён
    "attack_min": 30,
    "notice_ttl": 30,         # через сколько сек исчезают уведомления автозащиты, 0: не исчезают
    "log_chat": 0,            # 📜 куда слать журнал, 0: никуда
    "trig_reply": True,       # 📝 обычный триггер присылать ответом на сообщение со словом
    "game_roul": True,        # 🎰 рулетка
    "game_shoot": True,       # 🔫 перестрелка
}


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    await db.conn().execute("DELETE FROM mod_actions WHERE ts < ?", (time.time() - JOURNAL_DAYS * 86400,))
    await db.conn().commit()


# ---------- настройки ----------

_cache: dict[int, dict] = {}   # настройки читаются на каждое сообщение: держим в памяти, меняются через set_setting


async def settings(chat_id: int) -> dict:
    hit = _cache.get(chat_id)
    if hit is not None:
        return dict(hit)
    async with db.conn().execute("SELECT data FROM mod_settings WHERE chat_id = ?", (chat_id,)) as cur:
        row = await cur.fetchone()
    data = dict(DEFAULTS)
    if row:
        try:
            data.update(json.loads(row[0] or "{}"))
        except ValueError:
            pass
    _cache[chat_id] = data
    return dict(data)


def forget(chat_id: int | None = None) -> None:
    """Сбросить кэш настроек (после переноса чата или восстановления базы)."""
    if chat_id is None:
        _cache.clear()
    else:
        _cache.pop(chat_id, None)


async def set_setting(chat_id: int, key: str, value) -> None:
    data = await settings(chat_id)
    data[key] = value
    await db.conn().execute("INSERT OR REPLACE INTO mod_settings (chat_id, data) VALUES (?, ?)",
                            (chat_id, json.dumps(data, ensure_ascii=False)))
    await db.conn().commit()
    _cache[chat_id] = data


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

JOURNAL_ICONS = {"mute": "🔇 Мут", "unmute": "🔊 Мут снят", "warn": "⚠️ Предупреждение", "unwarn": "↩️ Пред снят",
                 "ban": "🚫 Бан", "unban": "✅ Бан снят", "kick": "👋 Кик", "del": "🧹 Удалено"}


async def log(chat_id: int, user_id: int, by_id: int, kind: str, until: float = 0, reason: str = "") -> None:
    """Запись в журнал. Если в настройках чата задан канал для журнала, туда уходит короткая карточка."""
    await db.conn().execute(
        "INSERT INTO mod_actions (chat_id, user_id, by_id, kind, until, reason, ts) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (chat_id, user_id, by_id, kind, until, reason, time.time()))
    await db.conn().commit()
    target = (await settings(chat_id)).get("log_chat")
    if not target or kind not in JOURNAL_ICONS:
        return
    from bot.services import menu
    from bot.textutil import esc, mention
    bot = menu.CURRENT_BOT
    if bot is None:
        return
    chat = await db.get_chat(chat_id)
    who = mention(user_id, await name_of(chat_id, user_id) or f"ID {user_id}")
    by = "автозащита" if not by_id else esc(await name_of(chat_id, by_id) or "админ")
    lines = [f"{JOURNAL_ICONS[kind]} · {esc(chat['title'] if chat else str(chat_id))}", f"Кому: {who} ({user_id})",
             f"Кто: {by}"] + ([f"Причина: {esc(reason)}"] if reason else [])
    try:
        await bot.send_message(target, "\n".join(lines), parse_mode="HTML")
    except Exception:
        pass


# ---------- белый список и разрешения на пересылку ----------

async def people_add(chat_id: int, user_id: int, kind: str, by_id: int) -> None:
    await db.conn().execute("INSERT OR REPLACE INTO mod_people (chat_id, user_id, kind, by_id, ts) VALUES (?, ?, ?, ?, ?)",
                            (chat_id, user_id, kind, by_id, time.time()))
    await db.conn().commit()


async def people_del(chat_id: int, user_id: int, kind: str) -> bool:
    cur = await db.conn().execute("DELETE FROM mod_people WHERE chat_id = ? AND user_id = ? AND kind = ?",
                                  (chat_id, user_id, kind))
    await db.conn().commit()
    return cur.rowcount > 0


async def people_has(chat_id: int, user_id: int, kind: str) -> bool:
    async with db.conn().execute("SELECT 1 FROM mod_people WHERE chat_id = ? AND user_id = ? AND kind = ?",
                                 (chat_id, user_id, kind)) as cur:
        return await cur.fetchone() is not None


async def people_list(chat_id: int, kind: str) -> list:
    async with db.conn().execute("SELECT user_id, ts FROM mod_people WHERE chat_id = ? AND kind = ? ORDER BY ts",
                                 (chat_id, kind)) as cur:
        return await cur.fetchall()


# ---------- счётчик нарушений (пересылки) ----------

async def strike(chat_id: int, user_id: int, kind: str, window: int = 86400) -> int:
    """Записывает нарушение и возвращает, сколько их за окно (по умолчанию сутки)."""
    now = time.time()
    await db.conn().execute("DELETE FROM mod_strikes WHERE ts < ?", (now - 7 * 86400,))
    await db.conn().execute("INSERT INTO mod_strikes (chat_id, user_id, kind, ts) VALUES (?, ?, ?, ?)",
                            (chat_id, user_id, kind, now))
    await db.conn().commit()
    async with db.conn().execute("SELECT COUNT(*) FROM mod_strikes WHERE chat_id = ? AND user_id = ? AND kind = ? "
                                 "AND ts >= ?", (chat_id, user_id, kind, now - window)) as cur:
        return (await cur.fetchone())[0]


async def clear_strikes(chat_id: int, user_id: int, kind: str) -> None:
    await db.conn().execute("DELETE FROM mod_strikes WHERE chat_id = ? AND user_id = ? AND kind = ?",
                            (chat_id, user_id, kind))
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
