"""🎲 Рандом для розыгрышей: админ с правом бана пишет «рандом 30» и бот отвечает: 🎲 Рандом: 17.
Включается в фишках чата (по умолчанию выключено). Остальные «рандом 30» не трогает: обычная болтовня."""

import re
import secrets

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.types import Message

from bot import config
from bot.services.out import say

router = Router(name="rand")

_RE = re.compile(r"^(?:/)?(?:рандом|random|ранд)(?:@\w+)?\s+(\d{1,9})\s*$", re.I)
MAX = 1_000_000


def parse(text: str) -> int | None:
    m = _RE.match((text or "").strip())
    return int(m.group(1)) if m else None


def card(n: int) -> str:
    return f"🎲 Рандом: <b>{n}</b>"


async def can_roll(bot: Bot, message: Message) -> bool:
    """Владельцы бота, создатель чата, админ с правом бана, анонимный админ."""
    if message.sender_chat and message.sender_chat.id == message.chat.id:
        return True
    u = message.from_user
    if not u:
        return False
    if u.id in config.OWNER_IDS or u.id in config.CREATOR_IDS:
        return True
    try:
        m = await bot.get_chat_member(message.chat.id, u.id)
    except Exception:
        return False
    return m.status == "creator" or (m.status == "administrator" and bool(getattr(m, "can_restrict_members", False)))


def _filter(message: Message) -> bool:
    return message.chat.type in ("group", "supergroup") and parse(message.text or "") is not None


@router.message(F.text, _filter)
async def on_rand(message: Message, bot: Bot, chat_row=None) -> None:
    if not chat_row or not chat_row["rand"] or not await can_roll(bot, message):
        raise SkipHandler   # выключено или пишет не админ: обычная болтовня
    top = parse(message.text)
    if top < 1:
        raise SkipHandler   # рандом 0: не розыгрыш
    if top > MAX:
        await say(bot, message.chat.id, f"🎲 Максимум {MAX}, например: рандом 100", reply_to=message)
        return
    await say(bot, message.chat.id, card(secrets.randbelow(top) + 1), reply_to=message)
