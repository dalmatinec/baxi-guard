"""Голосовое в текст (в чатах, где владелец включил 🎙 Голос).

  ответом на голосовое: /text, «текст», «текстом», «расшифруй», «в текст» (можно с «бакси,» впереди) → Бакси пишет, что сказали
  под длинными голосовыми (от 20 секунд) Бакси сам предлагает кнопку «📝 Текстом» (не чаще раза в минуту)
  /textoff и /texton: админы чата выключают и включают эти предложения (то же в настройках чата → Фишки)
  /autotext: авторасшифровка, админы включают, и Бакси сам отвечает текстом на каждое голосовое, пока не выключат
             (той же командой, кнопкой «🔕 Выключить» под каждой расшифровкой или в Фишках)
Один раз в чате Бакси рассказывает, что так умеет. Распознанное уже есть в памяти (voice.heard), второй раз
за то же голосовое не платим."""

import logging
import re
import time

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, ReplyParameters

from bot import config, db
from bot.middlewares import GROUPS
from bot.services import perms, voice
from bot.services.out import say
from bot.textutil import esc, full_name, mention

log = logging.getLogger(__name__)
router = Router(name="voicetext")

ASK = re.compile(r"^\s*(/text(@\w+)?|(бакси[,\s]+)?(текстом|текст|расшифруй|расшифровка|расшифровать|в текст)|что (он|она) сказал[аи]?)\s*[!?.]*\s*$",
                 re.I)
TOGGLE = re.compile(r"^\s*/(textoff|texton)(@\w+)?\s*$", re.I)
AUTO = re.compile(r"^\s*(/autotext(@\w+)?|авторасшифровка)\s*$", re.I)
OFF_KB = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔕 Выключить авторасшифровку",
                                                                     callback_data="vt:off")]])
HINT_FROM = 20          # секунд: под голосовыми длиннее Бакси предлагает кнопку «Текстом»
HINT_GAP = 60           # в одном чате не чаще раза в минуту
_last_hint: dict[int, float] = {}
INTRO = ("🎧 Кстати, я понимаю голосовые. Ответь на голосовое словом <b>текст</b>, и я его расшифрую. "
         "Расшифровывать все голосовые подряд: /autotext")


async def _chat_ok(message: Message, chat_row) -> bool:
    return bool(chat_row and voice.enabled(chat_row))


async def _text_of(bot: Bot, msg: Message) -> str:
    return voice.heard(msg.chat.id, msg.message_id) or await voice.hear_any(bot, msg)


def _has_sound(message: Message) -> bool:
    return voice.media_of(message.reply_to_message) is not None


def _who(msg: Message) -> str:
    u = msg.from_user
    return mention(u.id, full_name(u.first_name, u.last_name, u.username)) if u else "кто-то"


# ---------- команды ----------

@router.message(F.chat.type.in_(GROUPS), F.text.regexp(TOGGLE))
async def on_toggle(message: Message, bot: Bot, chat_row=None) -> None:
    if not await _chat_ok(message, chat_row):
        return
    if not await perms.is_admin(bot, message):
        return await say(bot, message.chat.id, "это пусть админы решают 😏", reply_to=message)
    on = message.text.strip().lower().startswith("/texton")
    await db.update_chat(message.chat.id, voice_hint=1 if on else 0)
    await say(bot, message.chat.id, "📝 Буду предлагать расшифровку под длинными голосовыми" if on else
              "📝 Больше не предлагаю. Расшифровать можно всегда: ответь на голосовое словом <b>текстом</b>",
              reply_to=message)


@router.message(F.chat.type.in_(GROUPS), F.text.regexp(AUTO))
async def on_auto(message: Message, bot: Bot, chat_row=None) -> None:
    if not await _chat_ok(message, chat_row):
        return
    if not await perms.is_admin(bot, message):
        return await say(bot, message.chat.id, "это пусть админы решают 😏", reply_to=message)
    on = not chat_row["voice_auto"]
    await db.update_chat(message.chat.id, voice_auto=1 if on else 0)
    await say(bot, message.chat.id,
              "📝 Авторасшифровка включена: на каждое голосовое отвечу текстом. Выключить: /autotext" if on else
              "📝 Авторасшифровка выключена. Разово можно всегда: ответь на голосовое словом <b>текст</b>",
              reply_to=message)


@router.message(F.chat.type.in_(GROUPS), F.text.regexp(ASK), _has_sound)
async def on_ask(message: Message, bot: Bot, chat_row=None) -> None:
    """«текст» ответом на голосовое, MP3, видео или кружок. Владельцу можно в любом чате, даже где голос выключен."""
    owner = bool(message.from_user and message.from_user.id in config.OWNER_IDS)
    if not owner and not await _chat_ok(message, chat_row):
        return
    from bot.services import b2b
    if not await b2b.my_turn(bot, message.chat.id, message.message_id):
        return   # бот-друг в чате: расшифрует он
    rt = message.reply_to_message
    text = await _text_of(bot, rt)
    await say(bot, message.chat.id, f"📝 {_who(rt)}:\n<blockquote>{esc(text)}</blockquote>" if text else
              "📝 не разобрал, что там сказали 🤷", reply_to=rt)


# ---------- кнопка «Текстом» под длинными голосовыми ----------

async def after_voice(bot: Bot, chat_row, message: Message) -> None:
    """Вызывается после распознавания (middlewares): один раз рассказать о фишке и предложить кнопку."""
    chat_id = chat_row["chat_id"]
    try:
        from bot.services import b2b
        if chat_row["voice_auto"] and await b2b.my_turn(bot, chat_id, message.message_id):   # авторасшифровка
            text = voice.heard(chat_id, message.message_id)
            if text:
                await bot.send_message(chat_id, f"📝 {_who(message)}:\n<blockquote>{esc(text)}</blockquote>",
                                       parse_mode="HTML", reply_markup=OFF_KB, disable_notification=True,
                                       reply_parameters=ReplyParameters(message_id=message.message_id,
                                                                        allow_sending_without_reply=True))
            return
        if await db.kv_get(f"voice_intro_{chat_id}") != "1":
            await db.kv_set(f"voice_intro_{chat_id}", "1")
            await say(bot, chat_id, INTRO)
            return
        if not chat_row["voice_hint"] or message.voice.duration < HINT_FROM:
            return
        if time.time() - _last_hint.get(chat_id, 0) < HINT_GAP:
            return
        _last_hint[chat_id] = time.time()
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="📝 Текстом", callback_data=f"vt:{message.message_id}")]])
        await bot.send_message(chat_id, "🎧", reply_markup=markup,
                               reply_parameters=ReplyParameters(message_id=message.message_id,
                                                                 allow_sending_without_reply=True),
                               disable_notification=True)
    except Exception as exc:
        log.info("Подсказка расшифровки не ушла: %s", exc)


@router.callback_query(F.data == "vt:off")
async def on_auto_off(cb: CallbackQuery, bot: Bot) -> None:
    chat_id = cb.message.chat.id
    if not await perms.is_admin_id(bot, chat_id, cb.from_user.id):
        return await cb.answer("выключить могут только админы чата", show_alert=True)
    await db.update_chat(chat_id, voice_auto=0)
    await cb.answer("🔕 Авторасшифровка выключена", show_alert=True)
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await say(bot, chat_id, "🔕 Авторасшифровка выключена. Включить снова: /autotext")


@router.callback_query(F.data.startswith("vt:"))
async def on_button(cb: CallbackQuery, bot: Bot) -> None:
    msg = cb.message
    voice_msg = msg.reply_to_message if msg else None
    text = voice.heard(msg.chat.id, int(cb.data[3:])) if msg else ""
    if not text and voice_msg and voice_msg.voice:
        text = await voice.hear(bot, voice_msg)
    await cb.answer()
    who = _who(voice_msg) if voice_msg else "кто-то"
    try:
        await msg.edit_text(f"📝 {who}:\n<blockquote>{esc(text)}</blockquote>" if text else
                            "📝 не разобрал, что там сказали 🤷", parse_mode="HTML")
    except Exception:
        pass


# ---------- владелец в личке: прислал аудио, MP3, видео или голосовое → расшифровка ----------

def _owner_dm(message: Message) -> bool:
    return bool(message.from_user and message.from_user.id in config.OWNER_IDS
                and voice.media_of(message) is not None)


@router.message(F.chat.type == "private", StateFilter(None), _owner_dm)
async def on_owner_file(message: Message, bot: Bot) -> None:
    if not voice.can_hear():
        return await message.answer("📝 Расшифровка не настроена: нужен ключ Яндекса в .env")
    wait = await message.answer("📝 Расшифровываю, длинное может занять минуту...")
    text = await voice.hear_any(bot, message, max_seconds=voice.OWNER_MAX_SECONDS)
    try:
        await wait.delete()
    except Exception:
        pass
    if not text:
        return await message.answer("📝 Не получилось. Бывает, если файл длиннее 15 минут, в нём нет речи "
                                    "или на сервере нет ffmpeg (apt install -y ffmpeg)")
    for i in range(0, len(text), 3500):   # длинный текст частями
        await message.answer(f"<blockquote expandable>{esc(text[i:i + 3500])}</blockquote>", parse_mode="HTML")
