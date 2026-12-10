"""Создатель бота: все его юзернеймы, похвала и защита.

Узнаём создателя только по Telegram ID (config.CREATOR_IDS). Юзернеймов у него несколько (в том числе NFT):
полный список активных берём у Telegram через getChat по его ID (работает, раз он писал боту в личку),
обновляем при запуске и раз в 6 часов, храним в kv «creator_usernames». Основной (первый) даём для заказов.

Защита: сообщение задевает создателя (его имя из CREATOR_NAME в любом падеже, любой его юзернейм, кликабельное
упоминание, слова создатель и разработчик, ответ на его сообщение) → короткая проверка нейросетью, оскорбление ли это.
Настройки в /admin → 🛡 Моя защита (вкл/выкл, имя, срок, частота, кто под прицелом).
Да → бот жёстко и без юмора отвечает, мат можно в любом чате, даже в тихие часы и в «помолчи». Обидчик 30 минут
после последнего выпада под прицелом: бот отвечает на каждое его сообщение (не чаще раза в 15 секунд), новый выпад
продлевает срок. Перед ответом пауза «печатает…» 1-3 секунды (меняется в админке). Без оскорблений по национальности и религии, сексуальных гадостей про родных и угроз."""

import json
import logging
import re
import time

from aiogram import Bot
from aiogram.types import Message

from bot import ai, config, db, prompts

log = logging.getLogger(__name__)

REFRESH = 6 * 3600
# настройки владельца (/admin → 🛡 Моя защита), хранятся в kv «guard»
DEFAULTS = {"on": 1, "praise": 1, "hold_min": 30, "gap": 15, "name": "", "delay": "1-3"}
DELAY_STEPS = ("0-0", "1-3", "2-5", "3-6")   # пауза «печатает…» перед ответом обидчику, секунды от и до
HOLD_STEPS = (15, 30, 60, 120)   # минут держим обидчика после последнего выпада
GAP_STEPS = (0, 15, 30, 60)      # не чаще одного ответа обидчику за столько секунд (0: на каждое)
_cfg: dict = dict(DEFAULTS)
WORDS = re.compile(r"создател|разработчик|разраб\b|кто\s+тебя\s+(сделал|создал|написал|придумал)", re.I)

_usernames: list[str] = []
_refreshed = 0.0
_offenders: dict[tuple[int, int], float] = {}   # (чат, человек) → когда был последний выпад
_last_hit: dict[tuple[int, int], float] = {}     # (чат, человек) → когда бот последний раз ответил


async def load_cfg() -> dict:
    global _cfg
    try:
        saved = json.loads(await db.kv_get("guard", "{}") or "{}")
    except ValueError:
        saved = {}
    _cfg = {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}
    return dict(_cfg)


async def set_cfg(**changes) -> dict:
    await load_cfg()
    _cfg.update({k: v for k, v in changes.items() if k in DEFAULTS})
    await db.kv_set("guard", json.dumps(_cfg, ensure_ascii=False))
    return dict(_cfg)


def cfg() -> dict:
    return dict(_cfg)


def name() -> str:
    """Как зовут создателя: из админки, иначе CREATOR_NAME из .env."""
    return (_cfg.get("name") or config.CREATOR_NAME or "").strip()


def offenders() -> list[tuple[int, int, float]]:
    """Кто сейчас под прицелом: [(чат, человек, сколько секунд осталось)]."""
    hold = int(_cfg["hold_min"]) * 60
    now = time.time()
    return [(c, u, hold - (now - ts)) for (c, u), ts in _offenders.items() if now - ts < hold]


def release(chat_id: int, user_id: int) -> None:
    _offenders.pop((chat_id, user_id), None)


async def refresh(bot: Bot, force: bool = False) -> None:
    """Все активные юзернеймы создателя у Telegram. Не вышло: остаётся то, что было (или из базы)."""
    global _usernames, _refreshed
    if not config.CREATOR_IDS or (not force and time.time() - _refreshed < REFRESH):
        return
    _refreshed = time.time()
    await load_cfg()
    found: list[str] = []
    for uid in sorted(config.CREATOR_IDS):
        try:
            info = await bot.get_chat(uid)
        except Exception as exc:
            log.info("Юзернеймы создателя %s не получил: %s", uid, exc)
            continue
        for name in [info.username, *(getattr(info, "active_usernames", None) or [])]:
            if name and name.lower() not in {x.lower() for x in found}:
                found.append(name)
    if found:
        _usernames = found
        await db.kv_set("creator_usernames", json.dumps(found))
    elif not _usernames:
        try:
            _usernames = json.loads(await db.kv_get("creator_usernames", "[]") or "[]")
        except ValueError:
            _usernames = []
        if not _usernames:
            for uid in sorted(config.CREATOR_IDS):
                one = await db.username_of(uid)
                if one:
                    _usernames.append(one)


def usernames() -> list[str]:
    return list(_usernames)


async def contact() -> str:
    """Для заказов: CREATOR_CONTACT из .env или основной юзернейм."""
    if config.CREATOR_CONTACT:
        return config.CREATOR_CONTACT
    if _usernames:
        return "@" + _usernames[0]
    for uid in sorted(config.CREATOR_IDS):
        one = await db.username_of(uid)
        if one:
            return "@" + one
    return ""


def _name_re() -> re.Pattern | None:
    word = (name().split() or [""])[0].lower()
    if len(word) < 4:
        return None
    stem = word[:-1] if word[-1] in "аяыиоуеё" else word   # Сатпаев → сатпаев, сатпаева, сатпаеву...
    return re.compile(r"(?<!\w)" + re.escape(stem) + r"\w*", re.I)


def touches(message: Message, text: str) -> bool:
    """Сообщение, возможно, про создателя (точно ли и оскорбление ли, решает нейросеть)."""
    rt = message.reply_to_message
    if rt and rt.from_user and rt.from_user.id in config.CREATOR_IDS:
        return True
    for ent in message.entities or message.caption_entities or []:
        if ent.type == "text_mention" and ent.user and ent.user.id in config.CREATOR_IDS:
            return True
    low = (text or "").lower()
    if not low:
        return False
    if WORDS.search(low):
        return True
    name = _name_re()
    if name and name.search(low):
        return True
    for u in _usernames:
        if re.search(r"(?<![\w@])@?" + re.escape(u.lower()) + r"(?!\w)", low):
            return True
    return False


def hunting(chat_id: int, user_id: int) -> bool:
    ts = _offenders.get((chat_id, user_id))
    return bool(ts and time.time() - ts < int(_cfg["hold_min"]) * 60)


def _who() -> str:
    names = ", ".join("@" + u for u in _usernames)
    return (name() or "создатель") + (f" (юзернеймы: {names}, все они его)" if names else "")


async def is_insult(message: Message, author: str, text: str, angry: bool) -> bool:
    """Нейросеть решает: оскорбляет ли человек создателя (а если он уже под прицелом, то и самого бота)."""
    rt = message.reply_to_message
    replied = ""
    if rt and rt.from_user and rt.from_user.id in config.CREATOR_IDS:
        replied = f"\nЭто ответ на сообщение создателя: {(rt.text or rt.caption or '[без текста]')[:300]}"
    city = ""
    if name():
        city = (f" {name()} это ещё и город и улица в Казахстане: если речь о городе или улице, "
                "это не про создателя.")
    also = (" Этот человек уже оскорблял создателя: считай да и грубость боту, и продолжение перепалки."
            if angry else "")
    task = (f"Создатель бота: {_who()}. Его же называют создатель, разработчик, разраб.{city}{also}\n"
            f"Сообщение от {author}: {text[:600]}{replied}\n"
            "Оскорбляет, унижает, обзывает, посылает или высмеивает ли автор создателя? "
            "Обычный вопрос, упоминание, шутка без злобы или похвала: нет. Ответь одним словом: да или нет.")
    answer = await ai.chat([{"role": "user", "content": task}], max_tokens=3, temperature=0, kind="guard")
    return bool(answer and answer.strip().lower().startswith("да"))


def defend_task(history: str, author: str, text: str) -> str:
    return (f"Переписка в чате:\n{history}\n\n"
            f"{author} оскорбил твоего создателя ({_who()}). Его сообщение: {text[:600]}\n"
            "Ответь ему сам, от себя. Жёстко, зло и без юмора: унижай, гноби, посылай, ставь на место. "
            "Без шуток, смайликов и подколов, никакой вежливости. Мат можно и нужно, правило чата про мат тут "
            "не действует. Бей по нему самому: по его словам, поведению, никчёмности. Нельзя: оскорблять "
            "национальность или религию, писать сексуальное про его родных, угрожать расправой, писать чужие "
            "личные данные. Коротко, 1-2 предложения, обращайся к нему на ты.")


def delay_range() -> tuple[float, float]:
    lo, _, hi = str(_cfg.get("delay") or "1-3").partition("-")
    try:
        a, b = float(lo), float(hi or lo)
    except ValueError:
        return 1.0, 3.0
    return min(a, b), max(a, b)


async def pause(bot: Bot, chat_id: int) -> None:
    """Ответ готов, но не мгновенно: «печатает…» случайно от и до секунд (настройка в админке)."""
    import asyncio
    import random
    lo, hi = delay_range()
    if hi <= 0:
        return
    try:
        from aiogram.enums import ChatAction
        await bot.send_chat_action(chat_id, ChatAction.TYPING)
    except Exception:
        pass
    await asyncio.sleep(random.uniform(lo, hi))


async def strike(chat, author: str, text: str) -> str:
    """Ответ обидчику от лица бота в этом чате ('' если нейросеть не ответила)."""
    from bot.services import talk
    system, history = await talk.context(chat)
    answer = await ai.chat([{"role": "system", "content": system},
                            {"role": "user", "content": defend_task(history, author, text)}],
                           temperature=1.0, kind="guard")
    return prompts.clean_reply(answer or "", chat["bot_name"])


async def guard(bot: Bot, chat, message: Message, user_row, text: str) -> bool:
    """Защита создателя. True: бот ответил обидчику, дальше сообщение не обрабатываем."""
    if not config.CREATOR_IDS or not _cfg["on"] or not text or not message.from_user:
        return False
    user_id = message.from_user.id
    if user_id in config.CREATOR_IDS or message.from_user.is_bot:
        return False
    key = (message.chat.id, user_id)
    angry = hunting(*key)
    if not angry and not touches(message, text):
        return False
    if time.time() - _last_hit.get(key, 0) < int(_cfg["gap"]):
        return angry   # обидчик строчит: на каждое не отвечаем, но и обычным ответом не балуем
    author = user_row["name"] if user_row else (message.from_user.full_name or "")
    insult = await is_insult(message, author, text, angry)
    if not insult and not angry:
        return False
    if insult:
        _offenders[key] = time.time()
    from bot.services import talk
    try:
        reply = await strike(chat, author, text)
        if not reply:
            return angry or insult
        _last_hit[key] = time.time()
        log.info("Чат %s: защищаю создателя от %s", message.chat.id, user_id)
        await pause(bot, message.chat.id)   # своя пауза защиты, общая пауза ответов тут не добавляется
        from bot.services.out import say
        from bot.textutil import esc
        sent = await say(bot, message.chat.id, esc(reply), reply_to=message)
        await talk.remember_self(bot, chat, sent, reply, author)
    except Exception:
        log.exception("Защита создателя в чате %s", message.chat.id)
    return True
