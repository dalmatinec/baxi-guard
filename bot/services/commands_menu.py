"""Меню команд по кнопке /: своё в личке, в группах для всех и для админов групп, у владельца."""

import logging

from aiogram import Bot
from aiogram.types import (BotCommand, BotCommandScopeAllChatAdministrators, BotCommandScopeAllGroupChats,
                           BotCommandScopeAllPrivateChats, BotCommandScopeChat)

from bot import config

log = logging.getLogger(__name__)

PRIVATE = [("start", "Главное меню"), ("profile", "Профиль: деньги, семья, дом"),
           ("mychats", "Мои чаты: настроить бота"), ("ads", "Реклама в чатах"),
           *([("mybot", "Свой бот")] if config.IS_MAIN else []),
           ("support", "Поддержка"), ("paysupport", "Вопрос по оплате"), ("terms", "Правила и оплата")]
# в меню по кнопке / только главное, остальные команды в /baksi (там они нажимаются прямо из текста)
GROUP = [("baksi", "Что я умею: все команды"), ("me", "Мой профиль"), ("top", "Топы чата"), ("dice", "Дуэль костей"), ("rob", "Ограбить (ответом)"),
         ("bonus", "Бонус дня"), ("work", "Смена на работе"), ("slot", "Слоты на 💵"), ("shop", "Магазин: дома и животные"), ("family", "Моя семья"), ("quiz", "Викторина"), ("results", "Итоги дня"),
         ("text", "Голосовое в текст (ответом)"), ("autotext", "Расшифровывать все голосовые"), ("horo", "Гороскоп на сегодня"), ("weather", "Погода"), ("rates", "Курсы валют и крипта"), ("news", "Новости: 5 главных")]
if config.LITE:   # облегчённая версия «для актива»: без денег, игр, итогов и гороскопа
    PRIVATE = [("start", "Главное меню"), ("mychats", "Мои чаты: настроить бота"), ("support", "Поддержка"),
               ("terms", "Правила")]
    GROUP = [(config.HELP_CMD, "Что я умею"), ("text", "Голосовое в текст (ответом)"),
             ("autotext", "Расшифровывать все голосовые")]
# «что тут было» не команда: просят словами («бакси, что тут было»), поэтому в меню её нет
ADMIN = [("settings", "Настройки бота в этом чате"), ("call", "Зазывала"), ("quiet", "Помолчать час")]
# видишь только ты, в личке с ботом
OWNER = [("admin", "Админка"), ("health", "Состояние сервера"), ("preview", "Итоги картинками, только мне"),
         ("backup", "Бэкап сейчас"), ("voicetest", "Проверить голос"), ("maint", "Режим «меня обновляют»"), ("give", "Выдать 💵"), ("chats", "Чаты"), ("profile", "Мой профиль и тесты"),
         ("start", "Меню как у людей"), ("cancel", "Отменить ввод")]
if config.LITE:
    OWNER = [x for x in OWNER if x[0] not in ("preview", "give", "profile")]


def _cmds(items: list[tuple[str, str]]) -> list[BotCommand]:
    return [BotCommand(command=c, description=d) for c, d in items]


async def set_commands(bot: Bot) -> None:
    """Меню команд по кнопке /: в личке, в группах для всех и отдельно для админов групп."""
    try:
        await bot.set_my_commands(_cmds(PRIVATE), scope=BotCommandScopeAllPrivateChats())
        await bot.set_my_commands(_cmds(GROUP), scope=BotCommandScopeAllGroupChats())
        await bot.set_my_commands(_cmds(ADMIN + GROUP), scope=BotCommandScopeAllChatAdministrators())
        for owner in config.OWNER_IDS:
            await bot.set_my_commands(_cmds(OWNER), scope=BotCommandScopeChat(chat_id=owner))
    except Exception as exc:
        log.warning("Команды не установились: %s", exc)


