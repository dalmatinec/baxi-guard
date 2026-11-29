"""💳 Долги в чате: /dolg (долг), /undolg (-долг), /dolgi (долги). Русские слова превращает в команды aliases.py.

Записывать и закрывать может тот, у кого право 🎮 игры. Список видят все (участникам раз в минуту на чат)."""

import re
import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message

from guard import out, perms, texts
from guard.commands.util import done
from guard.games import core, debts
from guard.modules import rewards
from guard.parse import strip_command

router = Router(name="debts")
router.message.filter(F.chat.type.in_({"group", "supergroup"}))

HOW = ("ответьте на сообщение победителя: «долг текст» (/dolg текст), например «долг 100 звёзд, спонсор @ник». "
       "Без ответа: «долг @ник текст» или «долг ID текст». Дата и время запишутся сами.")
_list_last: dict[int, float] = {}
_NUMBER = re.compile(r"^\s*(\d{1,3})(?:\s+(.*))?$", re.S)


async def can(message: Message) -> bool:
    return await perms.message_has(message, perms.R_GAMES)


@router.message(Command("dolg"))
async def cmd_dolg(message: Message, chat_row: dict, allowed: bool) -> None:
    from guard.commands.moderation import resolve
    if not await can(message):
        return
    if not allowed:
        await done(message, chat_row, "игры в этом чате не активны (нужна подписка).")
        return
    args, target, error = await resolve(message, with_time=False)
    if target is None:
        await done(message, chat_row, HOW if "укажите" in error else error)
        return
    if target.user_id == message.bot.id:
        return
    last = await core.last(message.chat.id)
    game_id = last["id"] if last and time.time() - last["started_at"] < debts.GAME_FRESH else 0
    d = await debts.add(message.chat.id, target.user_id, target.name, args.reason, message.from_user.id, game_id)
    if d is None:
        await done(message, chat_row, f"открытых долгов уже {debts.MAX_OPEN}, закройте выданные: /undolg.")
        return
    if game_id:
        given = await rewards.winner(game_id, target.user_id, target.name)
    else:
        given = await rewards.give(target.user_id, rewards.WIN, f"win:debt:{d['id']}", "победа (долг)", target.name)
    n = len(await debts.open_of(message.chat.id))
    await texts.send(message.bot, chat_row, "debt", reply_to=message, ttl=0,
                     user=out.mention(target.user_id, target.name), text=out.esc(args.reason) or "без описания",
                     date=debts.when(d["ts"]), admin=out.mention(message.from_user.id, out.full_name(message.from_user)),
                     coins=coins_line(given),
                     number=str(n))


def coins_line(given: int) -> str:
    from guard.modules import baxi
    if given:
        return f"+{given} монет Бакси"
    if not baxi.configured():
        return "монеты Бакси начисляются, когда Бакси подключён"
    return "монеты Бакси за эту игру уже начислены или придут чуть позже"


@router.message(Command("undolg"))
async def cmd_undolg(message: Message, chat_row: dict) -> None:
    from guard.commands.moderation import real_reply, resolve
    if not await can(message):
        return
    chat_id = message.chat.id
    rest = strip_command(message.text or "")
    found, note = None, ""
    m = _NUMBER.match(rest)
    if m and real_reply(message) is None:          # «-долг 3»: третий в списке
        found, note = await debts.by_number(chat_id, int(m.group(1))), (m.group(2) or "").strip()
        if found is None:
            await done(message, chat_row, f"долга номер {m.group(1)} нет. Список: «долги».")
            return
    else:
        has_target = real_reply(message) is not None or rest.startswith("@") or \
            any(e.type == "text_mention" for e in message.entities or []) or (rest.split() or [""])[0].isdigit()
        if has_target:
            args, target, error = await resolve(message, with_time=False)
            if target is None:
                await done(message, chat_row, error)
                return
            items = await debts.open_of(chat_id, target.user_id)
            if not items:
                await done(message, chat_row, f"у {out.mention(target.user_id, target.name)} нет открытых долгов.")
                return
            match = [d for d in items if args.reason and args.reason.lower() in d["text"].lower()]
            found, note = (match or items)[0], args.reason
        elif rest:
            items = await debts.by_text(chat_id, rest)
            if len(items) > 1:
                all_open = await debts.open_of(chat_id)
                lines = [debts.line(all_open.index(d) + 1, d) for d in items[:15]]
                await done(message, chat_row, "подходят несколько, закройте по номеру: «-долг 3».\n" + "\n".join(lines))
                return
            if not items:
                await done(message, chat_row, "такого долга нет. Список: «долги».")
                return
            found = items[0]
        else:
            await done(message, chat_row, "какой долг закрыть: ответом на сообщение человека, «-долг @ник», "
                                          "«-долг 3» (номер из списка) или «-долг текст».")
            return
    await debts.close(found["id"], message.from_user.id, note)
    left = len(await debts.open_of(chat_id, found["user_id"]))
    tail = f" У него ещё {left}." if left else ""
    await done(message, chat_row, f"✅ долг {out.mention(found['user_id'], found['name'])} закрыт "
                                  f"({out.esc(found['text']) or 'без описания'}, от {debts.when(found['ts'])}).{tail}")


@router.message(Command("dolgi"))
async def cmd_dolgi(message: Message, chat_row: dict) -> None:
    if not message.from_user:
        return
    staff = await can(message)
    now = time.monotonic()
    if not staff and now - _list_last.get(message.chat.id, float("-inf")) < 60:
        return
    _list_last[message.chat.id] = now
    items = await debts.open_of(message.chat.id)
    if not items:
        await out.say(message.bot, message.chat.id, "💳 Долгов нет, всё выдано.", reply_to=message,
                      ttl=chat_row.get("reply_ttl", 0))
        return
    lines = [debts.line(i, d) for i, d in enumerate(items, 1)]
    head = f"💳 <b>Долги</b> · {len(items)}\n➖➖➖➖➖"
    foot = "\n➖➖➖➖➖\nЗакрыть: «-долг 3» или ответом «-долг»." if staff else ""
    chunk = [head]
    for ln in lines:
        if sum(len(x) + 1 for x in chunk) + len(ln) + len(foot) > 3800:
            await out.say(message.bot, message.chat.id, "\n".join(chunk), reply_to=message, ttl=0)
            chunk = []
        chunk.append(ln)
    await out.say(message.bot, message.chat.id, "\n".join(chunk) + foot, reply_to=message, ttl=0)
