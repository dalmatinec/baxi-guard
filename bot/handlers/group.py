"""Обычные сообщения в группе: решаем, отвечать или нет, и чем."""

import logging
import random
import time
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.types import Message

from bot import brain, config, db, presets
from bot.middlewares import GROUPS, TRACKED, describe
from bot.services import fun, maint, memory, perms, quiz, reactions, talk, triggers
from bot.services.out import say

log = logging.getLogger(__name__)
router = Router(name="group")
spam_guard = brain.RateLimit(limit=5, window=60)

QUIET_REPLIES = ["ладно, на час притихну 🤐 позовёте по имени, отвечу",
                 "понял, час почти молчу. но если позовёте, я тут 👀",
                 "окей, сбавляю обороты на часик 😶"]
TALK_REPLIES = ["о, наконец-то, я соскучился 😎", "всё, я снова с вами, держитесь", "ну всё, понеслась 🔥"]


@router.message(F.chat.type.in_(GROUPS), F.content_type.in_(TRACKED))
async def on_message(message: Message, bot: Bot, chat_row=None, user_row=None, friend_bot=None) -> None:
    if chat_row is None or (user_row is None and not friend_bot):
        return  # другой бот, канал или аноним-админ: молчим
    chat_id = message.chat.id
    if friend_bot:   # бот-друг (Бакси, Карамелька): свои правила, чтобы не болтать бесконечно
        if maint.is_on() or chat_row["quiet_until"] > time.time():
            return
        me = await bot.me()
        rt = message.reply_to_message
        aliases = brain.parse_aliases(chat_row["bot_name"], chat_row["aliases"])
        addressed = brain.is_addressed(message.text or message.caption or "", me.username or "", aliases,
                                       bool(rt and rt.from_user and rt.from_user.id == me.id))
        from bot.services import b2b
        try:
            await b2b.handle(bot, chat_row, message, friend_bot, addressed)
        except Exception:
            log.exception("Бот-друг: не ответил в чате %s", chat_id)
        return
    memory.maybe_update(chat_id, user_row)

    if (message.text or "").lstrip().startswith("/") and \
            not (message.text or "").lstrip().lower().startswith(("/draw", "/search")):
        return   # команда, которую никто из наших разделов не взял (чужому боту или неизвестная): не болтаем на неё
    trig = await triggers.find(chat_id, message.text or "")
    if trig:
        try:
            await triggers.send(bot, chat_id, trig, reply_to=message)
        except Exception:
            log.exception("Триггер %s в чате %s не отправился", trig["word"], chat_id)
        return

    me = await bot.me()
    from bot.services import vision
    vision.track(message)   # альбомы и пачки фото: чтобы сам не комментировал каждое
    text = message.text or message.caption or ""
    if message.voice:
        from bot.services import voice
        text = voice.heard(chat_id, message.message_id)   # голосовое уже распознано (если в чате включён 🎙)
    rt = message.reply_to_message
    reply_to_bot = bool(rt and rt.from_user and rt.from_user.id == me.id)
    aliases = brain.parse_aliases(chat_row["bot_name"], chat_row["aliases"])
    addressed = brain.is_addressed(text, me.username or "", aliases, reply_to_bot)

    # защита создателя: оскорбили его, бот отвечает жёстко всегда, даже в тихие часы и в «помолчи»
    if config.CREATOR_IDS and not maint.is_on():
        from bot.services import creator
        if await creator.guard(bot, chat_row, message, user_row, text):
            return

    # «спасибо», «ахах» или закрытие темы («ок», «согласен», «ты права») боту: как человек, реакция вместо текста.
    # Реакции в чате выключены: просто молчим, разговор на этом закончен
    bare = brain.strip_aliases(text, aliases) if addressed and not reply_to_bot else text
    if (reply_to_bot or addressed) and not maint.is_on():
        emoji = reactions.closer(bare)
        if emoji or (reply_to_bot and reactions.short_thanks_or_laugh(text)):
            await reactions.react(bot, chat_row, message, emoji)   # лимит выбран: просто молчим
            return

    # 🎨 «Бакси, нарисуй ...» или /draw ...
    if not maint.is_on():
        from bot.services import draw
        what = draw.request(bare if addressed and not reply_to_bot else text, addressed)
        if what and await draw.globally_on():
            try:
                await draw.handle(bot, chat_row, message, what)
            except Exception:
                log.exception("Рисование в чате %s", chat_id)
            return

    # 🔎 «Бакси, загугли ...» или /search ...: поиск на любой запрос, карточкой
    if not maint.is_on():
        from bot.services import websearch
        query = websearch.command(bare if addressed and not reply_to_bot else text, addressed)
        if query and (await websearch.settings())["on"]:
            try:
                await bot.send_chat_action(chat_id, "typing")
                await say(bot, chat_id, await websearch.card(bot, chat_row, message, query), reply_to=message)
            except Exception:
                log.exception("Загугли в чате %s", chat_id)
            return

    now = time.time()
    if not addressed:
        hour = datetime.now(config.TZ).hour
        if presets.in_quiet(hour, chat_row["quiet_from"], chat_row["quiet_to"]):
            return  # тихие часы: сам не влезает, но на обращения отвечает
    from bot.services import plans
    chance, ai_share = plans.effective(chat_row)   # потолки владельца: админ чата выше не поставит
    from bot.services import b2b
    if await b2b.has_friends() and await b2b.present(bot, chat_id):
        chance /= 2   # в чате ещё и бот-друг: каждый встревает вдвое реже, вместе как один бот
    if not addressed and chat_row["quiet_until"] > now:
        await reactions.maybe(bot, chat_row, message)   # «помолчи»: сам не пишет совсем, только иногда реакция,
        return                                          # на обращения по имени отвечает как обычно
    creator_hit = False
    if not addressed and config.CREATOR_IDS:
        if user_row["user_id"] in config.CREATOR_IDS:
            chance, creator_hit = max(chance, 0.12), True
        elif await _mentions_creator(message):
            chance, creator_hit = max(chance, 0.3), True
    act = brain.decide(addressed, now, chat_row["last_jump"], chat_row["cooldown"], chance, ai_share)
    if act is brain.Act.PHRASE and (creator_hit or user_row["user_id"] in config.CREATOR_IDS):
        act = brain.Act.AI_JUMP  # про создателя говорит сам, а не фразой из базы
    # 👁 фото: при включённом зрении сам смотрит только одиночные обычные фото по шансу чата, вслепую не отвечает
    see = bool(message.photo) or bool(addressed and rt and rt.photo)
    vision_on = see and await vision.enabled_for(chat_row)
    if vision_on and message.photo and not addressed:
        act = brain.Act.AI_JUMP if await vision.auto_ok(chat_row, message) else brain.Act.NONE
    if act is brain.Act.NONE:
        await reactions.maybe(bot, chat_row, message)   # иногда просто реакция, без ответа
        return
    if maint.is_on():   # владелец обновляет бота: без ИИ, на обращения шуточная фраза, сам не влезает
        phrase = maint.pick(chat_id, user_row["user_id"]) if act is brain.Act.AI_REPLY else None
        if phrase:
            await say(bot, chat_id, phrase, reply_to=message)
        return
    if act is brain.Act.AI_REPLY and not spam_guard.allow(chat_id, user_row["user_id"], time.time()):
        return  # человек долбит бота обращениями: молча пропускаем, ИИ не тратим

    lock = talk.chat_lock(chat_id)
    if act is not brain.Act.AI_REPLY:
        if lock.locked():
            return  # бот уже что-то пишет в этот чат, второй раз не влезаем
        await db.update_chat(chat_id, last_jump=time.time())

    author = user_row["name"]
    intent = brain.detect_intent(text) if act is brain.Act.AI_REPLY else None
    if config.LITE and intent == "quiz":
        intent = None   # облегчённая версия: без викторин
    if intent == "quiz" and not (chat_row["games"] and chat_row["quiz"]):
        intent = None
    if intent in ("quiet", "talk"):
        if not await perms.is_admin(bot, message):
            await say(bot, chat_id, "это пусть админы решают 😏", reply_to=message)
        elif intent == "quiet":
            await db.update_chat(chat_id, quiet_until=now + 3600)
            await say(bot, chat_id, random.choice(QUIET_REPLIES), reply_to=message)
        else:
            await db.update_chat(chat_id, quiet_until=0)
            await say(bot, chat_id, random.choice(TALK_REPLIES), reply_to=message)
        return
    if intent == "summary" and not await perms.is_real_admin(bot, message):
        await say(bot, chat_id, "Сводку делаю только по просьбе админов чата", reply_to=message)
        return
    try:
        async with lock:
            if intent == "summary":
                await fun.summary(bot, chat_row, message, text)
            elif intent == "joke":
                await fun.joke(bot, chat_row, message, author)
            elif intent == "roast":
                await fun.roast(bot, chat_row, message, user_row)
            elif intent == "quiz":
                await quiz.start(bot, chat_row, message)
            elif act is brain.Act.PHRASE:
                await talk.phrase_answer(bot, chat_row, message, author)
            else:
                images = await vision.photos_for(message) if vision_on else None
                await talk.ai_answer(bot, chat_row, message, author, text or describe(message),
                                     jump=act is brain.Act.AI_JUMP, images=images)
    except Exception:
        log.exception("Не получилось ответить в чате %s", chat_id)


async def _mentions_creator(message: Message) -> bool:
    """Про создателя: имя, любой его юзернейм, упоминание, слова создатель и разработчик, ответ на его сообщение."""
    from bot.services import creator
    return creator.touches(message, message.text or message.caption or "")
