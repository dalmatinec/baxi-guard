"""Экономика в чате: короткий кошелёк, бонус, топы, кости и переводы. Семья, дома, животные и магазин: life.py.
Полный профиль в личке бота (profile.py), отсюда на него ведут кнопки.

Слова в чате (работают, если включён тумблер «Монеты и Жизнь»):
  кошелёк, бонус, профиль, богачи, топ уровней, кости 100 (ответом), передать 100 (ответом)"""

import asyncio
import logging
import re

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message, User

from bot import db
from bot.economy import catalog, hooks, service, store
from bot.handlers.economy.common import TOPS_KB_ROWS, kb, name_of, rank_card, top_text
from bot.middlewares import GROUPS
from bot.services import texts
from bot.services.out import say
from bot.textutil import mention

log = logging.getLogger(__name__)
router = Router(name="economy_chat")

_TAIL = r"(@\w+)?\s*[!?.]*\s*$"
COMMANDS = [
    ("wallet", re.compile(r"^\s*(профиль|мой профиль|кошел[её]к|баланс|ранг|мой ранг|мой уровень|/wallet|/me|/rank)"
                          + _TAIL, re.I)),
    ("tops", re.compile(r"^\s*(топы|/top)" + _TAIL, re.I)),
    ("profile", re.compile(r"^\s*(/profile)" + _TAIL, re.I)),
    ("bonus", re.compile(r"^\s*(бонус|/bonus)" + _TAIL, re.I)),
    ("rich", re.compile(r"^\s*(богачи|топ богачей|топ монет|/rich)" + _TAIL, re.I)),
    ("ranks", re.compile(r"^\s*(топ рангов|топ уровней|ранги|/ranks|/levels)" + _TAIL, re.I)),
    ("global", re.compile(r"^\s*(общий топ|топ везде|/global)" + _TAIL, re.I)),
    ("marr", re.compile(r"^\s*(браки|топ браков|/marriages)" + _TAIL, re.I)),
    ("dice", re.compile(r"^\s*(кости|/dice)(@\w+)?\s+(\d{1,7})\s*$", re.I)),
    ("dicehelp", re.compile(r"^\s*(/dice|/give)" + _TAIL, re.I)),
    ("gift", re.compile(r"^\s*(передать|перевести|подарить|/give)(@\w+)?\s+(\d{1,9})\s*$", re.I)),
]
DICE_HELP = ("🎲 <b>Дуэль костей</b>\n\n"
             "1. Ответь на сообщение соперника: <b>/dice 1000</b> (1000 это ставка в 💵)\n"
             "2. Соперник жмёт ✅ Принять, ставки уходят в банк\n"
             "3. Каждый по разу кидает 🎲 в чат, кто первый, без разницы\n"
             "4. У кого больше, тот забирает банк. Ничья: перебрасываете\n\n"
             "Можно до 10 игр в чате одновременно, у каждого своя: бот не путает, чей кубик\n\n"
             "💸 Подарить 💵: ответь <b>/give 1000</b>")
DICE_DELAY = 3.5   # столько крутится кубик в Telegram, ждём, чтобы не спойлерить результат


def match(text: str) -> tuple[str, str] | None:
    for name, rx in COMMANDS:
        m = rx.match(text or "")
        if m:
            return name, (m.group(3) if m.lastindex and m.lastindex >= 3 else "") or ""
    return None


async def eco_filter(message: Message, chat_row=None) -> dict | bool:
    if not hooks.enabled(chat_row) or not message.from_user:
        return False
    found = match(message.text or "")
    return {"eco": found} if found else False


async def dm_link(bot: Bot, payload: str = "profile") -> str:
    me = await bot.me()
    return f"https://t.me/{me.username}?start={payload}"


async def profile_kb(bot: Bot, text: str = "👤 Профиль и магазин"):
    return kb([[(text, await dm_link(bot), "success")]])


SHOP_HINT = ("👤 Профиль у каждого свой, в личке бота: 💵, семья, дом, животные, ник и пополнение. "
             "Всё общее во всех чатах.")


# ---------- команды словами ----------

@router.message(F.chat.type.in_(GROUPS), F.text, eco_filter)
async def on_eco(message: Message, bot: Bot, eco: tuple[str, str], chat_row) -> None:
    name, arg = eco
    chat_id, user = message.chat.id, message.from_user
    try:
        if name == "wallet":
            await send_sticker(bot, chat_id, user.id, message)
            await say(bot, chat_id, await rank_card(chat_id, user), reply_to=message, markup=await profile_kb(bot))
        elif name == "tops":
            await say(bot, chat_id, "🏆 <b>Топы</b>: выбирай 👇", reply_to=message, markup=kb(TOPS_KB_ROWS))
        elif name == "profile":
            await say(bot, chat_id, SHOP_HINT, reply_to=message, markup=await profile_kb(bot, "🛒 Открыть в личке"))
        elif name == "bonus":
            await say(bot, chat_id, await bonus_text(user), reply_to=message)
        elif name in ("rich", "ranks", "global"):
            await say(bot, chat_id, await top_text(chat_id, name), reply_to=message)
        elif name == "marr":
            from bot.handlers.economy.common import marriages_text
            await say(bot, chat_id, await marriages_text(chat_id), reply_to=message)
        elif name == "dicehelp":
            await say(bot, chat_id, DICE_HELP, reply_to=message)
        elif name in ("dice", "gift"):
            await _with_target(bot, message, name, int(arg))
    except Exception:
        log.exception("Экономика: команда %s в чате %s не выполнилась", name, chat_id)


async def send_sticker(bot: Bot, chat_id: int, user_id: int, reply_to: Message | None = None) -> None:
    """Стикер профиля перед карточкой: его видят все в чате (ставится в личке, 🎨 Оформление)."""
    sticker = (await store.wallet(user_id))["sticker"]
    if not sticker:
        return
    from bot.services.out import reply_params
    try:
        await bot.send_sticker(chat_id, sticker, reply_parameters=reply_params(reply_to))
    except Exception:
        pass


async def bonus_text(user: User) -> str:
    got = await service.claim_bonus(user.id, name_of(user))
    if not got:
        return f"🎁 {mention(user.id, name_of(user))}, бонус уже забран сегодня. Приходи завтра, серия растёт!"
    amount, streak = got
    level = (await store.wallet(user.id))["level"]
    return await texts.render("eco_bonus", кто=mention(user.id, name_of(user)), сколько=catalog.num(amount),
                              серия=streak, завтра=catalog.num(service.next_bonus(streak, level)))


async def _with_target(bot: Bot, message: Message, name: str, amount: int) -> None:
    """Кости и переводы: работают только ответом на сообщение живого человека."""
    chat_id, user = message.chat.id, message.from_user
    rt = message.reply_to_message
    target = rt.from_user if rt and rt.from_user and not rt.from_user.is_bot and not rt.forum_topic_created else None
    if not target:
        hint = "/dice 1000" if name == "dice" else "/give 1000"
        whom = "играть" if name == "dice" else "делиться"
        await say(bot, chat_id, f"напиши <b>{hint}</b> ответом на сообщение того, с кем {whom}", reply_to=message)
        return
    a_name, b_name = name_of(user), name_of(target)
    if name == "gift":
        why = await service.gift(user.id, a_name, target.id, b_name, amount)
        text = why or await texts.render("eco_gift", от=mention(user.id, a_name), кому=mention(target.id, b_name),
                                         сколько=catalog.num(amount))
        await say(bot, chat_id, text, reply_to=message)
        return
    d = await service.start_duel(chat_id, user.id, a_name, target.id, b_name, amount)
    if isinstance(d, str):
        await say(bot, chat_id, d, reply_to=message)
        return
    text = await texts.render("eco_dice_call", от=mention(user.id, a_name), кому=mention(target.id, b_name),
                              ставка=catalog.num(amount))
    await say(bot, chat_id, text, reply_to=message,
              markup=kb([[("✅ Принять", f"eco:da:{d.id}", "success"), ("🏳 Сдаться", f"eco:dd:{d.id}")]]))


# ---------- кубики от участников ----------

@router.message(F.chat.type.in_(GROUPS), F.dice)
async def on_dice(message: Message, bot: Bot) -> None:
    """Считаются только 🎲 от двух игроков и по очереди. Чужие и пересланные кубики игнорируются."""
    if message.dice.emoji != "🎲" or message.forward_origin or not message.from_user:
        return
    chat_id, value = message.chat.id, message.dice.value
    result, d = await service.roll(chat_id, message.from_user.id, value)
    if not result:
        return
    await asyncio.sleep(DICE_DELAY)
    a, b = mention(d.a, d.a_name), mention(d.b, d.b_name)
    if result == "wait":
        other = b if message.from_user.id == d.a else a
        me = a if message.from_user.id == d.a else b
        text = f"{me} выбросил <b>{value}</b>. Теперь {other}, кидай 🎲"
    elif result == "tie":
        text = f"🤝 Ничья {value}:{value}! Перебрасывайте, оба кидайте 🎲"
    else:
        va, vb = d.rolls[d.a], d.rolls[d.b]
        win_id, win_name = (d.a, d.a_name) if va > vb else (d.b, d.b_name)
        text = await texts.render("eco_dice_win", победитель=mention(win_id, win_name), банк=catalog.num(d.bet * 2),
                                  первый=a, очки1=va, второй=b, очки2=vb)
    await say(bot, chat_id, text, reply_to=message)


# ---------- кнопки в чате ----------

@router.callback_query(F.data.startswith("eco:"))
async def on_button(cb: CallbackQuery, bot: Bot) -> None:
    """Кнопки работают для того, кто нажал: его кошелёк, его игра."""
    if not cb.message or cb.message.chat.type not in GROUPS:
        return await cb.answer()
    chat = await db.get_chat(cb.message.chat.id)
    if not hooks.enabled(chat) or not chat["approved"]:
        return await cb.answer("деньги и Жизнь в этом чате выключены", show_alert=True)
    action, chat_id, user = cb.data.split(":")[1], chat["chat_id"], cb.from_user
    try:
        if action == "w":
            await cb.answer()
            await send_sticker(bot, chat_id, user.id)
            await say(bot, chat_id, await rank_card(chat_id, user), markup=await profile_kb(bot))
        elif action == "b":
            await cb.answer()
            await say(bot, chat_id, await bonus_text(user))
        elif action == "shop":
            await cb.answer()
            await say(bot, chat_id, "🛒 Магазин домов и животных в личке бота, у каждого свой",
                      markup=await profile_kb(bot, "🛒 Открыть магазин"))
        elif action == "fam":
            await cb.answer()
            from bot.handlers.economy.life import family_text
            await say(bot, chat_id, await family_text(user.id, name_of(user), chat_id))
        elif action in ("rich", "ranks", "global"):
            await cb.answer()
            await say(bot, chat_id, await top_text(chat_id, action))
        elif action in ("marr", "marrg"):
            from bot.handlers.economy.common import marriages_text
            await cb.answer()
            await say(bot, chat_id, await marriages_text(chat_id if action == "marr" else None))
        elif action == "tops":
            await cb.answer()
            await say(bot, chat_id, "🏆 <b>Топы</b>: выбирай 👇", markup=kb(TOPS_KB_ROWS))
        elif action == "dice":
            await cb.answer()
            await say(bot, chat_id, DICE_HELP)
        elif action in ("da", "dd"):
            parts = cb.data.split(":")
            duel_id = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None
            await _duel_button(cb, chat_id, user, action, duel_id)
        else:
            await cb.answer()
    except Exception:
        log.exception("Экономика: кнопка %s в чате %s", cb.data, chat_id)
        await cb.answer("что-то пошло не так, попробуй ещё раз", show_alert=True)


async def _edit(cb: CallbackQuery, text: str, markup=None) -> None:
    await cb.answer()
    try:
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception:
        await cb.message.answer(text, parse_mode="HTML", reply_markup=markup)


async def _duel_button(cb: CallbackQuery, chat_id: int, user: User, action: str, duel_id: int | None) -> None:
    """Кнопки помнят номер своей игры: при нескольких играх в чате каждая кнопка трогает только свою."""
    if action == "da":
        why, d = await service.accept_duel(chat_id, user.id, duel_id)
        if why:
            return await cb.answer(why, show_alert=True)
        await _edit(cb, await texts.render("eco_dice_go", банк=catalog.num(d.bet * 2), первый=mention(d.a, d.a_name),
                                           второй=mention(d.b, d.b_name)),
                    kb([[("🏳 Сдаться", f"eco:dd:{d.id}")]]))
        return
    result, d = await service.give_up(chat_id, user.id, duel_id)
    if not result:
        return await cb.answer("ты не участвуешь в этой игре", show_alert=True)
    loser = mention(user.id, d.a_name if user.id == d.a else d.b_name)
    if result == "cancel":
        await _edit(cb, f"🏳 {loser} отказался от игры. Ставка не списана.")
    else:
        win_id, win_name = (d.b, d.b_name) if user.id == d.a else (d.a, d.a_name)
        await _edit(cb, f"🏳 {loser} сдался. {mention(win_id, win_name)} забирает <b>{catalog.money(d.bet * 2)}</b>")
