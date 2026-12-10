"""Ошибка в любом обработчике не роняет бота: aiogram продолжает работать, а мы пишем её в лог и раз в
10 минут на один вид ошибки сообщаем владельцу в личку, чтобы не засыпать его одинаковыми сообщениями.
Ответы Telegram «подожди» и «сообщение не изменилось» ошибками не считаем."""

import logging
import time

from aiogram.types import ErrorEvent

from bot.textutil import esc

log = logging.getLogger(__name__)
QUIET = ("message is not modified", "query is too old", "message to delete not found", "message can't be deleted",
         "bot was blocked", "chat not found", "have no rights", "not enough rights")
_sent: dict[str, float] = {}


async def on_error(event: ErrorEvent) -> bool:
    exc = event.exception
    text = str(exc)
    if any(q in text.lower() for q in QUIET):
        log.info("Telegram: %s", text)
        return True
    log.error("Ошибка в обработчике: %s", text, exc_info=exc)
    kind = f"{type(exc).__name__}:{text[:60]}"
    now = time.time()
    if now - _sent.get(kind, 0) < 600:
        return True
    _sent[kind] = now
    try:
        from bot import notify
        from bot.services import menu
        if menu.CURRENT_BOT is not None:
            where = ""
            upd = event.update
            msg = upd.message or (upd.callback_query.message if upd.callback_query else None)
            if msg is not None and msg.chat:
                where = f"\nЧат: {esc(msg.chat.title or str(msg.chat.id))}"
            await notify.owners(menu.CURRENT_BOT, f"⚠️ <b>Ошибка в боте</b>{where}\n<code>{esc(type(exc).__name__)}: "
                                                  f"{esc(text)[:400]}</code>\nБот работает дальше.")
    except Exception:
        pass
    return True
