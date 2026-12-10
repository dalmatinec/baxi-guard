"""Админка → 🛡 Моя защита: как Бакси относится к создателю. Вкл/выкл защиты, похвала, имя, юзернеймы
(сами из Telegram, кнопка обновить), сколько держать обидчика, как часто ему отвечать, кто под прицелом сейчас
(отпустить), проверка фразы: посчитает ли её оскорблением и что ответит. Логика: bot/services/creator.py."""

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import db
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.services import creator
from bot.textutil import esc, short

router = Router(name="admin-guard")
BACK = ("⬅️ Моя защита", "cg:menu")


class GuardEdit(StatesGroup):
    name = State()
    test = State()


def _left(seconds: float) -> str:
    m = max(1, int(seconds // 60))
    return f"{m} мин"


async def _menu(target) -> None:
    c = await creator.load_cfg()
    users = creator.usernames()
    contact = await creator.contact()
    hunted = creator.offenders()
    often = "на каждое" if not c["gap"] else f"не чаще раза в {c['gap']} сек"
    lo, hi = creator.delay_range()
    wait = "сразу" if hi <= 0 else f"через {lo:g}-{hi:g} сек"
    text = ("🛡 <b>Моя защита</b>\n\n"
            f"Защита: <b>{'включена' if c['on'] else 'выключена'}</b>\n"
            f"Имя: <b>{esc(creator.name()) or 'не задано'}</b>\n"
            f"Юзеры: {esc(', '.join('@' + u for u in users)) if users else 'пока не получил'}\n"
            f"Для заказов: {esc(contact) or 'нет'}\n\n"
            "Кто оскорбит тебя по имени, юзеру, словам создатель или разработчик, или ответом на твоё сообщение, "
            "получит жёсткий ответ без юмора, с матом в любом чате, даже в тихие часы.\n"
            f"Держу обидчика <b>{c['hold_min']} мин</b> после последнего выпада, отвечаю ему "
            f"<b>{often}</b>.\n"
            f"Пауза перед ответом: <b>{wait}</b>, в это время видно печатает\n"
            f"Похвала: <b>{'всегда, когда речь о тебе' if c['praise'] else 'изредка'}</b>\n\n"
            f"🎯 Под прицелом сейчас: <b>{len(hunted)}</b>")
    hold = [(("✅ " if c["hold_min"] == v else "🎯 ") + "Держать " + (f"{v} мин" if v < 60 else f"{v // 60} ч"),
             f"cg:h:{v}") for v in creator.HOLD_STEPS]
    gap = [(("✅ " if c["gap"] == v else "💬 ") + ("На каждое" if not v else f"Раз в {v} сек"), f"cg:g:{v}")
           for v in creator.GAP_STEPS]
    delay = [(("✅ " if c["delay"] == v else "⏳ ") + ("Пауза: нет" if v == "0-0" else f"Пауза {v} сек"),
              f"cg:d:{v}") for v in creator.DELAY_STEPS]
    rows = [
        [(f"{'✅' if c['on'] else '❌'} Защита", "cg:t:on", "success" if c["on"] else "danger"),
         (f"{'✅' if c['praise'] else '❌'} Похвала", "cg:t:praise")],
        [("✏️ Имя", "cg:name"), ("🔄 Обновить юзеры", "cg:users")],
        hold[:2], hold[2:], gap[:2], gap[2:], delay[:2], delay[2:],
        [(f"🎯 Под прицелом · {len(hunted)}", "cg:list"), ("🧪 Проверить фразу", "cg:test")],
        [BACK_MENU],
    ]
    await show(target, text, kb(rows))


@router.callback_query(F.data == "cg:menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await cb.answer()
    await _menu(cb)


@router.callback_query(F.data.startswith("cg:t:"))
async def cb_toggle(cb: CallbackQuery) -> None:
    key = cb.data.split(":")[2]
    if key in ("on", "praise"):
        c = await creator.load_cfg()
        await creator.set_cfg(**{key: 0 if c[key] else 1})
    await cb.answer()
    await _menu(cb)


@router.callback_query(F.data.startswith("cg:h:") | F.data.startswith("cg:g:") | F.data.startswith("cg:d:"))
async def cb_steps(cb: CallbackQuery) -> None:
    _, kind, val = cb.data.split(":")
    if kind == "d":
        if val in creator.DELAY_STEPS:
            await creator.set_cfg(delay=val)
        await cb.answer()
        return await _menu(cb)
    v = int(val)
    if kind == "h" and v in creator.HOLD_STEPS:
        await creator.set_cfg(hold_min=v)
    elif kind == "g" and v in creator.GAP_STEPS:
        await creator.set_cfg(gap=v)
    await cb.answer()
    await _menu(cb)


@router.callback_query(F.data == "cg:users")
async def cb_users(cb: CallbackQuery, bot: Bot) -> None:
    await creator.refresh(bot, force=True)
    users = creator.usernames()
    await cb.answer(("Нашёл: " + ", ".join("@" + u for u in users)) if users
                    else "Telegram не отдал юзеры. Напиши боту /start в личку и нажми ещё раз", show_alert=True)
    await _menu(cb)


@router.callback_query(F.data == "cg:name")
async def cb_name(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(GuardEdit.name)
    await cb.answer()
    await show(cb, "✏️ Как тебя зовут для Бакси? Например: Сатпаев\n\n"
                   "По этому имени в любом падеже он понимает, что речь о тебе. Пришли - чтобы взять из .env.",
               kb([[("Отмена", "cg:menu")]]))


@router.message(GuardEdit.name, F.text)
async def on_name(message: Message, state: FSMContext) -> None:
    value = message.text.strip()
    if value != "-" and not (2 <= len(value) <= 40):
        return await message.answer("Нужно имя от 2 до 40 символов. Пришли ещё раз.")
    await creator.set_cfg(name="" if value == "-" else value)
    await state.clear()
    await message.answer("✅ Имя сохранил")
    await _menu(message)


@router.callback_query(F.data == "cg:list")
async def cb_list(cb: CallbackQuery) -> None:
    await cb.answer()
    hunted = creator.offenders()
    if not hunted:
        return await show(cb, "🎯 Сейчас под прицелом никого", kb([[BACK, BACK_MENU]]))
    lines, rows = ["🎯 <b>Под прицелом</b>\n"], []
    for chat_id, user_id, left in sorted(hunted, key=lambda x: -x[2])[:12]:
        chat = await db.get_chat(chat_id)
        user = await db.get_user(chat_id, user_id)
        who = user["name"] if user else str(user_id)
        lines.append(f"{esc(who)} · {esc((chat['title'] if chat else '') or str(chat_id))} · ещё {_left(left)}")
        rows.append([(f"🕊 Отпустить {short(who, 20)}", f"cg:r:{chat_id}:{user_id}")])
    await show(cb, "\n".join(lines), kb(rows + [[BACK, BACK_MENU]]))


@router.callback_query(F.data.startswith("cg:r:"))
async def cb_release(cb: CallbackQuery) -> None:
    _, _, chat_id, user_id = cb.data.split(":")
    creator.release(int(chat_id), int(user_id))
    await cb.answer("Отпустил")
    await cb_list(cb)


@router.callback_query(F.data == "cg:test")
async def cb_test(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(GuardEdit.test)
    await cb.answer()
    await show(cb, "🧪 Пришли фразу, как будто её написали в чате. Скажу, посчитаю ли это оскорблением тебя "
                   "и что отвечу. В чат ничего не уйдёт.", kb([[("Отмена", "cg:menu")]]))


@router.message(GuardEdit.test, F.text)
async def on_test(message: Message, state: FSMContext) -> None:
    from bot import ai
    text = message.text.strip()[:600]
    if not ai.enabled():
        await state.clear()
        return await message.answer("❌ Нет ключа нейросети, проверить не могу", reply_markup=kb([[BACK]]))
    touched = creator.touches(message, text)
    insult = await creator.is_insult(message, "Тестовый", text, False)
    out = [f"Про тебя по словам: <b>{'да' if touched else 'нет'}</b>",
           f"Оскорбление: <b>{'да' if insult else 'нет'}</b>"]
    if not touched:
        out.append("В чате на это даже проверка не запустится: нет имени, юзера или слов создатель, разработчик")
    if insult:
        chats = [c for c in await db.list_chats() if c["approved"]]
        if chats:
            reply = await creator.strike(chats[0], "Тестовый", text)
            out.append(f"\nОтвет:\n<blockquote>{esc(reply) or 'нейросеть не ответила'}</blockquote>")
    await message.answer("\n".join(out), parse_mode="HTML",
                         reply_markup=kb([[("🧪 Ещё фразу", "cg:test"), BACK]]))
    await state.clear()

