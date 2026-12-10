"""Работа в чате: /work (или «работа», «смена»): смена раз в 4 часа. Нет профессии: выбор кнопками.
«профессия» или кнопка «💼 Сменить профессию»: выбор из открытых по уровню, сменить можно раз в сутки.
Кнопки wk:<хозяин>:<действие>[:<профессия>], нажимает только хозяин. Логика: bot/economy/work.py."""

import logging
import re

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message

from bot.economy import catalog, hooks, store, work
from bot.handlers.economy.common import kb, name_of
from bot.middlewares import GROUPS
from bot.services.out import say
from bot.textutil import mention

log = logging.getLogger(__name__)
router = Router(name="economy_work")

_TAIL = r"(@\w+)?\s*[!?.]*\s*$"
SHIFT = re.compile(r"^\s*(/work|работа|работать|смена|на работу)" + _TAIL, re.I)
JOBS = re.compile(r"^\s*(/job|профессия|профессии|сменить профессию)" + _TAIL, re.I)
EVENTS = {"bonus": "🎉 Премия от начальника: +50%!", "fine": "😬 Штраф за опоздание: −30%",
          "sleep": "😴 Проспал смену, сегодня без зарплаты"}


async def work_filter(message: Message, chat_row=None) -> dict | bool:
    if not hooks.enabled(chat_row) or not message.from_user:
        return False
    text = message.text or ""
    if SHIFT.match(text):
        return {"wcmd": "shift"}
    if JOBS.match(text):
        return {"wcmd": "jobs"}
    return False


async def jobs_screen(user_id: int, name: str) -> tuple[str, list]:
    """Профессии по ступеням: открытые нажимаются, закрытые с замком и уровнем."""
    w = await store.wallet(user_id, name)
    lines = [f"💼 <b>Профессии</b> · {mention(user_id, name)}",
             f"Твой уровень: <b>{w['level']}</b>. Сменить профессию можно раз в сутки, стаж при смене начнётся заново",
             ""]
    rows = []
    for tier in catalog.JOB_TIERS:
        pair = [k for k in catalog.JOB_ORDER if catalog.JOBS[k]["level"] == tier]
        row = []
        for k in pair:
            j = catalog.JOBS[k]
            lo, hi = j["pay"]
            mark = "✅ " if w["job"] == k else ""
            lines.append(f"{mark}{j['emoji']} {j['name']} · с {j['level']} ур. · {catalog.num(lo)}–{catalog.num(hi)} 💵")
            label = (f"✅ {j['name']}" if w["job"] == k else f"{j['emoji']} {j['name']}") if w["level"] >= tier \
                else f"🔒 {j['name']} · {tier} ур."
            row.append((label, f"wk:{user_id}:j:{k}"))
        rows.append(row)
    rows.append([("✖️ Закрыть", f"wk:{user_id}:x")])
    return "\n".join(lines), rows


def shift_text(user_id: int, name: str, res: dict) -> str:
    job = res["job"]
    lines = [f"{job['emoji']} <b>Смена {job['by']} окончена</b> · {mention(user_id, name)}", res["line"].capitalize()]
    if res["event"]:
        lines.append(EVENTS[res["event"]])
    lines.append(f"<b>+{catalog.money(res['pay'])}</b>" if res["pay"] else "<b>+0 💵</b>")
    if res["senior"]:
        lines.append(f"📈 Стаж: +{res['senior']}% к зарплате")
    lines.append(f"Следующая смена через {catalog.WORK_EVERY // 3600} часа")
    return "\n".join(lines)


@router.message(F.chat.type.in_(GROUPS), F.text, work_filter)
async def on_work(message: Message, bot: Bot, wcmd: str) -> None:
    chat_id, user = message.chat.id, message.from_user
    name = name_of(user)
    try:
        if wcmd == "jobs":
            text, rows = await jobs_screen(user.id, name)
            return await say(bot, chat_id, text, reply_to=message, markup=kb(rows))
        res = await work.shift(user.id, name)
        if res == "nojob":
            text, rows = await jobs_screen(user.id, name)
            return await say(bot, chat_id, "💼 Сначала выбери профессию 👇\n\n" + text, reply_to=message,
                             markup=kb(rows))
        if isinstance(res, str):
            return await say(bot, chat_id, res, reply_to=message)
        await say(bot, chat_id, shift_text(user.id, name, res), reply_to=message,
                  markup=kb([[("💼 Сменить профессию", f"wk:{user.id}:list")]]))
    except Exception:
        log.exception("Работа: команда в чате %s", chat_id)


@router.callback_query(F.data.startswith("wk:"))
async def on_button(cb: CallbackQuery, bot: Bot) -> None:
    parts = cb.data.split(":")
    owner, action = int(parts[1]), parts[2]
    user = cb.from_user
    if user.id != owner:
        return await cb.answer("Это не твоё меню, напиши /work", show_alert=True)
    name = name_of(user)
    if action == "x":
        await cb.answer()
        try:
            return await cb.message.delete()
        except Exception:
            return await cb.message.edit_reply_markup(reply_markup=None)
    if action == "list":
        await cb.answer()
        text, rows = await jobs_screen(user.id, name)
        return await say(bot, cb.message.chat.id, text, markup=kb(rows))
    if action == "j":
        why = await work.choose(user.id, parts[3])
        if why:
            return await cb.answer(why, show_alert=True)
        j = catalog.JOBS[parts[3]]
        await cb.answer(f"{j['emoji']} Теперь ты {j['name'].lower()}!", show_alert=True)
        try:
            await cb.message.edit_text(f"{j['emoji']} {mention(user.id, name)} теперь {j['name'].lower()}! "
                                       "Первая смена: /work", parse_mode="HTML")
        except Exception:
            pass
