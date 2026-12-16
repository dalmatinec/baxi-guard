"""Игры с записью в чате. Открыть, закрыть и рандом зовёт общий разбор команд (bot/moderation/handlers.py),
здесь их сценарии и то, что идёт без команд: кнопки записи, запись через @, номер цели от стрелка, таймер."""

import asyncio
import logging
import re
import secrets
import time

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.debts import store as debts
from bot.lobby import logic, store
from bot.lobby.texts import (BTN_AGAIN, BTN_CLOSE, BTN_END, BTN_JOIN, BTN_LEAVE, BTN_RANDOM, BTN_REOPEN, BTN_ROUL,
                             BTN_SHOOT, GAME_NAMES, render)
from bot.middlewares import GROUPS
from bot.moderation import actions, rights, targets
from bot.moderation import logic as mlogic
from bot.moderation import store as mod_store
from bot.services.out import say
from bot.textutil import esc, full_name, mention
from bot.tops import store as tops

log = logging.getLogger(__name__)
router = Router(name="lobby")
_tasks: set[asyncio.Task] = set()
_JOIN_RE = re.compile(r"^(?:@|\+|@\w{3,32})$")
SETTING = {"roul": "game_roul", "shoot": "game_shoot"}


def _name(u) -> str:
    return full_name(u.first_name, u.last_name, u.username)


def _started(game: logic.Game) -> bool:
    """Игра уже пошла: в перестрелке был ход или кто-то выбыл. После этого запись снова не открыть."""
    return game.kind == "shoot" and (bool(game.turn) or any(not e.alive for e in game.entries))


def _keyboard(game: logic.Game) -> InlineKeyboardMarkup | None:
    """Кнопки под списком. Запись открыта: записаться, ещё раз, отписаться и закрыть (админам).
    Запись закрыта, игра не пошла: открыть снова и завершить. Игра идёт: завершить. Кончилась: без кнопок."""
    b = InlineKeyboardButton
    if game.status == "open":
        return InlineKeyboardMarkup(inline_keyboard=[
            [b(text=BTN_JOIN, callback_data="lb:j"), b(text=BTN_AGAIN, callback_data="lb:a")],
            [b(text=BTN_LEAVE, callback_data="lb:l"), b(text=BTN_CLOSE, callback_data="lb:c")]])
    if game.status == "run" and not _started(game):
        return InlineKeyboardMarkup(inline_keyboard=[[b(text=BTN_REOPEN, callback_data="lb:o"),
                                                      b(text=BTN_END, callback_data="lb:e")]])
    if game.status == "run":
        return InlineKeyboardMarkup(inline_keyboard=[[b(text=BTN_END, callback_data="lb:e")]])
    return None


async def _pin(bot: Bot, chat_id: int, msg_id: int) -> None:
    """Список сразу в закреп, без уведомления всем: видно вверху чата."""
    try:
        if await rights.bot_can(bot, chat_id, rights.PIN):
            await bot.pin_chat_message(chat_id, msg_id, disable_notification=True)
    except Exception as exc:
        log.info("Не закрепил список игры в %s: %s", chat_id, exc)


async def _unpin(bot: Bot, chat_id: int, game: logic.Game) -> None:
    try:
        await bot.unpin_chat_message(chat_id, message_id=game.msg_id)
    except Exception:
        pass


async def _finish(bot: Bot, chat_id: int, game: logic.Game) -> None:
    """Игра кончилась (победитель, отмена, завершение): список открепляем, всё сбрасываем."""
    await _unpin(bot, chat_id, game)
    await store.finish(chat_id)


def _counts(game: logic.Game) -> dict:
    return {"игроков": game.players(), "записей": len(game.entries)}


async def list_html(chat_id: int, game: logic.Game) -> str:
    top_ids, debt_ids = await tops.ids(chat_id), await debts.debtors(chat_id)
    sep = await render("lb_sep")
    marks = game.kind == "shoot" and game.status in ("run", "done")   # в перестрелке: ✅ живые, ❌ выбывшие
    lines = []
    for e in game.entries:
        tags = (" 🥇" if e.user_id in top_ids else " ⭐" if e.user_id in game.vtops else "") \
            + (" 💸" if e.user_id in debt_ids else "")
        second = " · 2-я запись" if game.nums_of(e.user_id)[0] != e.num else ""
        line = f"{e.num}. {mention(e.user_id, e.name)}{tags}{second}"
        if marks:
            line = f"✅ {line}" if e.alive else f"❌ <s>{line}</s>"
        lines.append(line)
    joined = (f"\n{sep}\n" if sep else "\n").join(lines) or "пока никого"
    if game.status == "open":
        key = "lb_roul_open" if game.kind == "roul" else "lb_shoot_open"
        return await render(key, список=joined, **_counts(game))
    if game.kind == "shoot":   # запись закрыта: шапка про игру, а не про запись
        return await render("lb_shoot_live", список=joined, живых=len(game.alive()), записей=len(game.entries))
    return await render("lb_roul_live", список=joined, записей=len(game.entries))


async def _refresh(bot: Bot, chat_id: int, game: logic.Game) -> None:
    try:
        await bot.edit_message_text(await list_html(chat_id, game), chat_id=chat_id, message_id=game.msg_id,
                                    parse_mode="HTML", reply_markup=_keyboard(game))
    except Exception as exc:
        if "not modified" not in str(exc):
            log.info("Не обновил список игры в %s: %s", chat_id, exc)


async def _temp(bot: Bot, message: Message, html: str) -> None:
    sent = await say(bot, message.chat.id, html, reply_to=message)
    actions.delete_later(bot, sent, 10)


# ---------- открыть, закрыть, рандом (зовёт общий разбор команд) ----------

async def open_game(message: Message, bot: Bot, kind: str) -> None:
    chat_id = message.chat.id
    if not (await mod_store.settings(chat_id))[SETTING[kind]]:
        return await _temp(bot, message, await render("lb_off"))
    busy = await store.get(chat_id)
    if busy:
        return await _temp(bot, message, await render("lb_busy", игра=GAME_NAMES[busy.kind]))
    game = logic.Game(kind)
    sent = await say(bot, chat_id, await list_html(chat_id, game), markup=_keyboard(game))
    game.msg_id = sent.message_id
    await store.save(chat_id, game)
    await _pin(bot, chat_id, game.msg_id)


async def close_game(message: Message, bot: Bot) -> bool:
    return await close_list(bot, message.chat.id)


async def close_list(bot: Bot, chat_id: int) -> bool:
    game = await store.get(chat_id)
    if game is None or game.status != "open":
        return False
    if game.players() < logic.MIN_PLAYERS:
        game.status = "done"
        await _refresh(bot, chat_id, game)
        await _finish(bot, chat_id, game)
        await say(bot, chat_id, await render("lb_cancel", игроков=game.players(), мин=logic.MIN_PLAYERS))
        return True
    game.status = "run"
    await store.save(chat_id, game)
    await _refresh(bot, chat_id, game)
    key = "lb_shoot_start" if game.kind == "shoot" else "lb_roul_closed"
    await say(bot, chat_id, await render(key, **_counts(game)))
    return True


async def reopen(bot: Bot, chat_id: int) -> str:
    """Открыть запись снова, пока игра не пошла. ok, none (нет игры), open (уже открыта), started (поздно)."""
    game = await store.get(chat_id)
    if game is None:
        return "none"
    if game.status == "open":
        return "open"
    if _started(game):
        return "started"
    game.status = "open"
    await store.save(chat_id, game)
    await _refresh(bot, chat_id, game)
    await _pin(bot, chat_id, game.msg_id)
    await say(bot, chat_id, await render("lb_reopened"))
    return "ok"


async def reopen_cmd(message: Message, bot: Bot) -> None:
    """открыть запись (/open)."""
    result = await reopen(bot, message.chat.id)
    if result != "ok":
        key = {"none": "lb_no_game", "open": "lb_already_open", "started": "lb_cant_reopen"}[result]
        await _temp(bot, message, await render(key))


PLAIN_MAX = 1_000_000


async def rand(message: Message, bot: Bot, extra: str) -> bool:
    """Рандом админа. Идёт игра: ход в ней. Игры нет: «рандом 30» просто даёт число от 1 до 30.
    Сколько угодно раз подряд. False только для «рандом» без числа вне игры: это болтовня."""
    chat_id = message.chat.id
    game = await store.get(chat_id)
    m = re.match(r"^\s*(\d{1,7})\s*$", extra or "")
    top = int(m.group(1)) if m else None
    if game is None or game.status != "run":
        if not top:
            return False
        if top > PLAIN_MAX:
            await _temp(bot, message, f"🎲 Максимум {PLAIN_MAX}, например: рандом 100")
            return True
        await say(bot, chat_id, f"🎲 Рандом: <b>{secrets.randbelow(top) + 1}</b>", reply_to=message)
        return True
    if game.kind == "roul":   # рулетка не кончается сама: рандом сколько угодно раз, конец кнопкой Завершить
        e = game.draw(top)
        if e is None:
            await _temp(bot, message, await render("lb_no_range", число=top))
            return True
        await say(bot, chat_id, await render("lb_roul_pick", число=e.num, кто=mention(e.user_id, e.name)))
        return True
    if game.turn:   # админ не стал ждать: прошлый стрелок молча выбывает
        game.kill(game.turn)
        game.turn = 0
        await _refresh(bot, chat_id, game)
        if await _maybe_win(bot, chat_id, game):
            return True
    e = game.draw(top)
    if e is None:
        await store.save(chat_id, game)
        await _temp(bot, message, await render("lb_no_range", число=top))
        return True
    game.turn, game.turn_ts = e.num, time.time()
    await store.save(chat_id, game)
    markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=BTN_RANDOM, callback_data="lb:r")]])
    await say(bot, chat_id, await render("lb_turn", число=e.num, кто=mention(e.user_id, e.name)), markup=markup)
    task = asyncio.create_task(_timeout(bot, chat_id, e.num, game.turn_ts))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return True


async def _maybe_win(bot: Bot, chat_id: int, game: logic.Game) -> bool:
    uid = game.winner()
    if uid is None:
        await store.save(chat_id, game)
        return False
    game.status = "done"
    await _refresh(bot, chat_id, game)   # итоговый список: ✅ победитель, остальные ❌
    e = next(x for x in game.entries if x.user_id == uid)
    await say(bot, chat_id, await render("lb_shoot_win", кто=mention(uid, e.name), **_counts(game)))
    await _finish(bot, chat_id, game)
    return True


async def resume(bot: Bot) -> None:
    """После перезапуска: у стрелка, который не успел походить, таймер идёт дальше с того же места."""
    for chat_id, game in (await store.running()).items():
        if game.kind == "shoot" and game.turn:
            task = asyncio.create_task(_timeout(bot, chat_id, game.turn, game.turn_ts))
            _tasks.add(task)
            task.add_done_callback(_tasks.discard)


async def _timeout(bot: Bot, chat_id: int, turn: int, ts: float) -> None:
    await asyncio.sleep(max(0.0, ts + logic.TURN_SECONDS - time.time()))
    game = await store.get(chat_id)
    if game is None or game.turn != turn or game.turn_ts != ts:
        return
    e = game.entry(turn)
    game.kill(turn)
    game.turn = 0
    await store.save(chat_id, game)
    await _refresh(bot, chat_id, game)
    await say(bot, chat_id, await render("lb_timeout", кто=mention(e.user_id, e.name), номер=turn))
    await _maybe_win(bot, chat_id, game)


async def _shoot(bot: Bot, chat_id: int, game: logic.Game, target: logic.Entry, at_random: bool) -> None:
    shooter = game.entry(game.turn)
    game.kill(target.num)
    game.turn = 0
    await store.save(chat_id, game)
    await _refresh(bot, chat_id, game)
    await say(bot, chat_id, await render("lb_shot_rand" if at_random else "lb_shot",
                                         стрелок=mention(shooter.user_id, shooter.name),
                                         цель=mention(target.user_id, target.name), номер=target.num))
    await _maybe_win(bot, chat_id, game)


# ---------- /games, завершение игры, временный топ ----------

STAGE = {"open": "запись открыта", "run": "идёт игра"}


async def menu(message: Message, bot: Bot) -> None:
    """/games: выбор игры кнопками. Если игра уже идёт, показывает её и кнопку завершить."""
    chat_id = message.chat.id
    game = await store.get(chat_id)
    if game is None:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=BTN_ROUL, callback_data="lg:roul"),
                                                    InlineKeyboardButton(text=BTN_SHOOT, callback_data="lg:shoot")]])
        return await say(bot, chat_id, await render("lb_menu"), reply_to=message, markup=kb)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=BTN_END, callback_data="lg:end")]])
    await say(bot, chat_id, await render("lb_menu_busy", игра=GAME_NAMES[game.kind], этап=STAGE.get(game.status, ""),
                                         **_counts(game)), reply_to=message, markup=kb)


async def _end(bot: Bot, chat_id: int) -> bool:
    game = await store.get(chat_id)
    if game is None:
        return False
    game.status = "done"
    await _refresh(bot, chat_id, game)   # кнопки записи у списка убираем
    await _finish(bot, chat_id, game)    # открепляем; вместе с игрой уходят список, ход и временные топы
    await say(bot, chat_id, await render("lb_ended"))
    return True


async def end_game(message: Message, bot: Bot) -> None:
    """стоп игра (/stopgame): завершить любую игру на любом этапе, всё сбрасывается."""
    if not await _end(bot, message.chat.id):
        await _temp(bot, message, await render("lb_no_game"))


async def vtop(message: Message, bot: Bot, args: mlogic.Args) -> None:
    """+втоп (/vtop): человек может записаться 2 раза, но только в этой игре. Минуса нет: сбросится с игрой."""
    chat_id = message.chat.id
    game = await store.get(chat_id)
    if game is None:
        return await _temp(bot, message, await render("lb_vtop_nogame"))
    found = await targets.resolve(bot, message, args.target)
    if isinstance(found, targets.Miss):
        return await actions.error(bot, message, found.key, юзер=esc(found.query))
    if found.user_id not in game.vtops:
        game.vtops.append(found.user_id)
        await store.save(chat_id, game)
        if game.status == "open":
            await _refresh(bot, chat_id, game)
    await say(bot, chat_id, await render("lb_vtop", кто=mention(found.user_id, found.name)), reply_to=message)


@router.callback_query(F.data.startswith("lg:"))
async def on_menu(cb: CallbackQuery, bot: Bot) -> None:
    msg = cb.message
    if msg is None:
        return await cb.answer()
    if not await rights.user_can(bot, msg.chat.id, cb.from_user.id, None):
        return await cb.answer("Только для администраторов", show_alert=True)
    what = cb.data[3:]
    busy = await store.get(msg.chat.id)
    if busy and what in logic.KINDS:   # пока выбор висел, кто-то уже запустил игру
        return await cb.answer(await render("lb_busy", игра=GAME_NAMES[busy.kind]), show_alert=True)
    await cb.answer()
    try:
        await msg.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    if what == "end":
        await _end(bot, msg.chat.id)
    elif what in logic.KINDS:
        await open_game(msg, bot, what)


# ---------- запись через @, номер цели ----------

async def _join(bot: Bot, chat_id: int, game: logic.Game, u) -> tuple[str, list[int]]:
    two = u.id in game.vtops or u.id in await tops.ids(chat_id)   # топ навсегда или временный топ на эту игру
    result, nums = game.join(u.id, _name(u), two)
    if result == "ok":
        await store.save(chat_id, game)
        await _refresh(bot, chat_id, game)
    return result, nums


async def _open_game_filter(message: Message) -> bool:
    if message.chat.type not in GROUPS or not message.from_user or message.sender_chat:
        return False
    game = await store.get(message.chat.id)
    return game is not None


@router.message(F.text.regexp(_JOIN_RE.pattern), _open_game_filter)
async def on_at(message: Message, bot: Bot) -> None:
    game = await store.get(message.chat.id)
    if game.status != "open":
        raise SkipHandler
    u = message.from_user
    text = message.text.strip()
    if len(text) > 1 and text[1:].lower() != (u.username or "").lower():
        return await _temp(bot, message, await render("lb_self_only"))
    result, nums = await _join(bot, message.chat.id, game, u)
    if result == "ok":
        await say(bot, message.chat.id, await render("lb_joined", кто=mention(u.id, _name(u)),
                                                     номер=" и ".join(map(str, nums))), reply_to=message)
    else:
        await _temp(bot, message, await render("lb_top_only" if result == "top_only" else "lb_max"))


@router.message(F.text.regexp(r"^\s*\d{1,4}\s*$"), _open_game_filter)
async def on_number(message: Message, bot: Bot) -> None:
    game = await store.get(message.chat.id)
    shooter = game.entry(game.turn) if game.kind == "shoot" and game.status == "run" and game.turn else None
    if shooter is None or shooter.user_id != message.from_user.id:
        raise SkipHandler   # чужие цифры: обычный разговор
    num = int(message.text)
    check = game.check_target(shooter.user_id, num)
    if check != "ok":
        key = {"own": "lb_own", "dead": "lb_dead", "none": "lb_none"}[check]
        return await _temp(bot, message, await render(key, номер=num))
    await _shoot(bot, message.chat.id, game, game.entry(num), at_random=False)


# ---------- кнопки ----------

@router.callback_query(F.data.startswith("lb:"))
async def on_button(cb: CallbackQuery, bot: Bot) -> None:
    msg = cb.message
    if msg is None:
        return await cb.answer()
    chat_id = msg.chat.id
    game = await store.get(chat_id)
    kind = cb.data[3:]
    if game is None:
        return await cb.answer("Игра уже закончилась", show_alert=True)
    u = cb.from_user
    if kind == "r":
        shooter = game.entry(game.turn) if game.status == "run" and game.turn else None
        if shooter is None:
            return await cb.answer()
        if shooter.user_id != u.id:
            return await cb.answer(await render("lb_not_turn", кто=shooter.name), show_alert=True)
        target = game.random_target(u.id)
        await cb.answer()
        try:
            await msg.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        if target is not None:
            await _shoot(bot, chat_id, game, target, at_random=True)
        return
    if kind in ("c", "o", "e"):   # закрыть, открыть снова, завершить: только админы
        if not await rights.user_can(bot, chat_id, u.id, None):
            return await cb.answer("Только для администраторов", show_alert=True)
        if kind == "o" and _started(game):
            return await cb.answer(await render("lb_cant_reopen"), show_alert=True)
        await cb.answer()
        if kind == "c":
            await close_list(bot, chat_id)
        elif kind == "e":
            await _end(bot, chat_id)
        else:
            await reopen(bot, chat_id)
        return
    if game.status != "open" or msg.message_id != game.msg_id:
        return await cb.answer("Запись уже закрыта", show_alert=True)
    if kind == "l":
        if game.leave(u.id):
            await store.save(chat_id, game)
            await _refresh(bot, chat_id, game)
        return await cb.answer(await render("lb_left"))
    if kind == "j" and game.count_of(u.id):
        # топ и временный топ записываются второй раз и этой кнопкой, не только «Ещё раз»
        two = u.id in game.vtops or u.id in await tops.ids(chat_id)
        if not two or game.count_of(u.id) >= 2:
            return await cb.answer("Ты уже в списке" if not two else await render("lb_max"), show_alert=True)
    result, _ = await _join(bot, chat_id, game, u)
    if result == "ok":
        return await cb.answer("Записал ✅")
    # окном по центру экрана: строку вверху легко не заметить
    await cb.answer(await render("lb_top_only" if result == "top_only" else "lb_max"), show_alert=True)
