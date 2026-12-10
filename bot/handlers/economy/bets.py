"""Ставки в чате командами: /slot 1000 (слот 1000), /cube (кубик), /darts (дартс), /bowl (боулинг),
/ball (баскет), /goal (футбол). Сумма от 100 до 1 000 000, можно «5к», «1млн». Без суммы: правила игры.
Слоты бот крутит сам. В остальных кидает сам человек: бот присылает нужный кубик (жмёшь и «Отправить»),
считается один свежий бросок этого человека за 60 секунд, иначе ставка возвращается. Бакси комментирует
игры фразой от ИИ так же часто, как влезает в разговор в чате (на 777 всегда). На 777 Бакси
комментирует (ИИ). Служебные ответы (не хватает, пауза, лимит) сами удаляются через 30 секунд.
Выключается в настройках чата: Фишки → Ставки. Логика: bot/economy/bets.py."""

import asyncio
import logging
import re

from aiogram import Bot, F, Router
from aiogram.types import Message

from bot.economy import bets, catalog, hooks
from bot.handlers.economy.common import name_of
from bot.middlewares import GROUPS
from bot.services.out import reply_params, say
from bot.textutil import esc, mention

log = logging.getLogger(__name__)
router = Router(name="economy_bets")

WORDS = {"slot": r"/slot|слоты?", "cube": r"/cube|кубик", "darts": r"/darts|дартс", "bowl": r"/bowl|боулинг",
         "ball": r"/ball|баскет(бол)?", "goal": r"/goal|футбол"}
RX = re.compile(r"^\s*(" + "|".join(f"(?P<{k}>{v})" for k, v in WORDS.items()) + r")(@\w+)?(?:\s+(?P<amount>.{1,15}))?\s*$",
                re.I)
WAIT = {"slot": 2.2, "cube": 3.5, "darts": 3.0, "bowl": 3.8, "ball": 3.8, "goal": 3.8}   # сколько крутится анимация


async def bets_filter(message: Message, chat_row=None) -> dict | bool:
    if not hooks.enabled(chat_row) or not message.from_user or not message.text:
        return False
    m = RX.match(message.text)
    if not m:
        return False
    game = next(k for k in WORDS if m.group(k))
    if not m.group("amount") and not message.text.strip().startswith("/"):
        return False   # просто «футбол» в разговоре это не ставка; правила только по /slot без суммы
    return {"bet": (game, m.group("amount") or "")}


async def temp(bot: Bot, chat_id: int, text: str, reply_to: Message, ttl: int = 30) -> None:
    """Служебный ответ, который сам исчезает: не засоряет чат."""
    sent = await say(bot, chat_id, text, reply_to=reply_to)

    async def _drop():
        await asyncio.sleep(ttl)
        try:
            await bot.delete_message(chat_id, sent.message_id)
        except Exception:
            pass
    asyncio.create_task(_drop())


@router.message(F.chat.type.in_(GROUPS), F.text, bets_filter)
async def on_bet(message: Message, bot: Bot, bet: tuple[str, str], chat_row) -> None:
    game, raw = bet
    chat_id, user = message.chat.id, message.from_user
    emoji, title, rule = bets.GAMES[game]
    if not chat_row["bets"]:
        return await temp(bot, chat_id, "🔒 Ставки в этом чате выключены", message)
    if not raw:
        return await say(bot, chat_id, f"{emoji} <b>{title}</b>\n{rule}\n\nСтавка: <b>/{game} 1000</b>, от "
                                       f"{catalog.num(bets.BET_MIN)} до {catalog.money(bets.BET_MAX)}", reply_to=message)
    amount = bets.parse_amount(raw)
    if amount is None:
        return await temp(bot, chat_id, f"Напиши сумму числом: /{game} 1000", message)
    name = name_of(user)
    if game != "slot" and bets.has_throw(chat_id, user.id):
        return await temp(bot, chat_id, "🎲 Сначала кинь по прошлой ставке", message)
    if game != "slot" and bets.chat_busy(chat_id):
        return await temp(bot, chat_id, f"⏳ В чате уже {bets.CHAT_MAX} игр, подожди, пока кто-нибудь доиграет", message)
    why = await bets.check_and_take(user.id, name, amount, limits=game != "slot")   # слоты без ограничений
    if why:
        return await temp(bot, chat_id, why, message)
    if game != "slot":   # кидает сам человек: бот даёт нужный кубик, чтобы не искать
        bets.wait_throw(chat_id, user.id, game, amount)
        await say(bot, chat_id, f"{emoji} Ставка <b>{catalog.money(amount)}</b> принята", reply_to=message)
        try:
            await bot.send_dice(chat_id, emoji=emoji)   # нужный кубик под рукой: нажал и отправил свой
        except Exception:
            pass
        return
    try:
        dice = await bot.send_dice(chat_id, emoji=emoji, reply_parameters=reply_params(message))
    except Exception as exc:   # не удалось кинуть: возвращаем ставку
        from bot.economy import store
        await store.add_coins(user.id, amount)
        log.info("Кубик не кинулся в %s: %s", chat_id, exc)
        return
    await asyncio.sleep(WAIT[game])
    await _result(bot, chat_id, user.id, name, game, amount, dice.dice.value, dice)


async def _result(bot: Bot, chat_id: int, user_id: int, name: str, game: str, amount: int, value: int,
                  reply_to: Message) -> None:
    win, what, mult = await bets.settle(user_id, amount, game, value)
    who = mention(user_id, name)
    if mult >= 25:
        text = f"🎉 {esc(what)}! {who} забирает <b>{catalog.money(win)}</b>"
    elif mult > 1:
        text = f"✅ {who}: {esc(what)}, <b>+{catalog.money(win - amount)}</b>"
    elif mult == 1:
        text = f"😅 {who}: {esc(what)}"
    else:
        text = f"😔 {who}: {esc(what)}, −{catalog.money(amount)}"
    from bot.economy import store
    text += f"\n👛 Баланс: <b>{catalog.money((await store.wallet(user_id))['coins'])}</b>"
    await say(bot, chat_id, text, reply_to=reply_to)
    await _comment(bot, chat_id, name, game, amount, win, mult)


async def _comment(bot: Bot, chat_id: int, name: str, game: str, amount: int, win: int, mult: float) -> None:
    """Бакси комментирует игру фразой от ИИ: на 777 всегда, иначе так же часто, как сам влезает в разговор
    в этом чате (частота из настроек чата), и не в тихие часы и не во время «помолчи»."""
    import random
    import time as _t
    from datetime import datetime

    from bot import config, db, presets, prompts
    from bot.handlers.economy.life import _ai_line
    from bot.services import plans
    chat = await db.get_chat(chat_id)
    if not chat:
        return
    if mult < 25:
        chance, _ = plans.effective(chat)
        hour = datetime.now(config.TZ).hour
        if (random.random() >= chance or chat["quiet_until"] > _t.time()
                or presets.in_quiet(hour, chat["quiet_from"], chat["quiet_to"])):
            return
    title = bets.GAMES[game][1].lower()
    outcome = ("сорвал джекпот 777" if mult >= 25 else f"выиграл {catalog.num(win - amount)}" if mult > 1
               else "отбил ставку" if mult == 1 else f"проиграл {catalog.num(amount)}")
    try:
        line = await _ai_line(chat_id, prompts.bet_task(name, title, outcome))
        if line:
            await say(bot, chat_id, f"💬 {esc(line)}")
    except Exception:
        pass


# ---------- бросок самого человека по его ставке ----------

async def throw_filter(message: Message) -> dict | bool:
    """Свежий бросок от самого человека (не пересланный, не через бота), если он ждал бросок этим эмодзи."""
    if not message.dice or not message.from_user or message.forward_origin or message.via_bot:
        return False
    found = bets.take_throw(message.chat.id, message.from_user.id, message.dice.emoji)
    return {"throw": found} if found else False


@router.message(F.chat.type.in_(GROUPS), F.dice, throw_filter)
async def on_throw(message: Message, bot: Bot, throw: tuple[str, int]) -> None:
    game, amount = throw
    await asyncio.sleep(WAIT[game])
    await _result(bot, message.chat.id, message.from_user.id, name_of(message.from_user), game, amount,
                  message.dice.value, message)
