"""👁 Зрение: Бакси понимает фото, мемы, скриншоты и текст на картинках и отвечает с учётом увиденного.

Как экономим:
  - смотрит всегда, если позвали подписью к фото, ответили ему реплаем с фото или позвали реплаем на фото;
  - сам влезает только в одиночные обычные фото, с шансом из настроек чата (1 из 3, 1 из 5, 1 из 10, выкл);
  - альбом и фото одного человека подряд за минуту это одна пачка: сам не комментирует, по просьбе берёт до 3 фото;
  - скриншоты (высокие узкие картинки) сам не трогает, только по просьбе;
  - фото уменьшается перед отправкой, лимит фото на чат в день и месячный потолок трат (openrouter.py).
Модель описывает картинку, а отвечает как обычно DeepSeek своим характером: описание идёт ему в задачу
и в память разговора вместо пометки [фото]."""

import asyncio
import base64
import logging
import random
import time
from io import BytesIO

from aiogram import Bot
from aiogram.types import Message, PhotoSize

from bot import db
from bot.services import openrouter as orr

log = logging.getLogger(__name__)

CHANCES = (3, 5, 10, 0)     # сам комментирует 1 из N одиночных фото; 0: только по просьбе
MAX_SIDE = 1024             # больше для понимания не нужно, дешевле
ALBUM_WAIT = 1.5            # сек: подождать, пока дойдут остальные фото альбома
BURST = 60                  # сек: фото одного человека подряд это пачка
MAX_PHOTOS = 3              # из пачки по просьбе смотрим не больше

_albums: dict[str, list[str]] = {}             # media_group_id → file_id фото
_album_seen: dict[str, float] = {}
_recent: dict[tuple[int, int], list[float]] = {}   # (чат, человек) → когда присылал фото


def best_size(sizes: list[PhotoSize]) -> PhotoSize:
    """Самый крупный размер не больше MAX_SIDE (Telegram сам хранит несколько размеров)."""
    fit = [s for s in sizes if max(s.width, s.height) <= MAX_SIDE]
    return fit[-1] if fit else sizes[0]


def is_screenshot(sizes: list[PhotoSize]) -> bool:
    """Скрин с телефона: высокий и узкий. Узнаём бесплатно, по пропорциям."""
    big = sizes[-1]
    return big.width > 0 and big.height / big.width >= 1.7


def track(message: Message) -> None:
    """Каждое фото в чате: запомнить для альбомов и пачек."""
    if not message.photo:
        return
    now = time.time()
    if message.media_group_id:
        _albums.setdefault(message.media_group_id, []).append(best_size(message.photo).file_id)
        _album_seen[message.media_group_id] = now
        for gid in [g for g, t in _album_seen.items() if now - t > 300]:
            _albums.pop(gid, None)
            _album_seen.pop(gid, None)
    if message.from_user:
        key = (message.chat.id, message.from_user.id)
        _recent[key] = [t for t in _recent.get(key, []) if now - t < BURST] + [now]


def in_batch(message: Message) -> bool:
    """Альбом или несколько фото подряд от одного человека."""
    if message.media_group_id:
        return True
    key = (message.chat.id, message.from_user.id if message.from_user else 0)
    return len(_recent.get(key, [])) > 1


async def photos_for(message: Message) -> list[str]:
    """file_id фото, на которые смотреть: из самого сообщения (с альбомом) или из сообщения, на которое ответили."""
    src = message if message.photo else message.reply_to_message
    if not src or not src.photo:
        return []
    if src.media_group_id and src is message:
        await asyncio.sleep(ALBUM_WAIT)
        return (_albums.get(src.media_group_id) or [best_size(src.photo).file_id])[:MAX_PHOTOS]
    return [best_size(src.photo).file_id]


async def enabled_for(chat) -> bool:
    """Зрение включено у владельца, есть ключ, чат с нейросетью (платный)."""
    from bot import ai
    cfg = await orr.settings()
    if not (orr.available() and cfg["vision_on"]):
        return False
    return ai.gate is None or ai.gate(chat)


async def auto_ok(chat, message: Message) -> bool:
    """Сам прокомментировать фото: одиночное, не скрин, не пачка, по шансу чата."""
    n = chat["vision_chance"] if "vision_chance" in chat.keys() else 5
    if not n or not message.photo or in_batch(message) or is_screenshot(message.photo):
        return False
    if random.random() >= 1 / n:
        return False
    return await enabled_for(chat) and await orr.left_today("vision", chat["chat_id"]) > 0 and await orr.under_cap()


SYSTEM = ("Ты глаза участника телеграм-чата. Опиши изображение для того, кто его не видит, коротко и по делу, "
          "по-русски, 2-5 предложений: что на нём, обстановка, люди (без угадывания, кто это, и без оценки "
          "внешности), весь текст на картинке дословно на языке оригинала. Если это мем, объясни, в чём шутка. "
          "Если скриншот переписки или документа, кто что пишет и о чём. Без вступлений вроде «на изображении».")


async def describe(bot: Bot, chat, file_ids: list[str], question: str = "") -> str | None:
    """Описание картинок или None (выключено, лимит, ошибка). Считает расход."""
    if not file_ids or not await enabled_for(chat):
        return None
    if await orr.left_today("vision", chat["chat_id"]) <= 0 or not await orr.under_cap():
        return None
    return await look(bot, file_ids, question, chat["chat_id"])


async def look(bot: Bot, file_ids: list[str], question: str = "", count_for: int = 0) -> str | None:
    """Сам запрос к модели, без проверок (для проверки в админке тоже). Считает расход на count_for."""
    content: list[dict] = [{"type": "text", "text": ("Вопрос к картинке: " + question[:300]) if question
                            else "Опиши."}]
    for fid in file_ids[:MAX_PHOTOS]:
        buf = BytesIO()
        try:
            await bot.download(fid, destination=buf)
        except Exception as exc:
            log.info("Зрение: фото не скачалось: %s", exc)
            continue
        content.append({"type": "image_url", "image_url": {
            "url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}})
    if len(content) < 2:
        return None
    cfg = await orr.settings()
    data, cost = await orr.ask({"model": cfg["vision_model"], "max_tokens": 350, "temperature": 0.2,
                                "messages": [{"role": "system", "content": SYSTEM},
                                             {"role": "user", "content": content}]})
    if not data:
        return None
    await orr.count("vision", count_for, cost)
    try:
        text = (data["choices"][0]["message"]["content"] or "").strip()
    except (KeyError, IndexError, TypeError):
        return None
    return text[:1200] or None


async def remember(chat_id: int, message: Message, desc: str) -> None:
    """В памяти разговора вместо [фото]: что на фото. Тогда через пару сообщений бот помнит, о чём речь."""
    src = message if message.photo else message.reply_to_message
    if src is None:
        return
    caption = src.caption or ""
    await db.update_history_text(chat_id, src.message_id, f"[фото: {desc[:500]}] {caption}".strip())


def block(desc: str, count: int = 1) -> str:
    what = "фото" if count == 1 else f"{count} фото"
    return (f"\nЧто на {what} (ты это видишь): {desc}\n"
            "Отвечай, глядя на это: по делу и своим характером, как будто сам посмотрел. Не пересказывай "
            "описание целиком и не говори, что тебе его прислали.")
