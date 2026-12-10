"""Триггеры: слово в чате → готовый ответ (текст, фото, видео, гифка, стикер), который задал админ чата."""

import re

from aiogram import Bot
from aiogram.types import Message

from bot import db
from bot.services.out import reply_params, say

_cache: dict[int, dict[str, object]] = {}
_CLEAN = re.compile(r"[^\wё\s]", re.I)


def norm(text: str) -> str:
    """«Правила!», «/правила», «правила?» → «правила»."""
    return " ".join(_CLEAN.sub(" ", (text or "").lower().replace("ё", "е")).split())


def forget(chat_id: int) -> None:
    _cache.pop(chat_id, None)


async def find(chat_id: int, text: str):
    if chat_id not in _cache:
        _cache[chat_id] = {norm(t["word"]): t for t in await db.list_triggers(chat_id)}
    words = _cache[chat_id]
    if not words or not text or len(text) > 60:
        return None
    return words.get(norm(text))


async def send(bot: Bot, chat_id: int, trig, reply_to: Message | None = None) -> None:
    """forward: пересылка с плашкой «Переслано из» (медиа и кнопки канала сохраняются), всегда отдельным
    сообщением, Telegram не даёт переслать ответом. Остальное копией: ответом, если так включено в чате."""
    kind, file_id, html = trig["media_kind"], trig["file_id"], trig["text_html"]
    if kind in ("forward", "copy"):
        src_chat, src_msg = (int(x) for x in file_id.split(":"))
        if kind == "forward":
            await bot.forward_message(chat_id, src_chat, src_msg)
            return
    from bot.moderation import store
    if reply_to is not None and not (await store.settings(chat_id))["trig_reply"]:
        reply_to = None
    rp = reply_params(reply_to)
    if kind == "copy":
        await bot.copy_message(chat_id, src_chat, src_msg, reply_parameters=rp)
    elif kind == "photo":
        await bot.send_photo(chat_id, file_id, caption=html or None, parse_mode="HTML", reply_parameters=rp)
    elif kind == "video":
        await bot.send_video(chat_id, file_id, caption=html or None, parse_mode="HTML", reply_parameters=rp)
    elif kind == "gif":
        await bot.send_animation(chat_id, file_id, caption=html or None, parse_mode="HTML", reply_parameters=rp)
    elif kind == "sticker":
        await bot.send_sticker(chat_id, file_id, reply_parameters=rp)
    elif html:
        await say(bot, chat_id, html, reply_to=reply_to)


async def drop_source(bot: Bot, trig) -> None:
    """Триггер удалили или заменили: его копию в служебном канале тоже удаляем, чтобы старые посты не копились
    и потом не всплыли. Если на ту же копию ссылается триггер другого чата (после переноса), не трогаем."""
    from bot import config
    if trig is None or trig["media_kind"] != "forward" or not config.STORAGE_CHAT_ID:
        return
    src_chat, src_msg = (int(x) for x in trig["file_id"].split(":"))
    if src_chat != config.STORAGE_CHAT_ID:
        return
    async with db.conn().execute("SELECT COUNT(*) FROM triggers WHERE file_id = ? AND id != ?",
                                 (trig["file_id"], trig["id"])) as cur:
        if (await cur.fetchone())[0]:
            return
    try:
        await bot.delete_message(src_chat, src_msg)
    except Exception:
        pass


def extract(message: Message) -> tuple[str, str, str]:
    """(вид, file_id, текст HTML) из сообщения админа. Голосовые, файлы и прочее: вид copy (копия сообщения)."""
    html = message.html_text if (message.text or message.caption) else ""
    if message.photo:
        return "photo", message.photo[-1].file_id, html
    if message.video:
        return "video", message.video.file_id, html
    if message.animation:
        return "gif", message.animation.file_id, html
    if message.sticker:
        return "sticker", message.sticker.file_id, ""
    if not html:
        return "copy", f"{message.chat.id}:{message.message_id}", ""
    return "", "", html
