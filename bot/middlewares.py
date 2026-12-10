"""Перед любым обработчиком в группе: регистрируем чат, юзера и пишем сообщение в историю.
Так бот «видит» весь чат, даже когда молчит."""

import logging

from aiogram import BaseMiddleware
from aiogram.types import Message

from bot import ai, db
from bot.textutil import full_name, is_laugh, is_mat

log = logging.getLogger(__name__)

GROUPS = {"group", "supergroup"}
TRACKED = {"text", "sticker", "photo", "video", "animation", "voice", "video_note", "document", "audio"}


def describe(message: Message) -> str:
    """Сообщение в виде текста для истории: нейросеть не видит картинки, но знает, что они были."""
    caption = message.text or message.caption or ""
    ct = message.content_type
    if ct == "text":
        return caption
    emoji = message.sticker.emoji if message.sticker and message.sticker.emoji else ""
    marks = {"sticker": f"[стикер {emoji}]" if emoji else "[стикер]",
             "photo": "[фото]", "video": "[видео]", "animation": "[гифка]", "voice": "[голосовое]",
             "video_note": "[кружок]", "document": "[файл]", "audio": "[музыка]"}
    mark = marks.get(ct, "[сообщение]")
    return f"{mark} {caption}".strip()


LAUGH_EMOJI = {"😂", "🤣", "😹", "😆"}


def real_reply(message: Message) -> Message | None:
    """Сообщение, на которое ответили. В форумах «ответ» на начало темы ответом не считаем."""
    rt = message.reply_to_message
    if rt is None or rt.forum_topic_created:
        return None
    if message.is_topic_message and rt.message_id == message.message_thread_id:
        return None
    return rt


class CommandResetsState(BaseMiddleware):
    """Любая команда в личке (/start, /admin, /profile...) сбрасывает недоделанный ввод: если владелец нажал
    «Написать от бота» или человек «Поставить стикер» и бросил, команда не уйдёт в чат и не застрянет."""

    async def __call__(self, handler, event: Message, data: dict):
        if event.chat.type == "private" and (event.text or "").startswith("/") \
                and not (event.text or "").startswith("/cancel"):
            state = data.get("state")
            if state is not None and await state.get_state() is not None:
                await state.clear()
        return await handler(event, data)


class GroupTracker(BaseMiddleware):
    async def __call__(self, handler, event: Message, data: dict):
        if event.chat.type == "private" and event.from_user and not event.from_user.is_bot:
            try:  # запоминаем, кто писал в личку: для рассылок и охвата рекламы
                await db.touch_dm(event.from_user.id, full_name(event.from_user.first_name, event.from_user.last_name),
                                  event.from_user.username or "")
            except Exception:
                log.exception("Не записал пользователя лички")
        if event.chat.type not in GROUPS:
            return await handler(event, data)
        try:
            if event.migrate_from_chat_id:  # группа стала супергруппой: переносим настройки
                await db.migrate_chat(event.migrate_from_chat_id, event.chat.id)
            chat = await db.ensure_chat(event.chat.id, event.chat.title or "")
            if not chat["approved"]:
                # чат не одобрен: бот молчит, а владельцу уходит заявка (один раз)
                from bot.services import approval
                await approval.request(data["bot"], event.chat.id, event.chat.title or "")
                return None
            from bot.services import license
            if license.sleeping():
                return None  # копия white label не оплачена: в чатах молчим
            data["chat_row"] = chat
            ai.CURRENT_CHAT.set(chat)  # для тарифа: бесплатным чатам нейросеть не отвечает
            user = event.from_user
            friend = None
            if user and user.is_bot and user.id != data["bot"].id:   # бот-друг (Bot-to-Bot): видим как участника
                from bot.services import b2b
                friend = await b2b.friend_of(user)
                data["friend_bot"] = friend
            if user and (not user.is_bot or friend) and not event.sender_chat and event.content_type in TRACKED:
                name = full_name(user.first_name, user.last_name, user.username)
                if not friend:   # бот-друг не участник: ни в топах, ни в паре дня, ни в играх и экономике
                    data["user_row"] = await db.touch_user(event.chat.id, user.id, name, user.username or "")
                    from bot.fc import logic as fc_logic, store as fc_store   # ♾ ФК: bot/fc/
                    if not event.forward_origin and fc_logic.counts(event.text or event.caption or ""):
                        await fc_store.add(event.chat.id, user.id)
                reply_name, reply_user_id = "", 0
                rt = real_reply(event)
                if rt and rt.from_user:
                    bot = data["bot"]
                    reply_user_id = rt.from_user.id
                    reply_name = chat["bot_name"] if rt.from_user.id == bot.id else \
                        full_name(rt.from_user.first_name, rt.from_user.last_name, rt.from_user.username)
                text = describe(event)
                if event.content_type == "voice" and not friend:
                    from bot.services import voice
                    if voice.enabled(chat):   # 🎙 включён: голосовое становится текстом для памяти и ответа
                        heard = await voice.hear(data["bot"], event)
                        if heard:
                            text = f"[голосовое] {heard}"
                            from bot.handlers.voicetext import after_voice
                            await after_voice(data["bot"], chat, event)
                await db.add_history(event.chat.id, event.message_id, user.id, name, text, reply_name,
                                     reply_user_id=reply_user_id)
                if not friend:   # бот-друг: в памяти переписки есть, но людей, итоги и монеты не трогает
                    from bot.services import talk as _talk
                    _talk.mark_human(event.chat.id)
                    await db.add_daily(event.chat.id, user.id, name, is_mat(event.text or event.caption or ""))
                    from bot.economy import hooks  # опыт и монеты за сообщение (не чаще 2 раз в минуту)
                    await hooks.on_group_message(data["bot"], chat, event, name)
                    # ответили «ахаха» на чужое сообщение: автору плюс в «самого смешного»
                    if (rt and rt.from_user and not rt.from_user.is_bot and rt.from_user.id != user.id
                            and (is_laugh(event.text or "") or (event.sticker and event.sticker.emoji in LAUGH_EMOJI))):
                        await db.add_laugh(event.chat.id, rt.from_user.id, reply_name)
        except Exception:
            log.exception("Не удалось записать сообщение в базу")
        return await handler(event, data)


class CallbackThrottle(BaseMiddleware):
    """Защита от многократных нажатий: та же кнопка того же человека чаще раза в секунду и больше 8 нажатий
    за 5 секунд молча гасятся. Так кнопки записи, отмены мута и периодов ФК не задваиваются, а бот не ловит
    лимиты Telegram от одного любителя потыкать."""

    SAME_GAP, BURST, WINDOW = 1.0, 8, 5.0

    def __init__(self):
        self._last: dict[tuple, float] = {}
        self._hits: dict[int, list[float]] = {}

    async def __call__(self, handler, event, data):
        import time
        now = time.monotonic()
        uid = event.from_user.id if event.from_user else 0
        msg_id = event.message.message_id if event.message else 0
        key = (uid, msg_id, event.data)
        hits = [t for t in self._hits.get(uid, []) if now - t < self.WINDOW]
        if now - self._last.get(key, 0) < self.SAME_GAP or len(hits) >= self.BURST:
            try:
                await event.answer()
            except Exception:
                pass
            return None
        self._last[key] = now
        hits.append(now)
        self._hits[uid] = hits
        if len(self._last) > 5000:   # не копим память
            self._last = {k: v for k, v in self._last.items() if now - v < 60}
            self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] < 60}
        return await handler(event, data)

