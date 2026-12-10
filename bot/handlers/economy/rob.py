"""Ограбление в чате: ответом на сообщение /rob или «ограбить». Без ответа: правила. Логика: bot/economy/rob.py."""

import logging
import random
import re

from aiogram import Bot, F, Router
from aiogram.types import Message

from bot.economy import catalog, hooks, rob
from bot.handlers.economy.common import name_of
from bot.middlewares import GROUPS
from bot.services.out import say
from bot.textutil import mention

log = logging.getLogger(__name__)
router = Router(name="economy_rob")
CMD = re.compile(r"^\s*(/rob|ограбить|грабить|ограбление|грабёж|грабеж|гоп[- ]?стоп)(@\w+)?\s*[!?.]*\s*$", re.I)
WIN = ["🦹 {thief} подкрался сзади и обчистил карманы {victim}",
       "🦹 {thief} отвлёк {victim} разговором и тихо вытащил кошелёк",
       "🦹 {thief} провернул дело чисто: {victim} даже не заметил"]
FAIL = ["🚔 {thief} полез в карман к {victim} и попался",
        "🚔 {victim} поймал {thief} за руку прямо на месте",
        "🚔 {thief} споткнулся на выходе, и {victim} всё понял"]


def _filter(message: Message, chat_row=None) -> bool:
    return hooks.enabled(chat_row) and bool(message.from_user) and bool(CMD.match(message.text or ""))


async def help_text() -> str:
    c = await rob.cfg()
    return ("🦹 <b>Ограбление</b>\n\n"
            "Ответь на сообщение человека: <b>ограбить</b> или /rob\n"
            f"Шанс: <b>{c['chance']}%</b>. Удача: забираешь {c['loot']}% его наличных, "
            f"не больше {catalog.money(c['max_take'])}\n"
            "Провал: штраф половина от того, что хотел унести (не больше половины твоих), уходит ему\n"
            f"Грабить можно раз в {c['cooldown_h']} ч, одного и того же раз в {c['same_h']} ч\n"
            f"У него должно быть от {catalog.money(c['min_victim'])}, у тебя от {catalog.money(c['min_self'])}, "
            "и он должен был писать в чате за последние сутки")


@router.message(F.chat.type.in_(GROUPS), F.text, _filter)
async def on_rob(message: Message, bot: Bot) -> None:
    chat_id, thief = message.chat.id, message.from_user
    target = message.reply_to_message.from_user if message.reply_to_message else None
    try:
        if not target:
            return await say(bot, chat_id, await help_text(), reply_to=message)
        why = await rob.check(chat_id, thief.id, target.id, target.is_bot)
        if why:
            return await say(bot, chat_id, why, reply_to=message)
        res = await rob.attempt(thief.id, target.id)
        who = {"thief": mention(thief.id, name_of(thief)), "victim": mention(target.id, name_of(target))}
        if res["ok"]:
            text = random.choice(WIN).format(**who) + f"\n<b>+{catalog.money(res['amount'])}</b>"
        else:
            text = random.choice(FAIL).format(**who)
            text += (f"\nШтраф <b>{catalog.money(res['amount'])}</b> ушёл пострадавшему" if res["amount"]
                     else "\nВзять с тебя нечего, отпустили")
        text += f"\n👛 Баланс: <b>{catalog.money(res['thief_coins'])}</b>"
        await say(bot, chat_id, text, reply_to=message)
    except Exception:
        log.exception("Ограбление в чате %s", chat_id)
