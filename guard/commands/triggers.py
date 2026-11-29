"""Триггеры в чате.

Управление прямо в чате (право 🧩 триггеры, создатель всегда):
  +тр слово  (/addt)    ответом на сообщение: сохранить его (текст с премиум-эмодзи, пересланное, фото, видео,
                        гифка, стикер, голосовое, файл) как ответ на «слово»; несколько слов через запятую
  -тр слово  (/delt)    удалить; несколько через запятую
  тр         (/triggers) список триггеров чата
Старые «+триггер», «-триггер», «триггеры», «+trigger» тоже работают. Удалить много разом: по команде
в строке одним сообщением (можно переслать из «Избранного»).
То же самое есть в личке: ⚙️ чат → 🧩 Триггеры.

Срабатывание: сообщение целиком совпало со словом триггера (без регистра, ё/е и знаков по краям)."""

import re

from aiogram import Bot, F, Router
from aiogram.types import Message

from guard import menus, out, perms
from guard.modules import triggers
from guard.commands.util import done
from guard.out import thread_of

router = Router(name="triggers")
router.message.filter(F.chat.type.in_({"group", "supergroup"}))

# русские и латинские: +тр / /addt, -тр / /delt, тр / /triggers (и старые +триггер, -триггер, триггеры)
_ADD = re.compile(r"^\s*(?:\+\s*(?:тр[иі]ггер|тр|trigger)|/addt(?:@\w+)?)\s+(.+)$", re.I | re.S)
_DEL = re.compile(r"^\s*(?:-\s*(?:тр[иі]ггер|тр|trigger)|/delt(?:@\w+)?)\s+(.+)$", re.I | re.S)
_LIST = re.compile(r"^\s*(?:тр[иі]ггеры|тр|/?triggers(?:@\w+)?)\s*$", re.I)


def words_of(raw: str) -> list[str]:
    """«привет, hi» -> ['привет', 'hi']; пустые и повторы выкидываем."""
    seen, result = set(), []
    for part in raw.split(","):
        w = triggers.norm(part)
        if w and w not in seen:
            seen.add(w)
            result.append(w)
    return result[:20]


BOT_COMMANDS = menus.all_names()


def real_reply(message: Message) -> Message | None:
    from guard.commands.moderation import real_reply as rr
    return rr(message)


async def trigger_command(message: Message, allowed: bool = True) -> dict | bool:
    text = message.text or ""
    name, m = "", None
    for cmd, rx in (("add", _ADD), ("del", _DEL), ("list", _LIST)):
        m = rx.match(text)
        if m:
            name = cmd
            break
    if not name:
        return False
    if not allowed or not await perms.message_has(message, perms.R_TRIGGERS):
        return False
    return {"cmd": name, "word": (m.group(1) if m.groups() else "").strip()}


@router.message(trigger_command)
async def on_trigger_command(message: Message, chat_row: dict, cmd: str, word: str) -> None:
    chat_id = message.chat.id
    if cmd == "list":
        items = list((await triggers.all_of(chat_id)).values())
        if not items:
            await done(message, chat_row, "триггеров пока нет. Добавить: ответьте «+тр слово» на сообщение.")
            return
        lines = [f"{i}. {out.esc(t['word'])}" for i, t in enumerate(items[:150], 1)]
        if len(items) > 150:
            lines.append(f"и ещё {len(items) - 150}")
        await done(message, chat_row, f"триггеры ({len(items)}):\n" + "\n".join(lines))
        return
    words = words_of(word)
    if not words:
        await done(message, chat_row, "напишите слово после команды.")
        return
    if cmd == "del":
        gone = [w for w in words if await triggers.delete(chat_id, w)]
        missing = [w for w in words if w not in gone]
        parts = []
        if gone:
            parts.append(("удалён триггер " if len(gone) == 1 else "удалены триггеры ") + _q(gone))
        if missing:
            parts.append(("нет триггера " if len(missing) == 1 else "нет триггеров ") + _q(missing))
        await done(message, chat_row, ". ".join(parts) + ".")
        return
    rt = real_reply(message)
    if rt is None:
        await done(message, chat_row, "ответьте «+тр слово» на сообщение, которым бот будет отвечать: текст, "
                                      "пересланное, фото, видео, гифка, стикер, голосовое или файл.")
        return
    body = triggers.content_of(rt)
    if body is None:
        await done(message, chat_row, "такое сообщение сохранить не могу.")
        return
    saved = []
    for w in words:
        error = await triggers.save(chat_id, w, *body, message.from_user.id)
        if error:
            head = (("сохранён " if len(saved) == 1 else "сохранены ") + _q(saved) + ". ") if saved else ""
            await done(message, chat_row, head + error + ".")
            return
        saved.append(w)
    await done(message, chat_row, ("триггер " if len(saved) == 1 else "триггеры ") + _q(saved)
               + (" сохранён" if len(saved) == 1 else " сохранены") + ". Напишут это слово, отвечу.")


def _q(words: list[str]) -> str:
    return ", ".join(f'"{out.esc(w)}"' for w in words)


async def is_trigger(message: Message, allowed: bool = True) -> dict | bool:
    text = message.text or ""
    if not allowed or not text or (message.from_user and message.from_user.is_bot):
        return False
    if text.startswith("/"):   # триггер «/правила»: да, но не команды бота
        name = text[1:].split("@", 1)[0].split(maxsplit=1)[0].lower() if len(text) > 1 else ""
        if not name or name in BOT_COMMANDS or " " in text.strip():
            return False
        text = text.split("@", 1)[0]
    trig = await triggers.match(message.chat.id, text)
    return {"trig": trig} if trig else False


@router.message(is_trigger)
async def on_trigger(message: Message, bot: Bot, trig: dict) -> None:
    if not triggers.cooled(message.chat.id, trig["word"]):
        return
    try:
        await triggers.send(bot, message.chat.id, trig, reply_to=message.message_id, thread=thread_of(message))
    except Exception:
        pass
