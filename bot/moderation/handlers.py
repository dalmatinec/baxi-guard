"""Что бот делает в чате: команды модерации словами («мут 2ч флуд») и через слэш (/mute 2h флуд),
кнопки отмены под ответами (снять мут, снять пред, разбанить).

Слово срабатывает, только если сообщение с него начинается и пишет админ с нужным правом. Обычный человек
пишет «бан» в разговоре: бот пропускает дальше, это болтовня. Команды через слэш от не-админов бот молча
пропускает. Команды админов и ответы бота не удаляются, исчезают только ошибки."""

import logging
import time

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.types import CallbackQuery, Message

from bot.middlewares import GROUPS, real_reply
from bot.moderation import actions, logic, rights, store, targets, texts
from bot.moderation.rights import DELETE, INVITE, NAMES, PIN, RESTRICT
from bot.services.out import say
from bot.textutil import esc, mention

log = logging.getLogger(__name__)
router = Router(name="moderation")
STARTED = time.time()

RIGHT = {"mute": RESTRICT, "unmute": RESTRICT, "warn": RESTRICT, "unwarn": RESTRICT, "ban": RESTRICT,
         "unban": RESTRICT, "kick": RESTRICT, "del": DELETE, "pin": PIN, "unpin": PIN, "attack": RESTRICT}
# любой админ чата: белый список, разрешения на пересылку, триггеры, долги, топы, игры
ANY_ADMIN = {"wl", "unwl", "wls", "fwd", "unfwd", "fwds", "tr", "deltr", "dolg", "deldolg", "addtop", "deltop",
             "roul", "shoot", "close", "rand", "games", "endgame", "vtop", "reopen"}
PUBLIC = {"ping", "id", "trs", "dolgs", "tops", "fc"}
# защита от спама командами: один человек не чаще раза в 10 сек, одна и та же команда в чате не чаще раза в 3 сек.
# Лишние молча пропускаем, чтобы бот не ловил лимиты Telegram и его не считали спамером
USER_GAP = logic.Cooldown(10)
CHAT_GAP = logic.Cooldown(3)
PUNISH = {"mute", "warn", "ban", "kick"}
TOO_OLD = 48 * 3600


def _filter(message: Message) -> dict | bool:
    if message.chat.type not in GROUPS:
        return False
    parsed = logic.parse_command(message.text or "")
    return {"mod": parsed} if parsed else False


def _by(message: Message) -> int:
    """Кто действует: админ, или сам чат, если пишет анонимный админ."""
    if message.from_user and not message.sender_chat:
        return message.from_user.id
    return message.chat.id


@router.message(F.text, _filter)
async def on_command(message: Message, bot: Bot, mod: logic.Parsed, chat_row=None) -> None:
    action = mod.action
    args = logic.split_args(mod.rest, action)
    if not mod.slash and args.extra and (action not in logic.TAKES_TEXT
                                         or (action == "pin" and args.extra.lower() != "тихо")):
        raise SkipHandler   # «дел по горло», «пин мне скинь»: обычный разговор, не команда
    if action in PUBLIC:
        uid = message.from_user.id if message.from_user else 0
        if not rights.is_owner(uid) and not (USER_GAP.allow((message.chat.id, uid, action))
                                             and CHAT_GAP.allow((message.chat.id, action))):
            return
        return await _public(message, bot, action)
    if action == "warns":
        return await _warns(message, bot, args)
    if action == "chat":
        if not await rights.is_admin(bot, message):
            return
        return await _chat(message, bot)
    if action in ANY_ADMIN:
        if not await rights.is_admin(bot, message):
            if mod.slash:
                return
            raise SkipHandler
        return await _admin_feature(message, bot, action, args)
    right = RIGHT[action]
    if not await rights.message_can(bot, message, right):
        if not await rights.is_admin(bot, message):
            if mod.slash:
                return          # не админ набрал /ban: молча мимо
            raise SkipHandler   # не админ написал «бан ...»: это болтовня
        return await actions.error(bot, message, "mod_err_right", право=NAMES[right])
    if not await rights.bot_can(bot, message.chat.id, right):
        return await actions.error(bot, message, "mod_err_bot_right", право=NAMES[right])
    if action in ("del", "pin", "unpin"):
        return await _message_action(message, bot, action, args)
    if action == "attack":
        from bot.moderation.autoprotect import handlers as protect
        if args.extra.lower() in ("off", "выкл", "0"):
            return await protect.disable(bot, message.chat.id)
        return await protect.enable(bot, message.chat.id)
    await _person_action(message, bot, action, args)


async def _public(message: Message, bot: Bot, action: str) -> None:
    if action == "ping":
        return await _ping(message, bot)
    if action == "id":
        return await _id(message, bot)
    if action == "trs":
        from bot.triggers import chat as trig
        return await trig.listing(message, bot)
    if action == "dolgs":
        from bot.debts import handlers as debts
        return await debts.listing(message, bot)
    if action == "tops":
        from bot.tops import handlers as tops
        return await tops.listing(message, bot)
    from bot.fc import handlers as fc
    await fc.show(message, bot)


async def _admin_feature(message: Message, bot: Bot, action: str, args: logic.Args) -> None:
    """Команды, которые может любой админ чата: свой экран у каждой фишки в её папке."""
    if action in ("tr", "deltr"):
        from bot.triggers import chat as trig
        word = args.extra or args.reason
        return await (trig.save if action == "tr" else trig.delete)(message, bot, word)
    if action in ("dolg", "deldolg"):
        from bot.debts import handlers as debts
        return await (debts.add if action == "dolg" else debts.close)(message, bot, args)
    if action in ("addtop", "deltop"):
        from bot.tops import handlers as tops
        return await (tops.add if action == "addtop" else tops.remove)(message, bot, args)
    if action in ("roul", "shoot"):
        from bot.lobby import handlers as lobby
        return await lobby.open_game(message, bot, action)
    if action in ("games", "endgame", "vtop", "reopen"):
        from bot.lobby import handlers as lobby
        if action == "reopen":
            return await lobby.reopen_cmd(message, bot)
        if action == "games":
            return await lobby.menu(message, bot)
        if action == "endgame":
            return await lobby.end_game(message, bot)
        return await lobby.vtop(message, bot, args)
    if action == "close":
        from bot.lobby import handlers as lobby
        if not await lobby.close_game(message, bot):
            raise SkipHandler
        return
    if action == "rand":
        from bot.lobby import handlers as lobby
        if not await lobby.rand(message, bot, args.extra):
            raise SkipHandler   # игры нет: «рандом 30» как обычный рандом (bot/handlers/rand.py)
        return
    if action in ("wls", "fwds"):
        return await _people_list(message, bot, "wl" if action == "wls" else "fwd")
    await _people_action(message, bot, action, args)


PEOPLE = {"wl": ("wl", True, "mod_wl_added"), "unwl": ("wl", False, "mod_wl_removed"),
          "fwd": ("fwd", True, "mod_fwd_allowed"), "unfwd": ("fwd", False, "mod_fwd_revoked")}


async def _people_action(message: Message, bot: Bot, action: str, args: logic.Args) -> None:
    kind, add, key = PEOPLE[action]
    found = await targets.resolve(bot, message, args.target)
    if isinstance(found, targets.Miss):
        return await actions.error(bot, message, found.key, юзер=esc(found.query))
    who = mention(found.user_id, found.name)
    if add:
        await store.people_add(message.chat.id, found.user_id, kind, _by(message))
    elif not await store.people_del(message.chat.id, found.user_id, kind):
        return await actions.error(bot, message, "mod_wl_not" if kind == "wl" else "mod_fwd_not", кто=who)
    await say(bot, message.chat.id, await texts.render(key, кто=who), reply_to=message)


async def _people_list(message: Message, bot: Bot, kind: str) -> None:
    rows = await store.people_list(message.chat.id, kind)
    if not rows:
        return await say(bot, message.chat.id, await texts.render(f"mod_{kind}_none"), reply_to=message)
    lines = []
    for i, r in enumerate(rows, 1):
        name = await store.name_of(message.chat.id, r["user_id"]) or f"ID {r['user_id']}"
        lines.append(f"{i}. {mention(r['user_id'], name)} · с {time.strftime('%d.%m', time.localtime(r['ts']))}")
    await say(bot, message.chat.id, await texts.render(f"mod_{kind}_list", сколько=len(rows), список="\n".join(lines)),
              reply_to=message)


async def _person_action(message: Message, bot: Bot, action: str, args: logic.Args) -> None:
    chat_id = message.chat.id
    found = await targets.resolve(bot, message, args.target)
    if isinstance(found, targets.Miss):
        return await actions.error(bot, message, found.key, юзер=esc(found.query))
    uid, name = found.user_id, found.name
    if uid == bot.id or (action in PUNISH and rights.is_owner(uid)):
        return   # себя и владельца бота не наказываем, молча
    if action in PUNISH and await rights.is_chat_admin(bot, chat_id, uid):
        return await actions.error(bot, message, "mod_err_admin", кто=mention(uid, name))
    by = _by(message)
    who = mention(uid, name)
    try:
        if action == "mute":
            html, markup = await actions.mute_card(bot, chat_id, uid, name, args.seconds, args.reason, by)
        elif action == "ban":
            html, markup = await actions.ban_card(bot, chat_id, uid, name, args.seconds, args.reason, by)
        elif action == "warn":
            html, markup = await actions.warn_card(bot, chat_id, uid, name, args.reason, by)
        elif action == "kick":
            await actions.kick(bot, chat_id, uid)
            await store.log(chat_id, uid, by, "kick")
            html, markup = await texts.render("mod_kick", кто=who), None
        elif action == "unmute":
            if not await actions.is_muted(bot, chat_id, uid):
                return await actions.error(bot, message, "mod_err_not_muted", кто=who)
            await actions.unmute(bot, chat_id, uid)
            await store.log(chat_id, uid, by, "unmute")
            html, markup = await texts.render("mod_unmute", кто=who), None
        elif action == "unban":
            if not await actions.is_banned(bot, chat_id, uid):
                return await actions.error(bot, message, "mod_err_not_banned", кто=who)
            await actions.unban(bot, chat_id, uid)
            await store.log(chat_id, uid, by, "unban")
            html, markup = await texts.render("mod_unban", кто=who), None
        else:  # unwarn
            html = await _unwarn_last(chat_id, uid, name, by)
            if html is None:
                return await actions.error(bot, message, "mod_err_no_warns", кто=who)
            markup = None
    except Exception as exc:
        log.warning("Модерация %s в %s: %s", action, chat_id, exc)
        return await actions.failed(bot, message, message.text or action, exc)
    await say(bot, chat_id, html, reply_to=message, markup=markup)


async def _unwarn_last(chat_id: int, uid: int, name: str, by: int) -> str | None:
    cfg = await store.settings(chat_id)
    warns = await store.active_warns(chat_id, uid, int(cfg["warn_ttl"]))
    if not warns:
        return None
    await store.drop_warn(warns[-1]["id"])
    await store.log(chat_id, uid, by, "unwarn")
    return await texts.render("mod_unwarn", кто=mention(uid, name), сколько=len(warns) - 1, лимит=cfg["warn_limit"])


async def _message_action(message: Message, bot: Bot, action: str, args: logic.Args) -> None:
    chat_id = message.chat.id
    rt = real_reply(message)
    if rt is None and action != "unpin":
        return await actions.error(bot, message, "mod_err_reply", что="удалить" if action == "del" else "закрепить")
    try:
        if action == "del":
            if time.time() - rt.date.timestamp() > TOO_OLD:
                return await actions.error(bot, message, "mod_err_old")
            await bot.delete_message(chat_id, rt.message_id)
            await store.log(chat_id, rt.from_user.id if rt.from_user else 0, _by(message), "del")
            return
        if action == "pin":
            await bot.pin_chat_message(chat_id, rt.message_id, disable_notification=args.extra.lower() == "тихо")
            await store.log(chat_id, 0, _by(message), "pin")
            html = await texts.render("mod_pin")
        else:
            await bot.unpin_chat_message(chat_id, message_id=rt.message_id if rt else None)
            await store.log(chat_id, 0, _by(message), "unpin")
            html = await texts.render("mod_unpin")
    except Exception as exc:
        log.warning("Модерация %s в %s: %s", action, chat_id, exc)
        return await actions.failed(bot, message, message.text or action, exc)
    await say(bot, chat_id, html, reply_to=message)


async def _warns(message: Message, bot: Bot, args: logic.Args) -> None:
    """Свои предупреждения видит любой, чужие только админ."""
    chat_id = message.chat.id
    me = message.from_user
    if (args.target or real_reply(message)) and await rights.is_admin(bot, message):
        found = await targets.resolve(bot, message, args.target)
        if isinstance(found, targets.Miss):
            return await actions.error(bot, message, found.key, юзер=esc(found.query))
        uid, name = found.user_id, found.name
    elif me and not message.sender_chat:
        uid, name = me.id, me.full_name
    else:
        return
    cfg = await store.settings(chat_id)
    ttl = int(cfg["warn_ttl"])
    warns = await store.active_warns(chat_id, uid, ttl)
    who = mention(uid, name)
    if not warns:
        return await say(bot, chat_id, await texts.render("mod_no_warns", кто=who), reply_to=message)
    lines = []
    for i, w in enumerate(warns, 1):
        when = time.strftime("%d.%m", time.localtime(w["ts"]))
        by = "автозащита" if not w["by_id"] else (await store.name_of(chat_id, w["by_id"]) or "админ")
        parts = [when] + ([esc(w["reason"])] if w["reason"] else []) + [esc(by)]
        lines.append(f"{i}. " + " · ".join(parts))
    html = await texts.render("mod_warns", кто=who, сколько=len(warns), лимит=cfg["warn_limit"],
                              список="\n".join(lines), срок=f"{ttl} дн" if ttl else "")
    await say(bot, chat_id, html, reply_to=message)


async def _id(message: Message, bot: Bot) -> None:
    rt = real_reply(message)
    if rt is not None and rt.from_user:
        u = rt.from_user
        html = await texts.render("mod_id_other", кто=mention(u.id, u.full_name), id=u.id)
    else:
        uid = message.from_user.id if message.from_user and not message.sender_chat else message.chat.id
        html = await texts.render("mod_id_self", id=uid, чат=message.chat.id)
    await say(bot, message.chat.id, html, reply_to=message)


async def _chat(message: Message, bot: Bot) -> None:
    rights.forget(message.chat.id, bot.id)
    lines = []
    for right in (DELETE, RESTRICT, PIN, INVITE):
        ok = await rights.bot_can(bot, message.chat.id, right)
        lines.append(f"{'✅' if ok else '❌'} {NAMES[right].capitalize()}")
    html = await texts.render("mod_chat", чат=esc(message.chat.title or ""), id=message.chat.id,
                              права="\n".join(lines))
    await say(bot, message.chat.id, html, reply_to=message)


async def _ping(message: Message, bot: Bot) -> None:
    t0 = time.monotonic()
    try:
        await bot.get_me()
    except Exception:
        pass
    ms = round((time.monotonic() - t0) * 1000)
    html = await texts.render("mod_ping", мс=ms, аптайм=logic.span(int(time.time() - STARTED)))
    if message.from_user and rights.is_owner(message.from_user.id):
        from bot import ai, db
        chats = len(await db.list_chats())
        html += f"\nЧатов: {chats} · ИИ: {'в норме' if ai.enabled() else 'выключен'}"
    await say(bot, message.chat.id, html, reply_to=message)


# ---------- кнопки отмены под ответами ----------

@router.callback_query(F.data.startswith("md:"))
async def on_undo(cb: CallbackQuery, bot: Bot) -> None:
    msg = cb.message
    if msg is None:
        return await cb.answer()
    chat_id = msg.chat.id
    if not await rights.user_can(bot, chat_id, cb.from_user.id, RESTRICT):
        return await cb.answer(await _custom("mod_only_admins") or texts.TEXTS["mod_only_admins"][2], show_alert=True)
    _, kind, value = (cb.data.split(":") + ["", ""])[:3]
    if not value.lstrip("-").isdigit():
        return await cb.answer()
    by = cb.from_user.id
    try:
        if kind == "uw":
            warn = await store.get_warn(int(value))
            if warn is None or not warn["active"] or warn["chat_id"] != chat_id:
                await _drop_button(msg)
                return await cb.answer("Уже снято")
            name = await store.name_of(chat_id, warn["user_id"]) or f"ID {warn['user_id']}"
            await store.drop_warn(warn["id"])
            await store.log(chat_id, warn["user_id"], by, "unwarn")
            cfg = await store.settings(chat_id)
            left = len(await store.active_warns(chat_id, warn["user_id"], int(cfg["warn_ttl"])))
            html = await texts.render("mod_unwarn", кто=mention(warn["user_id"], name), сколько=left,
                                      лимит=cfg["warn_limit"])
        else:
            uid = int(value)
            name = await store.name_of(chat_id, uid) or f"ID {uid}"
            if kind == "um":
                if not await actions.is_muted(bot, chat_id, uid):
                    await _drop_button(msg)
                    return await cb.answer("Мута уже нет")
                await actions.unmute(bot, chat_id, uid)
                await store.log(chat_id, uid, by, "unmute")
                html = await texts.render("mod_unmute", кто=mention(uid, name))
            elif kind == "ub":
                if not await actions.is_banned(bot, chat_id, uid):
                    await _drop_button(msg)
                    return await cb.answer("Бана уже нет")
                await actions.unban(bot, chat_id, uid)
                await store.log(chat_id, uid, by, "unban")
                html = await texts.render("mod_unban", кто=mention(uid, name))
            else:
                return await cb.answer()
    except Exception as exc:
        log.warning("Кнопка модерации %s в %s: %s", cb.data, chat_id, exc)
        return await cb.answer("Не получилось, попробуйте ещё раз")
    await _drop_button(msg)
    await say(bot, chat_id, html, reply_to=msg)
    await cb.answer()


async def _custom(key: str) -> str:
    from bot import db
    return await db.kv_get(key)


async def _drop_button(msg) -> None:
    try:
        await msg.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
