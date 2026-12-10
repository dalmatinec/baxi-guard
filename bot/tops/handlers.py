"""Команды топов в чате: выдать и забрать могут админы, список видят все."""

from datetime import datetime

from aiogram import Bot
from aiogram.types import Message

from bot import config
from bot.moderation import actions, logic, targets
from bot.services.out import say
from bot.textutil import esc, mention
from bot.tops import store
from bot.tops.texts import render


async def add(message: Message, bot: Bot, args: logic.Args) -> None:
    found = await targets.resolve(bot, message, args.target)
    if isinstance(found, targets.Miss):
        return await actions.error(bot, message, found.key, юзер=esc(found.query))
    await store.add(message.chat.id, found.user_id, found.name, message.from_user.id if message.from_user else 0)
    await say(bot, message.chat.id, await render("top_added", кто=mention(found.user_id, found.name)), reply_to=message)


async def remove(message: Message, bot: Bot, args: logic.Args) -> None:
    found = await targets.resolve(bot, message, args.target)
    if isinstance(found, targets.Miss):
        return await actions.error(bot, message, found.key, юзер=esc(found.query))
    who = mention(found.user_id, found.name)
    if not await store.remove(message.chat.id, found.user_id):
        sent = await say(bot, message.chat.id, await render("top_not", кто=who), reply_to=message)
        return actions.delete_later(bot, sent, 10)
    await say(bot, message.chat.id, await render("top_removed", кто=who), reply_to=message)


async def listing(message: Message, bot: Bot) -> None:
    rows = await store.listing(message.chat.id)
    title = esc(message.chat.title or "")
    if not rows:
        return await say(bot, message.chat.id, await render("top_empty", чат=title), reply_to=message)
    lines = [f"{i}. {mention(r['user_id'], r['name'])} · с {datetime.fromtimestamp(r['ts'], config.TZ):%d.%m}"
             for i, r in enumerate(rows, 1)]
    await say(bot, message.chat.id, await render("top_list", чат=title, сколько=len(rows), список="\n".join(lines)),
              reply_to=message)
