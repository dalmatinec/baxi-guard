"""Кто считается админом: владельцы бота из OWNER_IDS, админы и создатель чата,
и анонимный админ (пишет от имени группы). Ответ Telegram кэшируем на 5 минут."""

import time

from aiogram import Bot
from aiogram.types import Message

from bot import config

_cache: dict[tuple[int, int], tuple[float, bool]] = {}
TTL = 300


async def is_admin(bot: Bot, message: Message) -> bool:
    chat_id = message.chat.id
    if message.sender_chat and message.sender_chat.id == chat_id:
        return True  # анонимный админ
    if not message.from_user:
        return False
    return await is_admin_id(bot, chat_id, message.from_user.id)


async def is_admin_id(bot: Bot, chat_id: int, user_id: int) -> bool:
    if user_id in config.OWNER_IDS:
        return True
    key = (chat_id, user_id)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        ok = member.status in ("administrator", "creator")
    except Exception:
        ok = False
    _cache[key] = (time.time(), ok)
    return ok


# права, по которым видно настоящего админа, а не «админа для красоты» без прав
REAL_RIGHTS = ("can_pin_messages", "can_delete_messages", "can_promote_members", "can_change_info")
_real_cache: dict[tuple[int, int], tuple[float, bool]] = {}


async def is_real_admin(bot: Bot, message: Message) -> bool:
    """Владелец бота, создатель чата, анонимный админ или админ хотя бы с одним правом: закреплять, удалять,
    назначать админов, менять профиль чата. Админ без этих прав (только плашка) не считается."""
    chat_id = message.chat.id
    if message.sender_chat and message.sender_chat.id == chat_id:
        return True
    if not message.from_user:
        return False
    user_id = message.from_user.id
    if user_id in config.OWNER_IDS:
        return True
    key = (chat_id, user_id)
    hit = _real_cache.get(key)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    try:
        m = await bot.get_chat_member(chat_id, user_id)
        ok = m.status == "creator" or (m.status == "administrator"
                                       and any(getattr(m, r, False) for r in REAL_RIGHTS))
    except Exception:
        ok = False
    _real_cache[key] = (time.time(), ok)
    return ok
