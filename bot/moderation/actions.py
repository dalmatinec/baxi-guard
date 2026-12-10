"""Сами действия в Telegram: мут, размут, бан, разбан, кик, предупреждение с наказанием на лимите.
Их зовут и команды админов, и автозащита (пересылки, антиспам). Каждое действие пишется в журнал."""

import asyncio
import logging
import time
from datetime import datetime

from aiogram import Bot
from aiogram.types import ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import config
from bot.moderation import logic, rights, store, texts
from bot.services.out import say
from bot.textutil import esc, mention

log = logging.getLogger(__name__)

_MUTED = ChatPermissions(
    can_send_messages=False, can_send_audios=False, can_send_documents=False, can_send_photos=False,
    can_send_videos=False, can_send_video_notes=False, can_send_voice_notes=False, can_send_polls=False,
    can_send_other_messages=False, can_add_web_page_previews=False)
_ALLOWED = ChatPermissions(
    can_send_messages=True, can_send_audios=True, can_send_documents=True, can_send_photos=True,
    can_send_videos=True, can_send_video_notes=True, can_send_voice_notes=True, can_send_polls=True,
    can_send_other_messages=True, can_add_web_page_previews=True)
_tasks: set[asyncio.Task] = set()


def now() -> datetime:
    return datetime.now(config.TZ)


def _until(seconds: int | None) -> int | None:
    return None if logic.is_forever(seconds) else int(time.time() + seconds)


def button(text: str, data: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=text, callback_data=data)]])


# ---------- исчезающие сообщения ----------

async def _delete_later(bot: Bot, chat_id: int, message_id: int, seconds: int) -> None:
    await asyncio.sleep(seconds)
    try:
        await bot.delete_message(chat_id, message_id)
    except Exception:
        pass


def delete_later(bot: Bot, msg: Message | None, seconds: int) -> None:
    if msg is None:
        return
    task = asyncio.create_task(_delete_later(bot, msg.chat.id, msg.message_id, seconds))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def error(bot: Bot, message: Message, key: str, **values) -> None:
    """Ошибка видна тому, кто ввёл команду, и через 10 сек исчезает. Сама команда остаётся."""
    try:
        sent = await say(bot, message.chat.id, await texts.render(key, **values), reply_to=message)
        delete_later(bot, sent, 10)
    except Exception:
        log.exception("Не отправил ошибку модерации")


async def failed(bot: Bot, message: Message, what: str, exc: Exception) -> None:
    """Сбой Telegram: в чат одна строка, подробности владельцу в личку."""
    await error(bot, message, "mod_err_failed")
    from bot import notify
    who = message.from_user.full_name if message.from_user else "аноним"
    await notify.owners(bot, f"⚠️ <b>Ошибка модерации</b> · {esc(message.chat.title or str(message.chat.id))}\n"
                             f"Команда: {esc(what)}\nКто: {esc(who)}\nЧто: <code>{esc(str(exc))[:300]}</code>")


# ---------- действия ----------

async def mute(bot: Bot, chat_id: int, user_id: int, seconds: int | None) -> None:
    await bot.restrict_chat_member(chat_id, user_id, _MUTED, use_independent_chat_permissions=True,
                                   until_date=_until(seconds))
    rights.forget(chat_id, user_id)


async def unmute(bot: Bot, chat_id: int, user_id: int) -> None:
    """Возвращаем права чата по умолчанию: так Telegram считает человека не ограниченным."""
    try:
        perms = (await bot.get_chat(chat_id)).permissions or _ALLOWED
    except Exception:
        perms = _ALLOWED
    await bot.restrict_chat_member(chat_id, user_id, perms, use_independent_chat_permissions=True)
    rights.forget(chat_id, user_id)


async def ban(bot: Bot, chat_id: int, user_id: int, seconds: int | None) -> None:
    await bot.ban_chat_member(chat_id, user_id, until_date=_until(seconds))
    rights.forget(chat_id, user_id)


async def unban(bot: Bot, chat_id: int, user_id: int) -> None:
    await bot.unban_chat_member(chat_id, user_id, only_if_banned=True)
    rights.forget(chat_id, user_id)


async def kick(bot: Bot, chat_id: int, user_id: int) -> None:
    await bot.ban_chat_member(chat_id, user_id)
    await bot.unban_chat_member(chat_id, user_id, only_if_banned=True)
    rights.forget(chat_id, user_id)


async def is_muted(bot: Bot, chat_id: int, user_id: int) -> bool:
    rights.forget(chat_id, user_id)
    m = await rights.member(bot, chat_id, user_id)
    return m is not None and m.status == "restricted" and not getattr(m, "can_send_messages", True)


async def is_banned(bot: Bot, chat_id: int, user_id: int) -> bool:
    rights.forget(chat_id, user_id)
    m = await rights.member(bot, chat_id, user_id)
    return m is not None and m.status == "kicked"


# ---------- готовые сценарии с текстом ----------

async def mute_card(bot: Bot, chat_id: int, user_id: int, name: str, seconds: int | None, reason: str,
                    by_id: int) -> tuple[str, InlineKeyboardMarkup]:
    seconds = logic.DEFAULT_MUTE if seconds is None else seconds
    await mute(bot, chat_id, user_id, seconds)
    until = _until(seconds) or 0
    await store.log(chat_id, user_id, by_id, "mute", until, reason)
    html = await texts.render("mod_mute", кто=mention(user_id, name), срок=logic.term(seconds, now()),
                              причина=esc(reason))
    return html, button(texts.BUTTONS["unmute"], f"md:um:{user_id}")


async def ban_card(bot: Bot, chat_id: int, user_id: int, name: str, seconds: int | None, reason: str,
                   by_id: int) -> tuple[str, InlineKeyboardMarkup]:
    await ban(bot, chat_id, user_id, seconds)
    await store.log(chat_id, user_id, by_id, "ban", _until(seconds) or 0, reason)
    term = "" if logic.is_forever(seconds) else logic.term(seconds, now())   # навсегда: строки срока нет
    html = await texts.render("mod_ban", кто=mention(user_id, name), срок=term, причина=esc(reason))
    return html, button(texts.BUTTONS["unban"], f"md:ub:{user_id}")


async def warn_card(bot: Bot, chat_id: int, user_id: int, name: str, reason: str,
                    by_id: int) -> tuple[str, InlineKeyboardMarkup | None]:
    """Предупреждение. На лимите сразу наказание по настройке чата, предупреждения обнуляются."""
    cfg = await store.settings(chat_id)
    limit, ttl = int(cfg["warn_limit"]), int(cfg["warn_ttl"])
    warn_id = await store.add_warn(chat_id, user_id, by_id, reason)
    await store.log(chat_id, user_id, by_id, "warn", 0, reason)
    count = len(await store.active_warns(chat_id, user_id, ttl))
    who = mention(user_id, name)
    html = await texts.render("mod_warn", кто=who, сколько=count, лимит=limit, причина=esc(reason))
    if count < limit:
        return html, button(texts.BUTTONS["unwarn"], f"md:uw:{warn_id}")
    action = cfg["warn_action"] if cfg["warn_action"] in logic.WARN_ACTIONS else "mute24h"
    await store.clear_warns(chat_id, user_id)
    why = "лимит предупреждений"
    markup = None
    if action in logic.WARN_ACTION_SECONDS:
        secs = logic.WARN_ACTION_SECONDS[action]
        await mute(bot, chat_id, user_id, secs)
        await store.log(chat_id, user_id, 0, "mute", _until(secs) or 0, why)
        markup = button(texts.BUTTONS["unmute"], f"md:um:{user_id}")
    elif action == "kick":
        await kick(bot, chat_id, user_id)
        await store.log(chat_id, user_id, 0, "kick", 0, why)
    else:
        await ban(bot, chat_id, user_id, None)
        await store.log(chat_id, user_id, 0, "ban", 0, why)
        markup = button(texts.BUTTONS["unban"], f"md:ub:{user_id}")
    html += "\n" + await texts.render("mod_warn_limit", наказание=logic.WARN_ACTION_TEXT[action])
    return html, markup
