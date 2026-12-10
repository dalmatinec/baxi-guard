"""🎨 Рисование: «Бакси, нарисуй кота в костюме на яхте» или /draw кот в костюме на яхте.

Как работает: DeepSeek переводит просьбу на английский и расписывает сцену (так модель рисует точнее) и
заодно отсекает недопустимое (18+, кровь, реальные известные люди). Потом OpenRouter рисует (модель в админке),
бот присылает картинку реплаем. Пока рисует, на просьбе реакция ✍.
Только в платных чатах, где в фишках включено «Рисование». Лимит картинок на чат в день и месячный потолок
трат вместе со зрением (openrouter.py)."""

import base64
import logging
import re

from aiogram import Bot
from aiogram.types import BufferedInputFile, Message, ReactionTypeEmoji

from bot.services import openrouter as orr

log = logging.getLogger(__name__)

_RE = re.compile(r"^\s*(?:/draw(?:@\w+)?|нарисуй(?:\s+мне)?|изобрази|сгенерируй\s+(?:картинку|фото|изображение)|"
                 r"сделай\s+картинку|нарисуешь)\s*[,:]?\s+(?P<what>.{2,400})$", re.I | re.S)


def request(text: str, addressed: bool) -> str | None:
    """Что нарисовать или None. Без обращения к боту только командой /draw."""
    t = (text or "").strip()
    m = _RE.match(t)
    if not m:
        return None
    if not addressed and not t.lower().startswith("/draw"):
        return None
    return m.group("what").strip(" ?!.")


async def globally_on() -> bool:
    """Владелец включил рисование и есть ключ. Иначе «нарисуй» это обычная просьба к нейросети."""
    return orr.available() and bool((await orr.settings())["draw_on"])


async def enabled_for(chat) -> bool:
    from bot import ai
    cfg = await orr.settings()
    if not (orr.available() and cfg["draw_on"]) or ("draw" in chat.keys() and not chat["draw"]):
        return False
    return ai.gate is None or ai.gate(chat)


async def make_prompt(what: str) -> tuple[str | None, str]:
    """(английский промпт, причина отказа). Промпт None: рисовать нельзя или нейросеть не ответила."""
    from bot import ai
    system = ("Ты помогаешь боту рисовать картинки по просьбам в чате. Переведи просьбу на английский и распиши "
              "сцену для модели рисования: предмет, действие, обстановка, стиль, свет, 1-3 предложения. Если в "
              "просьбе указан стиль (мультяшный, аниме, рисунок, пиксель-арт), сохрани его. Иначе по умолчанию "
              "реалистично: как качественное фото или кадр из фильма, живой свет и детали, без мультяшности. Нельзя рисовать: эротику и обнажёнку, детей в любом сомнительном контексте, кровь и "
              "жестокость, реальных известных людей и политиков, символику ненависти. Понимай просьбу буквально и "
              "старайся нарисовать: кот в сапогах это просто кот в сапогах, принцесса это принцесса, дракон это "
              "дракон, рисуй такое как обычную сцену своими словами, без имён и отсылок к фильмам и мультфильмам. "
              "Отказывай, только если просят конкретного известного персонажа по его собственному имени, которого "
              "иначе как копией не нарисовать (Шрек, Пикачу, Микки Маус, Губка Боб, Человек-паук), или логотип "
              "бренда. В сомнении рисуй. Текст, который просят написать на картинке, оставь как есть в кавычках. "
              "Ответ строго JSON: "
              '{"ok": true, "prompt": "..."} или {"ok": false, "reason": "коротко по-русски, почему нельзя"}')
    data = await ai.chat_json_as("draw", [{"role": "system", "content": system},
                                          {"role": "user", "content": what[:400]}], max_tokens=250, temperature=0.4)
    if not data:
        return None, ""
    if not data.get("ok"):
        return None, str(data.get("reason") or "такое рисовать не буду")[:150]
    return (str(data.get("prompt") or "").strip()[:1200] or None), ""


def _image_from(data: dict) -> bytes | None:
    """Картинка из ответа OpenRouter: message.images[0].image_url.url в виде data:image/...;base64,..."""
    try:
        msg = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        return None
    for img in msg.get("images") or []:
        url = (img.get("image_url") or {}).get("url", "") if isinstance(img, dict) else ""
        if url.startswith("data:") and "," in url:
            try:
                return base64.b64decode(url.split(",", 1)[1])
            except ValueError:
                continue
    return None


def moderated() -> bool:
    """Модель рисования отказалась по своей модерации."""
    return "moderat" in orr.LAST_ERROR.lower() or "content policy" in orr.LAST_ERROR.lower()


MODERATED = "🎨 Такое модель рисовать отказалась, попробуй описать по-другому"
RULES = "Не рисую: 18+, кровь, реальных известных людей, персонажей по имени и логотипы"


async def render(prompt: str) -> tuple[bytes | None, float | None]:
    cfg = await orr.settings()
    payload = {"model": cfg["draw_model"], "modalities": ["image"],
               "messages": [{"role": "user", "content": prompt}]}
    data, cost = await orr.ask(payload)
    if data is None and "modalities" in orr.LAST_ERROR:
        payload["modalities"] = ["image", "text"]   # модели, что отвечают и текстом, и картинкой
        data, cost = await orr.ask(payload)
    return (_image_from(data) if data else None), cost


async def handle(bot: Bot, chat, message: Message, what: str) -> None:
    from bot.services.out import say
    from bot.textutil import esc
    chat_id = chat["chat_id"]
    if not await enabled_for(chat):
        why = ("🎨 Рисование в этом чате выключено, админы включают его в /settings → Фишки" if not chat["draw"]
               else "🎨 Рисую только в чатах с подпиской")
        return await say(bot, chat_id, why, reply_to=message)
    if await orr.left_today("draw", chat_id) <= 0:
        return await say(bot, chat_id, "🎨 На сегодня картинки в этом чате закончились, приходи завтра",
                         reply_to=message)
    if not await orr.under_cap():
        return await say(bot, chat_id, "🎨 Рисование на этот месяц закончилось", reply_to=message)
    try:
        await bot.set_message_reaction(chat_id, message.message_id, [ReactionTypeEmoji(emoji="✍")])
    except Exception:
        pass
    prompt, reason = await make_prompt(what)
    if not prompt:
        return await say(bot, chat_id, f"🎨 {reason}\n{RULES}" if reason
                         else "🎨 Не вышло придумать картинку, попробуй ещё раз", reply_to=message)
    try:
        await bot.send_chat_action(chat_id, "upload_photo")
    except Exception:
        pass
    img, cost = await render(prompt)
    if not img:
        return await say(bot, chat_id, f"{MODERATED}\n{RULES}" if moderated()
                         else "🎨 Не вышло нарисовать, попробуй чуть позже", reply_to=message)
    await orr.count("draw", chat_id, cost)
    from bot.services.out import reply_params
    await bot.send_photo(chat_id, BufferedInputFile(img, "baksi.png"), caption=f"🎨 {esc(what[:200])}",
                         parse_mode="HTML", reply_parameters=reply_params(message))
