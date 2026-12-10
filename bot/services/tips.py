"""Подсказки Бакси: пару раз в день в живых чатах Бакси сам рассказывает о фишках в своём стиле
(«а ты знал, что…»), иногда с кнопкой в личку. Подсказки и частоту владелец меняет: /admin → Реклама → 💡 Подсказки.

Хранятся в kv «tips» списком {"html", "buttons"}: кнопки в формате рекламы, в ссылке можно писать {bot},
бот подставит свой юзернейм (https://t.me/{bot}?start=look откроет оформление профиля).
Когда: раз в N часов (по умолчанию 2, меняется в админке) с 12 до 22, только если в чате писали последние полчаса,
не в тихие часы и не во время «помолчи», только где включены деньги и Жизнь. По кругу, без повторов подряд."""

import json
import logging
import time
from datetime import datetime

from aiogram import Bot

from bot import config, db, presets

log = logging.getLogger(__name__)

DEFAULT = [
    {"html": "🤔 А ты знал, что в профиль можно поставить свой стикер? Его увидят все, когда напишешь /me",
     "buttons": [[["🖼 Поставить стикер", "https://t.me/{bot}?start=look", "success"]]]},
    {"html": "😎 Хочешь ник с премиум-эмодзи, как у королей чата? Делается за минуту",
     "buttons": [[["✨ Свой ник", "https://t.me/{bot}?start=look"]]]},
    {"html": "💍 Скучно одному? Ответь на сообщение командой /marry, и устроим свадьбу на весь чат", "buttons": []},
    {"html": "🏠 Без дома ни детей, ни кота. Дома и животные в магазине",
     "buttons": [[["🛒 Магазин", "https://t.me/{bot}?start=shop"]]]},
    {"html": "🎁 Бонус дня сам себя не заберёт. Пиши /bonus, каждый день подряд он больше", "buttons": []},
    {"html": "🎙 Лень печатать? Кидай голосовое, я пойму. А ответишь на голосовое словом текст, расшифрую",
     "buttons": [], "voice": True},
] + [dict(t) for t in []]
# новые фишки: добавляются и тем, кто уже менял подсказки в админке (один раз, см. load)
NEW_V2 = [
    {"html": "📰 Что в мире творится? Напиши новости, расскажу 5 главных: Казахстан, политика, мир, спорт и ещё "
             "кое-что. Утром и вечером свежие", "buttons": [], "news": True},
    {"html": "🌐 Я в курсе, что происходит. Спроси меня: Бакси, кто выиграет ЛЧ? или Бакси, что там с курсом тенге?",
     "buttons": [], "search": True},
    {"html": "🔎 Нужно что-то найти? Пиши: Бакси, загугли рецепт плова. Или /search и вопрос", "buttons": [],
     "search": True},
    {"html": "💱 Курс тенге, доллара, рубля и крипты: просто напиши курс", "buttons": []},
    {"html": "👑 Кто сегодня красавчик чата? Пиши /who красавчик, а /couple покажет пару дня", "buttons": []},
]
NEW_V3 = [
    {"html": "🎨 Хочешь картинку? Напиши: Бакси, нарисуй кота в костюме на яхте. Нарисую что угодно, кроме 18+",
     "buttons": [], "draw": True},
    {"html": "👁 Я вижу фото и мемы. Кинь картинку или скрин и спроси: Бакси, что тут?", "buttons": [],
     "vision": True},
]
DEFAULT += NEW_V2 + NEW_V3
FROM_HOUR, TO_HOUR = 12, 22
ACTIVE = 30 * 60         # «живой» чат: писали за последние полчаса


async def load() -> list[dict]:
    raw = await db.kv_get("tips")
    if not raw:
        return [dict(t) for t in DEFAULT]
    try:
        items = json.loads(raw)
    except ValueError:
        return [dict(t) for t in DEFAULT]
    for flag, new in (("tips_v2_added", NEW_V2), ("tips_v3_added", NEW_V3)):
        if not await db.kv_get(flag):   # подсказки уже меняли: новые фишки дописываем в конец один раз
            have = {t.get("html") for t in items}
            items += [dict(t) for t in new if t["html"] not in have]
            await save(items)
            await db.kv_set(flag, "1")
    return items


async def save(items: list[dict]) -> None:
    await db.kv_set("tips", json.dumps(items, ensure_ascii=False))


async def chosen_chats() -> set[int]:
    """Чаты, куда слать подсказки. Пусто: во все живые чаты."""
    raw = await db.kv_get("tips_chats")
    try:
        return {int(x) for x in json.loads(raw)} if raw else set()
    except ValueError:
        return set()


async def every_hours() -> int:
    """Раз в сколько часов подсказка в одном чате, 0: выключены."""
    return int(await db.kv_get("tips_every_h", "2") or 2)


def _with_bot(buttons: list, username: str) -> list:
    return [[[b[0], b[1].replace("{bot}", username), *b[2:]] for b in row] for row in buttons or []]


async def send(bot: Bot, chat, tip: dict) -> None:
    """Подсказка в чат: текст (обычные эмодзи из пака станут премиум), картинка, видео или гифка, кнопки."""
    from bot.services import ads, emoji
    from bot.services.out import say
    me = await bot.me()
    markup = ads.markup(_with_bot(tip.get("buttons") or [], me.username or ""))
    kind, file_id = tip.get("media_kind", ""), tip.get("file_id", "")
    if not kind:
        await say(bot, chat["chat_id"], tip["html"], markup=markup)
        return
    caption = emoji.decorate(tip["html"])[:1024] or None
    send_media = {"photo": bot.send_photo, "video": bot.send_video, "gif": bot.send_animation}[kind]
    await send_media(chat["chat_id"], file_id, caption=caption, parse_mode="HTML", reply_markup=markup)


async def tick(bot: Bot) -> None:
    """Раз в N часов (по умолчанию 2) в каждом живом чате следующая подсказка по кругу."""
    hours = await every_hours()
    if hours <= 0:
        return
    now = time.time()
    hour = datetime.now(config.TZ).hour
    if not FROM_HOUR <= hour < TO_HOUR:
        return
    from bot.services import talk, voice, websearch
    items = await load()
    search_on = bool((await websearch.settings())["on"])
    from bot import ai
    from bot.services import openrouter as orr
    ocfg = await orr.settings()
    draw_on, vision_on = orr.available() and ocfg["draw_on"], orr.available() and ocfg["vision_on"]
    if not items:
        return
    only = await chosen_chats()
    for chat in await db.list_chats():
        if not chat["approved"] or not chat["shop"] or (only and chat["chat_id"] not in only):
            continue
        if now - talk.LAST_HUMAN.get(chat["chat_id"], 0) > ACTIVE:
            continue
        if presets.in_quiet(hour, chat["quiet_from"], chat["quiet_to"]) or chat["quiet_until"] > now:
            continue
        key = f"tips_last_{chat['chat_id']}"
        if now - float(await db.kv_get(key, "0") or 0) < hours * 3600:
            continue
        pool = [t for t in items if (not t.get("voice") or voice.enabled(chat))
                and (not t.get("news") or chat["news"]) and (not t.get("search") or search_on)
                and (not (t.get("draw") or t.get("vision")) or ai.gate is None or ai.gate(chat))
                and (not t.get("draw") or (draw_on and chat["draw"])) and (not t.get("vision") or vision_on)]
        if not pool:
            continue
        idx = int(await db.kv_get(f"tips_idx_{chat['chat_id']}", "0") or 0)
        await db.kv_set(key, str(now))
        await db.kv_set(f"tips_idx_{chat['chat_id']}", str(idx + 1))
        try:
            await send(bot, chat, pool[idx % len(pool)])
        except Exception as exc:
            log.info("Подсказка в %s не ушла: %s", chat["chat_id"], exc)
