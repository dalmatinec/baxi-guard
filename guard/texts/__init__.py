"""Тексты бота в чате: сервисные сообщения модерации, профиль, задолженность, списки игр.

Админ чата (право ⚙️ настройки) меняет их в личке: ⚙️ Мои чаты → чат → ✉️ Тексты. У каждого текста:
свой текст (HTML как прислали: премиум-эмодзи, жирный, ссылки), картинка над ним и кнопки-ссылки.
Владелец бота меняет тексты для всех чатов сразу: /admin → ✉️ Тексты бота (это чат 0).
Порядок: текст чата → текст бота для всех → стандартный. Подстановки в фигурных скобках бот заменяет сам.
Цвет и премиум-значок кнопок ставит только владелец бота (см. richtext.parse_buttons)."""

import logging
from dataclasses import dataclass, field

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from guard import db, out, richtext
from guard.richtext import Button
from guard.texts.defaults import GLOBAL_ONLY_GROUPS, GROUP_ICONS, TEXTS  # noqa: F401  стандартные тексты

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_texts (
    chat_id  INTEGER NOT NULL,
    key      TEXT    NOT NULL,
    html     TEXT    NOT NULL DEFAULT '',
    photo    TEXT    NOT NULL DEFAULT '',
    buttons  TEXT    NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL DEFAULT 0,
    updated_by TEXT    NOT NULL DEFAULT '',     -- ID того, кто поменял в боте, или "web"
    PRIMARY KEY (chat_id, key)
);
"""
GLOBAL = 0   # тексты бота для всех чатов
MAX_HTML = 3000
MAX_CAPTION = 1024
NO_REASON = "не указана"
AUTO_ADMIN = "система защиты чата"


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    async with db.conn().execute("PRAGMA table_info(chat_texts)") as cur:
        cols = {r[1] for r in await cur.fetchall()}
    for col, ddl in (("updated_at", "INTEGER NOT NULL DEFAULT 0"), ("updated_by", "TEXT NOT NULL DEFAULT ''")):
        if col not in cols:
            await db.conn().execute(f"ALTER TABLE chat_texts ADD COLUMN {col} {ddl}")
    await db.conn().commit()


def groups() -> list[str]:
    seen: list[str] = []
    for group, *_ in TEXTS.values():
        if group not in seen:
            seen.append(group)
    return seen


def keys_of(group: str) -> list[str]:
    return [k for k, v in TEXTS.items() if v[0] == group]


def fill(template: str, values: dict) -> str:
    for k, v in values.items():
        template = template.replace("{" + k + "}", str(v))
    return template


def sample(key: str, template: str) -> str:
    return fill(template, {k: ex for k, (_, ex) in TEXTS[key][3].items()})


@dataclass
class Msg:
    html: str
    photo: str = ""
    buttons: list[list[Button]] = field(default_factory=list)


def parse_buttons(raw: str, *, design: bool = False) -> tuple[list[list[Button]], list[str]]:
    """«Текст - ссылка», несколько в строке через |. design: можно цвет и премиум-значок (только владелец)."""
    return richtext.parse_buttons(raw, design=design)


def buttons_text(rows: list[list[Button]]) -> str:
    return richtext.buttons_text(rows)


async def override(chat_id: int, key: str) -> dict | None:
    async with db.conn().execute("SELECT html, photo, buttons, updated_at, updated_by FROM chat_texts "
                                 "WHERE chat_id = ? AND key = ?", (chat_id, key)) as cur:
        row = await cur.fetchone()
    return dict(row) if row else None


async def set_text(chat_id: int, key: str, *, by: str = "", **fields) -> None:
    """Сохранить поля текста (html, photo, buttons). by: кто поменял (ID в боте или "web")."""
    if key not in TEXTS or set(fields) - {"html", "photo", "buttons"}:
        raise ValueError(key)
    await db.conn().execute("INSERT OR IGNORE INTO chat_texts (chat_id, key) VALUES (?, ?)", (chat_id, key))
    fields = {**fields, "updated_at": db.now(), "updated_by": str(by)}
    sets = ", ".join(f"{k} = ?" for k in fields)
    await db.conn().execute(f"UPDATE chat_texts SET {sets} WHERE chat_id = ? AND key = ?",
                            (*fields.values(), chat_id, key))
    await db.conn().execute("DELETE FROM chat_texts WHERE html = '' AND photo = '' AND buttons = ''")
    await db.conn().commit()


async def reset(chat_id: int, key: str) -> None:
    await db.conn().execute("DELETE FROM chat_texts WHERE chat_id = ? AND key = ?", (chat_id, key))
    await db.conn().commit()


async def custom_keys(chat_id: int) -> set[str]:
    async with db.conn().execute("SELECT key FROM chat_texts WHERE chat_id = ?", (chat_id,)) as cur:
        return {r[0] for r in await cur.fetchall()}


async def template(chat_id: int, key: str) -> Msg:
    """Текст чата, если нет: текст бота для всех чатов, если нет: стандартный. Каждое поле по отдельности."""
    own = await override(chat_id, key) or {}
    common = (await override(GLOBAL, key) or {}) if chat_id != GLOBAL else {}
    rows, _ = parse_buttons(own.get("buttons") or common.get("buttons", ""), design=True)
    return Msg(html=own.get("html") or common.get("html") or TEXTS[key][2],
               photo=own.get("photo") or common.get("photo", ""), buttons=rows)


async def render(chat_id: int, key: str, **values) -> str:
    return fill((await template(chat_id, key)).html, values)


def markup(msg: Msg, values: dict | None = None, extra: InlineKeyboardMarkup | None = None):
    rows = [[InlineKeyboardButton(text=fill(b.text, values or {})[:64], url=b.url, style=b.style or None,
                                  icon_custom_emoji_id=b.icon or None) for b in row] for row in msg.buttons]
    if extra is not None:
        rows += list(extra.inline_keyboard)
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


MEDIA_KINDS = ("video", "animation")


def media_of(value: str) -> tuple[str, str]:
    """Поле photo: просто file_id (картинка) или «video:file_id», «animation:file_id» (гифка)."""
    kind, _, fid = (value or "").partition(":")
    return (kind, fid) if kind in MEDIA_KINDS and fid else ("photo", value)


def media_value(message: Message) -> str:
    """Что сохранить в поле photo из присланного сообщения. Пусто: там нет картинки, видео или гифки."""
    if message.photo:
        return message.photo[-1].file_id
    if message.animation:
        return f"animation:{message.animation.file_id}"
    if message.video:
        return f"video:{message.video.file_id}"
    return ""


async def send_media(bot: Bot, chat_id: int, value: str, *, caption: str | None = None,
                     markup: InlineKeyboardMarkup | None = None, reply_to: int | None = None,
                     thread: int | None = None) -> Message:
    kind, fid = media_of(value)
    method = {"photo": bot.send_photo, "video": bot.send_video, "animation": bot.send_animation}[kind]
    return await method(chat_id, fid, caption=caption, reply_markup=markup, parse_mode="HTML",
                        reply_to_message_id=reply_to, message_thread_id=thread if reply_to is None else None)


async def send(bot: Bot, chat: dict, key: str, /, *, reply_to: Message | None = None, thread: int | None = None,
               ttl: int | None = None, extra: InlineKeyboardMarkup | None = None, **values) -> Message | None:
    """Сообщение по шаблону чата: картинка (если есть), текст, кнопки. ttl: через сколько удалить
    (по умолчанию как остальные ответы бота в этом чате; 0 не удалять)."""
    if "reason" in TEXTS[key][3] and not values.get("reason"):
        values["reason"] = NO_REASON
    t = await template(chat["chat_id"], key)
    html = fill(t.html, values)
    kb = markup(t, values, extra)
    ttl = chat.get("reply_ttl", 0) if ttl is None else ttl
    if t.photo:
        fits = len(html) <= MAX_CAPTION
        try:
            sent = await send_media(bot, chat["chat_id"], t.photo, caption=html if fits else None,
                                    markup=kb if fits else None,
                                    reply_to=reply_to.message_id if reply_to else None, thread=thread)
            out.delete_later(bot, chat["chat_id"], sent.message_id, ttl)
            if fits:
                return sent
        except Exception as exc:
            log.warning("Картинка текста %s не отправилась: %s", key, exc)
    return await out.say(bot, chat["chat_id"], html, reply_to=reply_to, ttl=ttl, markup=kb, thread=thread)


async def announce_warn(bot: Bot, chat: dict, res, user: str, reason: str, admin: str, *,
                        reply_to: Message | None = None, thread: int | None = None) -> None:
    """Предупреждение, а на лимите ещё и наказание (мут или бан) своим текстом."""
    from guard.parse import human_duration
    await send(bot, chat, "mod_warn", reply_to=reply_to, thread=thread, user=user, reason=reason, admin=admin,
               count=f"{res.count}/{res.limit}")
    why = f"{res.limit}/{res.limit} предупреждений"
    th = out.thread_of(reply_to) if reply_to else thread
    if res.escalated == "mute":
        await send(bot, chat, "mod_mute", thread=th, user=user, reason=why, admin=admin,
                   duration=human_duration(chat["warn_mute_min"] * 60))
    elif res.escalated == "ban":
        await send(bot, chat, "mod_ban", thread=th, user=user, reason=why, admin=admin, duration="навсегда")
