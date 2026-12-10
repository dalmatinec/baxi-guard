"""Что делает автозащита в чате. Порядок проверки сообщения: пересылка → антиспам → стоп-слова → антифлуд.
Служебные сообщения: режим атаки, чистка «вошёл, вышел, закрепил, сменил фото или название».
Если ничего не сработало, сообщение идёт дальше (SkipHandler): болтовня, игры, триггеры."""

import asyncio
import logging
import time

from aiogram import Bot, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.types import Message

from bot.middlewares import GROUPS
from bot.moderation import actions, logic as mlogic, rights, store, texts
from bot.moderation.autoprotect import logic, words
from bot.services.out import say
from bot.textutil import full_name, mention

log = logging.getLogger(__name__)
router = Router(name="autoprotect")
FLOOD = logic.Flood()
JOINS = logic.Joins()
ATTACK_JOINS = 10
_kicked: dict[int, int] = {}
_tasks: set[asyncio.Task] = set()

SERVICE = {"new_chat_members": "svc_join", "left_chat_member": "svc_left", "pinned_message": "svc_pin",
           "new_chat_photo": "svc_photo", "delete_chat_photo": "svc_photo", "new_chat_title": "svc_title"}


async def exempt(bot: Bot, message: Message) -> bool:
    """Кого автозащита не трогает: админы, владелец бота, белый список, анонимный админ, авто-пересылка
    постов привязанного канала, другие боты, сообщения от имени канала."""
    if message.is_automatic_forward or message.sender_chat:
        return True
    u = message.from_user
    if u is None or u.is_bot:
        return True
    if rights.is_owner(u.id) or await rights.is_chat_admin(bot, message.chat.id, u.id):
        return True
    return await store.people_has(message.chat.id, u.id, "wl")


NOTICE_GAP = mlogic.Cooldown(4)   # уведомление «удалено» в чате не чаще раза в 4 сек, удаление при этом идёт всегда


async def _notice(bot: Bot, chat_id: int, html: str, ttl: int, markup=None) -> None:
    if not NOTICE_GAP.allow(chat_id):
        return
    try:
        sent = await say(bot, chat_id, html, markup=markup)
        if ttl:
            actions.delete_later(bot, sent, ttl)
    except Exception:
        log.exception("Не отправил уведомление автозащиты")


async def _delete(bot: Bot, message: Message) -> bool:
    try:
        await message.delete()
        return True
    except Exception:
        return False


async def punish(bot: Bot, message: Message, action: str, reason: str, cfg: dict) -> None:
    """Сообщение уже удалено. Дальше по настройке: просто уведомить, предупредить, мут на час или бан."""
    u = message.from_user
    chat_id = message.chat.id
    name = full_name(u.first_name, u.last_name, u.username)
    try:
        if action == "warn":
            html, markup = await actions.warn_card(bot, chat_id, u.id, name, reason, 0)
        elif action == "mute":
            html, markup = await actions.mute_card(bot, chat_id, u.id, name, 3600, reason, 0)
        elif action == "ban":
            html, markup = await actions.ban_card(bot, chat_id, u.id, name, None, reason, 0)
        else:
            await store.log(chat_id, u.id, 0, "del", 0, reason)
            return await _notice(bot, chat_id, await texts.render("mod_auto_deleted", кто=mention(u.id, name),
                                                                  причина=reason), int(cfg["notice_ttl"]))
    except Exception as exc:
        log.warning("Автозащита %s в %s: %s", action, chat_id, exc)
        return
    await say(bot, chat_id, html, markup=markup)


def _entity_links(message: Message) -> list[str]:
    text = message.text or message.caption or ""
    out = []
    for ent in (message.entities or []) + (message.caption_entities or []):
        if ent.type == "text_link" and ent.url:
            out.append(ent.url)
        elif ent.type == "url":
            out.append(ent.extract_from(text))
    return out


def _has_url_buttons(message: Message) -> bool:
    mk = message.reply_markup
    return bool(mk and getattr(mk, "inline_keyboard", None)
                and any(b.url for row in mk.inline_keyboard for b in row))


async def _is_newbie(message: Message, cfg: dict, user_row) -> bool:
    hours = int(cfg["spam_newbie_h"])
    if not hours:
        return False
    for row in await store.people_list(message.chat.id, "new"):
        if row["user_id"] == message.from_user.id:
            return time.time() - row["ts"] < hours * 3600
    return user_row is not None and user_row["msg_count"] <= 5


async def spam_reason(message: Message, cfg: dict, user_row) -> str:
    text = message.text or message.caption or ""
    links = logic.find_links(text) + _entity_links(message)
    if logic.has_invite(text) or any(logic.has_invite(x) for x in links):
        return "приглашение"
    if _has_url_buttons(message):
        return "кнопки-ссылки"
    scam = logic.scam_reason(text, await words.scam_phrases())
    if scam:
        return scam
    if links and (cfg.get("spam_links", True) or await _is_newbie(message, cfg, user_row)):
        if logic.bad_links(links, cfg.get("spam_domains", [])):
            return "ссылка"
    return ""


@router.message(lambda m: m.chat.type in GROUPS)
async def on_message(message: Message, bot: Bot, chat_row=None, user_row=None) -> None:
    if chat_row is None:
        raise SkipHandler
    if message.content_type in SERVICE:
        return await on_service(message, bot)
    chat_id = message.chat.id
    cfg = await store.settings(chat_id)
    if not (cfg["fwd_on"] or cfg["spam_on"] or cfg["stop_on"] or cfg["flood_on"]) or await exempt(bot, message):
        raise SkipHandler   # защита в чате выключена или пишет тот, кого не трогаем
    can_delete = await rights.bot_can(bot, chat_id, rights.DELETE)
    u = message.from_user
    # 📨 пересылки
    if cfg["fwd_on"] and message.forward_origin is not None and can_delete \
            and not await store.people_has(chat_id, u.id, "fwd"):
        await _delete(bot, message)
        n = await store.strike(chat_id, u.id, "fwd")
        limit = int(cfg["fwd_limit"])
        name = full_name(u.first_name, u.last_name, u.username)
        if n >= limit:
            await store.clear_strikes(chat_id, u.id, "fwd")
            try:
                html, markup = await actions.mute_card(bot, chat_id, u.id, name, int(cfg["fwd_mute"]),
                                                       "пересылка без разрешения", 0)
                await say(bot, chat_id, html, markup=markup)
            except Exception as exc:
                log.warning("Мут за пересылки в %s: %s", chat_id, exc)
        else:
            await _notice(bot, chat_id, await texts.render("mod_fwd_deleted", кто=mention(u.id, name), сколько=n,
                                                           лимит=limit), int(cfg["notice_ttl"]))
        return
    text = message.text or message.caption or ""
    # 🧹 антиспам
    if cfg["spam_on"] and can_delete:
        why = await spam_reason(message, cfg, user_row)
        if why:
            await _delete(bot, message)
            return await punish(bot, message, cfg["spam_action"], why, cfg)
    # 🚫 стоп-слова
    if cfg["stop_on"] and can_delete and text and logic.has_stopword(text, await words.all_for(chat_id)):
        await _delete(bot, message)
        return await punish(bot, message, cfg["stop_action"], "запрещённое слово", cfg)
    # 🌊 антифлуд
    if cfg["flood_on"] and FLOOD.hit(chat_id, u.id, text) and await rights.bot_can(bot, chat_id, rights.RESTRICT):
        try:
            html, markup = await actions.mute_card(bot, chat_id, u.id, full_name(u.first_name, u.last_name, u.username),
                                                   int(cfg["flood_mute"]), "флуд", 0)
            await say(bot, chat_id, html, markup=markup)
        except Exception as exc:
            log.warning("Антифлуд в %s: %s", chat_id, exc)
        return
    raise SkipHandler


@router.edited_message(lambda m: m.chat.type in GROUPS)
async def on_edited(message: Message, bot: Bot, chat_row=None) -> None:
    """Отредактированное сообщение проверяем на стоп-слова и ссылки: могли дописать после."""
    if chat_row is None or await exempt(bot, message):
        return
    cfg = await store.settings(message.chat.id)
    if not await rights.bot_can(bot, message.chat.id, rights.DELETE):
        return
    text = message.text or message.caption or ""
    if cfg["stop_on"] and text and logic.has_stopword(text, await words.all_for(message.chat.id)):
        await _delete(bot, message)
        return await punish(bot, message, cfg["stop_action"], "запрещённое слово", cfg)
    if cfg["spam_on"]:
        why = await spam_reason(message, cfg, None)
        if why:
            await _delete(bot, message)
            await punish(bot, message, cfg["spam_action"], why, cfg)


# ---------- служебные сообщения и режим атаки ----------

async def on_service(message: Message, bot: Bot) -> None:
    chat_id = message.chat.id
    cfg = await store.settings(chat_id)
    can_delete = await rights.bot_can(bot, chat_id, rights.DELETE)
    if message.content_type == "new_chat_members":
        people = [u for u in message.new_chat_members if not u.is_bot]
        for u in people:
            await store.people_add(chat_id, u.id, "new", 0)   # для строгости к новичкам в антиспаме
        if cfg["attack_auto"] and people and not attacking(cfg):
            if JOINS.add(chat_id, len(people)) > ATTACK_JOINS:
                await enable(bot, chat_id, auto=True)
                cfg = await store.settings(chat_id)
        if attacking(cfg) and people:
            for u in people:
                try:
                    await actions.kick(bot, chat_id, u.id)
                    _kicked[chat_id] = _kicked.get(chat_id, 0) + 1
                except Exception:
                    pass
            if can_delete:
                await _delete(bot, message)
            return   # выгнали: не здороваемся
    key = SERVICE[message.content_type]
    if cfg.get(key) and can_delete:
        await _delete(bot, message)
    raise SkipHandler   # приветствие и прочее работают дальше как обычно


def attacking(cfg: dict) -> bool:
    return float(cfg.get("attack_until") or 0) > time.time()


async def enable(bot: Bot, chat_id: int, auto: bool = False) -> None:
    cfg = await store.settings(chat_id)
    minutes = int(cfg["attack_min"])
    until = time.time() + minutes * 60
    await store.set_setting(chat_id, "attack_until", until)
    _kicked[chat_id] = 0
    await say(bot, chat_id, await texts.render("mod_attack_auto" if auto else "mod_attack_on",
                                               срок=mlogic.span(minutes * 60)))
    task = asyncio.create_task(_expire(bot, chat_id, until))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def disable(bot: Bot, chat_id: int) -> None:
    await store.set_setting(chat_id, "attack_until", 0)
    await say(bot, chat_id, await texts.render("mod_attack_off", сколько=_kicked.pop(chat_id, 0)))


async def _expire(bot: Bot, chat_id: int, until: float) -> None:
    await asyncio.sleep(max(0, until - time.time()) + 1)
    cfg = await store.settings(chat_id)
    if float(cfg.get("attack_until") or 0) == until:
        await disable(bot, chat_id)
