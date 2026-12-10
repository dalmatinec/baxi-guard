"""Команды должников в чате. Записать и закрыть могут админы, список видят все."""

import time
from datetime import datetime

from aiogram import Bot
from aiogram.types import Message

from bot import config
from bot.debts import store
from bot.debts.texts import render
from bot.middlewares import real_reply
from bot.moderation import actions, logic, targets
from bot.services.out import say
from bot.textutil import esc, mention


def _date(ts: float) -> str:
    return datetime.fromtimestamp(ts, config.TZ).strftime("%d.%m")


async def add(message: Message, bot: Bot, args: logic.Args) -> None:
    if args.target.isdigit() and real_reply(message) is not None:
        # ответом на сообщение: «+долг 10000» это сумма, а не ID человека
        args.reason, args.target = f"{args.target} {args.reason}".strip(), ""
    found = await targets.resolve(bot, message, args.target)
    if isinstance(found, targets.Miss):
        return await actions.error(bot, message, found.key, юзер=esc(found.query))
    if not args.reason:
        sent = await say(bot, message.chat.id, await render("debt_need_what"), reply_to=message)
        return actions.delete_later(bot, sent, 10)
    by = message.from_user.id if message.from_user else 0
    await store.add(message.chat.id, found.user_id, found.name, args.reason, by)
    html = await render("debt_added", кто=mention(found.user_id, found.name), что=esc(args.reason),
                        дата=_date(time.time()))
    await say(bot, message.chat.id, html, reply_to=message)


async def close(message: Message, bot: Bot, args: logic.Args) -> None:
    found = await targets.resolve(bot, message, args.target)
    if isinstance(found, targets.Miss):
        return await actions.error(bot, message, found.key, юзер=esc(found.query))
    debts = await store.open_of(message.chat.id, found.user_id)
    who = mention(found.user_id, found.name)
    if not debts:
        sent = await say(bot, message.chat.id, await render("debt_none_user", кто=who), reply_to=message)
        return actions.delete_later(bot, sent, 10)
    await store.close_all(message.chat.id, found.user_id)
    what = ", ".join(esc(d["what"]) for d in debts)
    html = await render("debt_closed", кто=who, что=what, срок=logic.days_ago(debts[0]["ts"], time.time(), "меньше дня"))
    await say(bot, message.chat.id, html, reply_to=message)


async def card(chat_id: int, title: str) -> str:
    rows = await store.open_in_chat(chat_id)
    if not rows:
        return await render("debt_empty", чат=esc(title))
    now = time.time()
    sep = await render("debt_sep")
    people: dict[int, list] = {}
    for r in rows:
        people.setdefault(r["user_id"], []).append(r)
    blocks = []
    for uid, items in people.items():
        lines = [await render("debt_line", что=esc(d["what"]), дата=_date(d["ts"]), срок=logic.days_ago(d["ts"], now))
                 for d in items]
        blocks.append(await render("debt_person", кто=mention(uid, items[-1]["name"]), долги="\n".join(lines)))
    n_people, n_debts = len(people), len(rows)
    total = (f"{n_people} {logic.plural(n_people, ('человек', 'человека', 'человек'))} · "
             f"{n_debts} {logic.plural(n_debts, ('долг', 'долга', 'долгов'))}")
    return await render("debt_card", чат=esc(title), разделитель=sep, список=f"\n{sep}\n".join(blocks), итог=total)


async def listing(message: Message, bot: Bot) -> None:
    await say(bot, message.chat.id, await card(message.chat.id, message.chat.title or ""), reply_to=message)
