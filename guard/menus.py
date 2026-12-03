"""Меню команд по кнопке /. Команды лички видны только в личке, команды чата только в чате.
Команды модерации видит только тот, у кого есть роль в этом чате (меню на человека в чате):
участникам и админам Telegram без роли в чате виден только /profile."""

import asyncio
import logging

from aiogram import Bot
from aiogram.types import (BotCommand, BotCommandScopeAllChatAdministrators, BotCommandScopeAllGroupChats,
                           BotCommandScopeAllPrivateChats, BotCommandScopeChat, BotCommandScopeChatMember)

from guard import config, db, perms

log = logging.getLogger(__name__)

# описание: русское слово, потом что делает. Русские слова работают так же, как латинские команды
PRIVATE = [("start", "меню: главное меню"), ("settings", "настройки: мои чаты"), ("faq", "помощь: справка и поиск"),
           ("cancel", "отмена: отменить ввод")]
OWNER_DM = [("admin", "админка: все чаты и здоровье бота"), *PRIVATE]
GROUP = [("profile", "профиль: мой профиль"), ("stat", "стата: активность чата"), ("info", "инфо: паспорт чата"),
         ("faq", "справка")]
_TAIL = [("profile", "профиль"), ("stat", "стата: активность"), ("info", "инфо: паспорт чата"), ("faq", "справка")]
_PUNISH = [("mute", "мут: ответом, время, причина"), ("unmute", "размут"), ("warn", "варн: предупреждение"),
           ("unwarn", "снять варн")]
_CLEAN = [("del", "удалить: ответом"), ("pin", "закреп: ответом"), ("unpin", "открепить")]
_GAMES = [("game", "игра: запустить"), ("list", "список"), ("close", "закрыть: список"),
          ("open", "открыть: список"), ("fk", "фк 30: сколько сообщений"), ("random", "рандом 36"),
          ("top", "+топ: ответом"), ("endgame", "конец игры"), ("dolg", "долг текст: ответом, победителю"),
          ("undolg", "-долг: закрыть"), ("dolgi", "долги: список")]
HOST = [*_GAMES, *_TAIL]
JUNIOR = [*_PUNISH, *_CLEAN, *_TAIL]
_TRIG = [("addt", "+тр слово: ответом, сохранить"), ("delt", "-тр слово: удалить"), ("triggers", "тр: список")]
MOD = [*_PUNISH, ("ban", "бан: ответом, время, причина"), ("unban", "разбан"), ("kick", "кик: выгнать без бана"),
       *_CLEAN, ("link", "ссылка: приглашение"), ("attack", "атака: режим атаки"), *_GAMES, *_TRIG, *_TAIL]
ADMIN = [*MOD[:-len(_TAIL)], ("role", "роль: ответом, выбор кнопкой"), ("allow", "+доверие: в белый список"),
         ("unallow", "-доверие: из белого списка"), ("welcome", "приветствие: как выглядит"),
         ("setwelcome", "+приветствие: ответом на сообщение"), ("welcomeoff", "-приветствие: выключить"),
         ("captcha", "капча: кнопка, пример, эмодзи, выкл"), ("settings", "настройки: кнопка в личку"), *_TAIL]
OWNER = ADMIN
BY_ROLE = {perms.HOST: HOST, perms.JUNIOR: JUNIOR, perms.MOD: MOD, perms.ADMIN: ADMIN, perms.OWNER: OWNER}
# команды без меню, которые бот тоже понимает
HIDDEN = {"chat", "untop", "add", "remove", "leave", "trust", "untrust", "mod", "adm", "unmod", "resetnick",
          "help", "start"}


def all_names() -> set[str]:
    """Все латинские команды бота: на них триггеры не отвечают."""
    names = set(HIDDEN)
    for items in (OWNER_DM, GROUP, ADMIN, HOST, JUNIOR):
        names.update(c for c, _ in items)
    return names


def _cmds(items: list[tuple[str, str]]) -> list[BotCommand]:
    return [BotCommand(command=c, description=d) for c, d in items]


async def set_commands(bot: Bot) -> None:
    try:
        await bot.set_my_commands(_cmds(PRIVATE), scope=BotCommandScopeAllPrivateChats())
        await bot.set_my_commands(_cmds(GROUP), scope=BotCommandScopeAllGroupChats())
        await bot.set_my_commands(_cmds(GROUP), scope=BotCommandScopeAllChatAdministrators())
        for owner in config.OWNER_IDS:
            try:
                await bot.set_my_commands(_cmds(OWNER_DM), scope=BotCommandScopeChat(chat_id=owner))
            except Exception:
                pass  # владелец ещё не писал боту
    except Exception as exc:
        log.warning("Не задал меню команд: %s", exc)


async def refresh_member(bot: Bot, chat_id: int, user_id: int) -> None:
    """Меню человека в чате по его роли: модератор, админ, владелец или обычное (только /profile)."""
    scope = BotCommandScopeChatMember(chat_id=chat_id, user_id=user_id)
    try:
        r = await perms.role(bot, chat_id, user_id)
        if r in BY_ROLE:
            await bot.set_my_commands(_cmds(BY_ROLE[r]), scope=scope)
        else:
            await bot.delete_my_commands(scope=scope)
    except Exception as exc:
        log.info("Не обновил меню %s в %s: %s", user_id, chat_id, exc)


async def refresh_chat(bot: Bot, chat_id: int) -> None:
    """Меню создателя и всех, у кого есть роль в чате."""
    users = {r["user_id"] for r in await db.rights_list(chat_id)}
    try:
        for m in await bot.get_chat_administrators(chat_id):
            if m.status == "creator" and not m.user.is_bot:
                users.add(m.user.id)
    except Exception:
        pass
    for uid in users:
        await refresh_member(bot, chat_id, uid)
        await asyncio.sleep(0.2)


async def refresh_all_once(bot: Bot) -> None:
    """Один раз после обновления: разложить меню по всем чатам (в фоне, с паузами)."""
    if await db.kv_get("menus_v8") == "1":
        return
    for chat in await db.all_chats():
        await refresh_chat(bot, chat["chat_id"])
    await db.kv_set("menus_v8", "1")
