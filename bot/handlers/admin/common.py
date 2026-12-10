"""Общее для админки: главное меню, клавиатуры, показ экранов."""

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions, Message

from bot import ai, config, db
from bot.textutil import esc, short

router = Router(name="admin-common")
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


def _button(item: tuple) -> InlineKeyboardButton:
    text, data = item[0], item[1]
    style = item[2] if len(item) > 2 and item[2] in ("primary", "success", "danger") else None
    if data.startswith(("http://", "https://", "tg://")):
        return InlineKeyboardButton(text=text, url=data, style=style)
    return InlineKeyboardButton(text=text, callback_data=data, style=style)


def kb(rows: list[list[tuple]]) -> InlineKeyboardMarkup:
    """[[('текст', 'callback'), ('текст', 'callback', 'success'), ...], ...] → клавиатура.
    Третий элемент: цвет кнопки primary (синяя), success (зелёная), danger (красная)."""
    return InlineKeyboardMarkup(inline_keyboard=[[_button(item) for item in row] for row in rows if row])


BACK_MENU = ("🏠 Главная", "menu")

# «Назад» туда, откуда пришёл: экраны, которые открываются из разных меню, помнят, из какого их открыли
_CAME_FROM: dict[int, dict[str, tuple[str, str]]] = {}


def came_from(user_id: int, back: tuple[str, str], *screens: str) -> None:
    """Меню, где есть кнопки на общие экраны, записывает себя как «назад» для этих экранов."""
    _CAME_FROM.setdefault(user_id, {}).update({s: back for s in screens})


def back_for(user_id: int, screen: str, default: tuple[str, str]) -> tuple[str, str]:
    return _CAME_FROM.get(user_id, {}).get(screen, default)


async def show(target: Message | CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    """Callback: правим текущее сообщение. Не получается (это стикер, фото): шлём новое."""
    if isinstance(target, CallbackQuery):
        try:
            await target.message.edit_text(text, parse_mode="HTML", reply_markup=markup,
                                           link_preview_options=NO_PREVIEW)
        except Exception as exc:
            if "message is not modified" not in str(exc):
                await target.message.answer(text, parse_mode="HTML", reply_markup=markup,
                                            link_preview_options=NO_PREVIEW)
        try:
            await target.answer()
        except Exception:
            pass  # на кнопку уже ответили раньше
    else:
        await target.answer(text, parse_mode="HTML", reply_markup=markup, link_preview_options=NO_PREVIEW)


def onoff(v) -> str:
    return "✅" if v else "❌"


def pct(v: float) -> str:
    return f"{round(v * 100)}%"


MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
          "ноябрь", "декабрь"]


def month_start() -> float:
    from datetime import datetime
    now = datetime.now(config.TZ)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()


async def month_money() -> dict:
    """Деньги за текущий месяц: аренда, свой бот, реклама (USDT) и звёзды."""
    out = {"rent": 0.0, "wl": 0.0, "ads": 0.0, "rent_n": 0, "ads_n": 0}
    for o in await db.paid_orders(month_start()):
        key = o["kind"] if o["kind"] in ("rent", "wl") else "ads"
        out[key] += o["price"]
        if key in ("rent", "ads"):
            out[key + "_n"] += 1
    out["stars"] = await db.stars_total(month_start())
    return out


async def waiting() -> dict:
    return {"apps": len(await db.pending_chats()), "support": await db.support_new_count(),
            "orders": len(await db.orders_by_status("moderation"))}


def _money(v: float) -> str:
    return f"{v:g}$"


async def menu_text() -> str:
    """Главная: сводка в цифрах и что ждёт ответа."""
    from datetime import datetime
    reach = await db.reach()
    money = await month_money()
    w = await waiting()
    month = MONTHS[datetime.now(config.TZ).month - 1].capitalize()
    lines = ["🕷 <b>Панель владельца</b>", "",
             f"💬 {reach['chats']} чат. · 👥 {await db.people_count()} чел. · 📨 {reach['dm']} в личке"]
    if ai.enabled():
        lines.append(f"🤖 ИИ сегодня: <b>${await db.spent_today():.2f}</b> из ${config.DAILY_LIMIT_USD:.2f}")
    else:
        lines.append("🤖 ИИ <b>выключен</b>: нет AI_API_KEY в .env")
    lines.append(f"💰 {month}: {_money(money['rent'])} аренда · {_money(money['ads'])} реклама"
                 + (f" · {_money(money['wl'])} свой бот" if money["wl"] else "") + f" · ⭐{money['stars']}")
    if config.IS_MAIN:
        from bot.services import license
        clients = license.clients()
        if clients:
            lines.append(f"💼 Клиентов: <b>{len(clients)}</b>")
    parts = []
    if w["apps"]:
        parts.append(f"{w['apps']} заявк{'а' if w['apps'] == 1 else 'и'}")
    if w["support"]:
        parts.append(f"{w['support']} обращ.")
    if w["orders"]:
        parts.append(f"{w['orders']} заказ на проверке")
    lines += ["", "🔔 <b>Ждут тебя:</b> " + " · ".join(parts) if parts else "✅ Сейчас ничего не ждёт ответа"]
    return "\n".join(lines)


async def menu_kb() -> InlineKeyboardMarkup:
    w = await waiting()
    return kb([
        [(f"🔔 Заявки · {w['apps']}" if w["apps"] else "🔔 Заявки", "ap:list", "success" if w["apps"] else None),
         (f"🆘 Поддержка · {w['support']}" if w["support"] else "🆘 Поддержка", "su:list",
          "primary" if w["support"] else None)],
        [("💬 Чаты", "ch:list"), ("👥 Люди", "ppl:menu")],
        [("💰 Деньги", "sec:money"),
         (f"📣 Реклама · {w['orders']}" if w["orders"] else "📣 Реклама", "sec:ads", "danger" if w["orders"] else None)],
        [("🧠 ИИ и голос", "aiv:menu"), ("🗂 Фразы, стикеры", "ph:menu")],
        [("🤖 ИИ и расход", "spend"), ("⚙️ Настройки", "cfg:menu")],
        ([("💼 Клиенты", "cl:list", "success")] if config.IS_MAIN and not config.LITE else [])
        + [("👮 Модерация", "ma:menu")],
        [("🛡 Моя защита", "cg:menu")] if config.CREATOR_IDS else [],
    ])


SECTIONS = {
    "ads": ("📣 <b>Реклама</b>\n\n🧾 Заказы рекламы от людей · 🛍 форматы и цены\n📢 Рассылка по чатам или в личку · "
            "🗓 свои автопосты по расписанию\n💡 Подсказки Бакси в чатах · 💳 приём оплаты USDT", [
        [("🧾 Заказы", "or:list", "primary"), ("🛍 Цены", "pr:list")],
        [("📢 Рассылка", "bc:new", "success"), ("🗓 Автопосты", "ad:list")],
        [("💡 Подсказки", "tip:list"), ("💳 USDT", "pay:info")],
    ]),
    "money": ("", [
        [("🧾 Заказы", "or:list"), ("📅 Аренды", "rent:list")],
        [("⭐ Донаты", "dn:top"), ("👛 Кошельки", "pay:info")],
        [("🛒 Товары за звёзды", "sh:menu"), ("🧾 Платежи и возвраты", "sh:pay")],
        [] if config.LITE else [("💵 Деньги и Жизнь: выдать, тесты", "eca:menu", "success")],
    ]),
    "look": ("🎨 <b>Оформление</b>\n\nТо, что люди видят в личке, тексты бота в чатах, премиум-эмодзи и фразы.", [
        [("📄 Меню и экраны лички", "se:list", "primary"), ("✏️ Тексты бота в чатах", "cfg:tx")],
        [("😎 Премиум-эмодзи", "cfg:emoji"), ("🗯 Фразы и стикеры", "ph:menu")],
        [("⬅️ Настройки", "cfg:menu")],
    ]),
}


async def money_text() -> str:
    from datetime import datetime
    m = await month_money()
    awaiting = await db.orders_by_status("awaiting")
    month = MONTHS[datetime.now(config.TZ).month - 1]
    lines = [f"💰 <b>Деньги · {month}</b>", "",
             f"📅 Аренда: {m['rent_n']} · <b>{_money(m['rent'])}</b>",
             f"📣 Реклама: {m['ads_n']} заказ. · <b>{_money(m['ads'])}</b>",
             f"💼 Свой бот: <b>{_money(m['wl'])}</b>",
             f"⭐ Звёзды: <b>{m['stars']} ⭐</b>"]
    if awaiting:
        lines += ["", f"⏳ Ждут оплаты: {len(awaiting)} заказ. на {_money(sum(o['price'] for o in awaiting))}"]
    return "\n".join(lines)


@router.callback_query(lambda c: c.data and c.data.startswith("sec:"))
async def cb_section(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    key = cb.data[4:]
    text, rows = SECTIONS.get(key, SECTIONS["ads"])
    if key == "look":
        came_from(cb.from_user.id, ("⬅️ Оформление", "sec:look"), "ph")
    if key == "money":
        came_from(cb.from_user.id, ("⬅️ Деньги", "sec:money"), "eca")
    if key == "money":
        text = await money_text()
    await show(cb, text, kb(rows + [[BACK_MENU]]))


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    await state.clear()
    came_from(message.from_user.id, BACK_MENU, "spend", "ph")
    await show(message, await menu_text(), await menu_kb())


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await show(message, "Отменил.\n\n" + await menu_text(), await menu_kb())


@router.callback_query(lambda c: c.data == "menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    came_from(cb.from_user.id, BACK_MENU, "spend", "ph")
    await show(cb, await menu_text(), await menu_kb())


@router.callback_query(lambda c: c.data == "ap:list")
async def cb_pending(cb: CallbackQuery) -> None:
    chats = await db.pending_chats()
    rows = [[(f"⏳ {c['title'][:40] or c['chat_id']}", f"ch:o:{c['chat_id']}")] for c in chats]
    text = ("⏳ <b>Заявки на подключение</b>\n\nЭти чаты добавили бота, он ждёт твоего решения." if chats
            else "⏳ <b>Заявок нет</b>\n\nКогда кто-то добавит бота в чат, заявка появится здесь и придёт тебе в личку.")
    await show(cb, text, kb(rows + [[BACK_MENU]]))


@router.callback_query(lambda c: c.data == "rent:list")
async def cb_rents(cb: CallbackQuery) -> None:
    import time
    from bot.services.approval import until_text
    chats = sorted([c for c in await db.list_chats() if c["rent_until"]], key=lambda c: c["rent_until"])
    lines, rows = [], []
    for c in chats:
        soon = c["rent_until"] - time.time() < 3 * 86400
        kind = "пробный" if c["trial"] else "аренда"
        lines.append(f"{'🟡' if soon else '🟢'} {esc(c['title'][:30])} · {kind} до {until_text(c['rent_until'])}"
                     + (", <i>скоро конец</i>" if soon else ""))
        row = [(c["title"][:24] or str(c["chat_id"]), f"ch:o:{c['chat_id']}")]
        if soon and c["added_by"]:
            row.append(("🔔 напомнить", f"rent:rm:{c['chat_id']}", "primary"))
        rows.append(row)
    text = ("📅 <b>Аренды</b>\n\n" + "\n".join(lines)) if chats else \
        "📅 <b>Аренд пока нет</b>\n\nВключить аренду: Чаты → чат → Доступ и аренда."
    await show(cb, text, kb(rows + [[("⬅️ Деньги", "sec:money"), BACK_MENU]]))


@router.callback_query(lambda c: c.data and c.data.startswith("rent:rm:"))
async def cb_rent_remind(cb: CallbackQuery) -> None:
    from bot.services.approval import until_text
    chat = await db.get_chat(int(cb.data.split(":")[2]))
    if not chat or not chat["added_by"]:
        return await cb.answer("Не знаю, кому напомнить")
    kind = "Пробный период" if chat["trial"] else "Аренда бота"
    try:
        await cb.bot.send_message(
            chat["added_by"], f"📅 {kind} в чате <b>{esc(chat['title'])}</b> заканчивается "
                              f"{until_text(chat['rent_until'])}. Чтобы бот остался, продли аренду 👇",
            parse_mode="HTML", reply_markup=kb([[("💳 Продлить аренду", f"rt:{chat['chat_id']}", "success")]]))
        await cb.answer("🔔 Напомнил", show_alert=True)
    except Exception:
        await cb.answer("Не дошло: человек не запускал бота в личке. Напиши ему напрямую.", show_alert=True)


@router.callback_query(lambda c: c.data == "dn:top")
async def cb_donors(cb: CallbackQuery) -> None:
    from bot.handlers.stars import donors_text
    await show(cb, await donors_text(), kb([[("⬅️ Деньги", "sec:money"), BACK_MENU]]))


@router.callback_query(lambda c: c.data == "pay:info")
async def cb_pay_info(cb: CallbackQuery) -> None:
    def state(value: str) -> str:
        return f"✅ <code>{value[:6]}…{value[-4:]}</code>" if value else "❌ не указан"
    text = ("💳 <b>Приём оплаты рекламы в USDT</b>\n\n"
            f"💎 Сеть TON: {state(config.PAY_TON_ADDRESS)}\n"
            f"🔺 Сеть TRC20: {state(config.PAY_TRON_ADDRESS)}\n"
            f"Ключ toncenter: {'✅' if config.TONCENTER_API_KEY else 'нет, работает и без него'}\n"
            f"Ключ TronGrid: {'✅' if config.TRONGRID_API_KEY else 'нет, работает и без него'}\n\n"
            "Поменять адреса: на сервере <code>nano /opt/baxi-guard/.env</code>, строки PAY_TON_ADDRESS и "
            "PAY_TRON_ADDRESS, потом <code>systemctl restart baxi-guard</code>.\n\n"
            "Если адресов нет, после одобрения заказчик пишет в поддержку, а ты жмёшь Оплачено напрямую.")
    await show(cb, text, kb([[("⬅️ Реклама", "sec:ads"), BACK_MENU]]))


@router.callback_query(lambda c: c.data == "spend")
async def cb_spend(cb: CallbackQuery) -> None:
    rows = await db.spend_report(30)
    lines = [f"{r['day']}: ${r['usd']:.3f} · {r['requests']} запр." for r in rows[:7]]
    month = sum(r["usd"] for r in rows)
    today = rows[0] if rows and rows[0]["day"] == db.today() else None
    left = config.DAILY_LIMIT_USD - (today["usd"] if today else 0)
    peak = "сейчас час пика, всё ×2" if ai.is_peak() else "сейчас обычные цены"
    text = ("🤖 <b>ИИ и расход</b>\n\n"
            + (f"Модель: <code>{config.AI_MODEL}</code>\n" if config.IS_MAIN else "")
            + f"Лимит в сутки на все чаты: <b>${config.DAILY_LIMIT_USD:.2f}</b>, "
              f"до ${config.DAILY_LIMIT_USD * 30:.0f} в месяц\n"
            f"Сегодня осталось: <b>${max(0, left):.3f}</b>\n"
            f"За 30 дней: <b>${month:.3f}</b>\n\n"
            + ("\n".join(lines) if lines else "Пока ни одного запроса.")
            + f"\n\n💡 Считаю как в счёте сервиса: вход ${config.PRICE_IN:g}, из кэша ${config.PRICE_CACHE:g}, "
              f"ответ ${config.PRICE_OUT:g} за 1 млн токенов, в часы пика ×{config.PRICE_PEAK_X:g} ({peak}). "
              "Точная сумма: platform.deepseek.com → Usage.\n\n"
            "Когда лимит на сегодня кончается, бот до полуночи отвечает фразами из базы.\n\n"
            "<b>Изменить лимит в сутки:</b>")
    steps = [0.1, 0.15, 0.2, 0.3, 0.5, 1]
    row = [((f"✓ ${v:g}" if abs(v - config.DAILY_LIMIT_USD) < 1e-9 else f"${v:g}"), f"lim:{v}") for v in steps]
    uid = cb.from_user.id
    back = back_for(uid, "spend", BACK_MENU)
    came_from(uid, ("⬅️ Расход", "spend"), "vspend", "cap")
    await show(cb, text, kb([[("⏰ По часам", "spend:hour"), ("💬 По чатам", "spend:chat_id"), ("🧩 На что", "spend:kind")],
                             [("🎙 Голос: расход", "vspend:1"), ("🧠 ИИ и голос", "aiv:menu")],
                             [("🎚 Частота и доля ИИ для всех чатов", "cfg:cap")],
                             row[:3], row[3:], [("✏️ Своя сумма", "lim:own")],
                             [back] if back == BACK_MENU else [back, BACK_MENU]]))



@router.callback_query(lambda c: c.data.startswith("spend:"))
async def cb_spend_split(cb: CallbackQuery) -> None:
    """Расход за сегодня: по часам, по чатам или по видам запросов."""
    by = cb.data.split(":", 1)[1]
    rows = await db.ai_breakdown(db.today(), by)
    total = sum(r["usd"] for r in rows) or 1e-9
    titles = {"hour": "⏰ По часам", "chat_id": "💬 По чатам", "kind": "🧩 На что уходит"}
    lines = []
    chats = {c["chat_id"]: c["title"] for c in await db.list_chats(active_only=False)} if by == "chat_id" else {}
    for r in rows:
        if by == "hour":
            name = f"{r['k']:02d}:00"
        elif by == "chat_id":
            name = esc(short(chats.get(r["k"]) or ("без чата" if not r["k"] else str(r["k"])), 28))
        else:
            name = ai.KINDS.get(r["k"], r["k"])
        bar = "▰" * max(1, round(8 * r["usd"] / total)) if r["usd"] else "▱"
        lines.append(f"{name}: <b>${r['usd']:.4f}</b> · {r['requests']} запр. {bar}")
    text = (f"🤖 <b>{titles.get(by, by)}, сегодня</b>\n\n" + ("\n".join(lines) if lines else "Сегодня запросов пока нет.")
            + f"\n\nВсего: <b>${sum(r['usd'] for r in rows):.4f}</b> · {sum(r['requests'] for r in rows)} запр.")
    await show(cb, text, kb([[("⏰ По часам", "spend:hour"), ("💬 По чатам", "spend:chat_id"), ("🧩 На что", "spend:kind")],
                             [("⬅️ Расход", "spend"), BACK_MENU]]))


@router.callback_query(lambda c: c.data.startswith("vspend:"))
async def cb_voice_spend(cb: CallbackQuery) -> None:
    """🎙 Голос отдельно от текста: распознавание и озвучка, в тенге и долларах, за сегодня или 30 дней."""
    from bot.services import voice
    days = int(cb.data.split(":")[1])
    data = await voice.spend(days)
    (tn, tk), (sn, sk) = data["tts"], data["stt"]
    en, ek = data.get("tts_el", (0, 0.0))
    total = tk + sk + ek
    chats = {c["chat_id"]: c["title"] for c in await db.list_chats(active_only=False)}
    usd = config.KZT_PER_USD
    lines = [f"• {esc(short(chats.get(cid) or str(cid), 28))}: <b>{k:.0f} ₸</b> · {n} запр." for cid, k, n in data["chats"]]
    period = "сегодня" if days == 1 else f"за {days} дней"
    el_name = ""
    if await voice.engine() == "eleven":
        el_vid, _ = await voice.eleven_current()
        el_name = next((v["name"] for v in await voice.eleven_voices() if v["id"] == el_vid), "голос не выбран")
    credits = ""
    if config.ELEVENLABS_API_KEY:
        cr = await voice.eleven_credits()
        if cr and cr["limit"]:
            from datetime import datetime
            left = max(0, cr["limit"] - cr["used"])
            reset = datetime.fromtimestamp(cr["reset"], config.TZ).strftime("%d.%m") if cr["reset"] else "?"
            credits = (f"💳 <b>ElevenLabs, весь аккаунт</b>: потрачено {cr['used']:,} из {cr['limit']:,} кредитов, "
                       f"осталось <b>{left:,}</b> ({left * 100 // cr['limit']}%), обновятся {reset}. "
                       f"Хватит примерно на {left // 120:,} коротких голосовых\n\n").replace(",", " ")
        else:
            credits = ("💳 ElevenLabs: остаток не получил. Проверь, что у ключа есть право User: read "
                       "(elevenlabs.io → API Keys), или смотри на сайте: профиль → Subscription\n\n")
    text = (f"🎙 <b>Голос, {period}</b>\n{credits}"
            + (f"Озвучивает: ElevenLabs, {esc(el_name)}" if el_name else
               f"Озвучивает: Яндекс, <code>{esc(config.VOICE_NAME)}</code>"
               + ("" if voice.available() else " · ключа нет: YANDEX_API_KEY в .env")) + "\n\n"
            f"🗣 Озвучка ElevenLabs: <b>{ek:.0f} ₸</b> (${ek / usd:.3f}) · {en} шт.\n"
            f"🗣 Озвучка Яндекс: <b>{tk:.0f} ₸</b> (${tk / usd:.3f}) · {tn} шт.\n"
            f"👂 Распознавание голосовых: <b>{sk:.0f} ₸</b> (${sk / usd:.3f}) · {sn} шт.\n"
            f"Всего: <b>{total:.0f} ₸</b> (${total / usd:.3f})\n\n"
            + ("<b>По чатам:</b>\n" + "\n".join(lines) if lines else "Голосовых пока не было.")
            + "\n\n💡 Яндекс: озвучка ≈1 ₸ за 250 символов, распознавание ≈1 ₸ за 15 секунд. "
              "Точная сумма и остаток гранта: консоль Yandex Cloud → Биллинг. Включить голос в чате: "
              "Чаты → чат → 🎙 Голос.")
    await show(cb, text, kb([[("Сегодня", "vspend:1"), ("30 дней", "vspend:30")],
                             [back_for(cb.from_user.id, "vspend", ("⬅️ Расход", "spend")), BACK_MENU]]))


# ---------- 🧪 проверки: ИИ, озвучка, распознавание ----------

class VoiceCheck(StatesGroup):
    wait = State()


CHECK_BACK = [("⬅️ Проверки", "chk:menu")]


@router.callback_query(lambda c: c.data == "aiv:menu")
async def cb_ai_voice(cb: CallbackQuery, state: FSMContext) -> None:
    """🧠 ИИ и голос: проверить, что нейросеть и голос работают, выбрать голос Бакси. Расход отдельно."""
    from bot.services import voice
    await state.clear()
    came_from(cb.from_user.id, ("⬅️ ИИ и голос", "aiv:menu"), "spend", "vspend", "cap")
    cur = await voice.settings()
    eng = await voice.engine()
    ai_line = (f"✅ работает, модель <code>{esc(config.AI_MODEL)}</code>" if config.IS_MAIN else "✅ работает") \
        if ai.enabled() else "❌ нет ключа AI_API_KEY в .env"
    if eng == "eleven":
        vid, model = await voice.eleven_current()
        name = next((v["name"] for v in await voice.eleven_voices() if v["id"] == vid), "голос не выбран")
        kind, _ = await voice.manner()
        voice_line = (f"✅ ElevenLabs · {esc(name)} · 🎭 {await voice.manner_name(kind)} · "
                      f"{'v4 Turbo' if model.endswith('turbo') else 'v4'}, запасной: Яндекс")
    else:
        voice_line = (f"✅ Яндекс, голос <code>{esc(cur['voice'])}</code> · {esc(cur['role'] or 'обычный')} · "
                      f"скорость {esc(cur['speed'])}" if voice.available() else "❌ нет ключей в .env")
    extra = ""
    if not config.LITE:
        from bot.services import openrouter as orr
        from bot.services import websearch as ws
        oc, spent = await orr.settings(), await orr.month_spent()
        on = lambda v: "✅" if v else "❌"   # noqa: E731
        extra = (f"👁 Зрение: {on(oc['vision_on'] and orr.available())} · 🎨 Рисование: "
                 f"{on(oc['draw_on'] and orr.available())} · за месяц ${spent.get('vision', 0) + spent.get('draw', 0):.2f}"
                 f" из ${float(oc['month_cap']):g}\n🌐 Поиск: {on((await ws.settings())['on'])} · {ws.source_name()}\n")
    rows = [[("🎛 Голоса", "ev:list"), ("🗣 Ударения", "say:list")]]
    if not config.LITE:
        rows += [[("👁 Зрение", "vis:menu"), ("🎨 Рисование", "drw:menu")],
                 [("🌐 Поиск", "ws:menu"), ("🤝 Боты-друзья", "fb:menu")]]
    else:
        rows += [[("🤝 Боты-друзья", "fb:menu")]]
    rows += [[(f"⏳ Пауза: {await _delay_label()}", "dl:menu"), ("🧪 Проверки", "chk:menu")],
             [("🤖 Расход ИИ", "spend"), ("🎙 Расход голоса", "vspend:1")],
             [("🎚 Частота и доля ИИ для всех чатов", "cfg:cap")],
             [BACK_MENU]]
    await show(cb, "🧠 <b>ИИ и голос</b>\n\n"
                   f"🤖 Нейросеть: {ai_line}\n🎙 Голос: {voice_line}\n{extra}\n"
                   "Голос включается в каждом чате отдельно: 💬 Чаты → чат → 🎙 Голос.", kb(rows))


# ---------- 👁 зрение и 🎨 рисование (OpenRouter) ----------

class OrEdit(StatesGroup):
    model = State()
    photo = State()
    draw = State()


def _or_key_line() -> str:
    from bot.services import openrouter as orr
    return "✅ есть" if orr.available() else "❌ нет: добавь OPENROUTER_API_KEY в .env и перезапусти бота"


async def _or_spend_line() -> str:
    from bot.services import openrouter as orr
    cfg, m = await orr.settings(), await orr.month_spent()
    total = m.get("vision", 0) + m.get("draw", 0)
    return (f"💸 За месяц на зрение и рисование: <b>${total:.2f}</b> из ${float(cfg['month_cap']):g} "
            f"(👁 ${m.get('vision', 0):.2f} · {m.get('vision_n', 0)} фото, 🎨 ${m.get('draw', 0):.2f} · "
            f"{m.get('draw_n', 0)} картинок). Дойдёт до потолка, и обе фишки отдыхают до следующего месяца.")


async def _vision_screen(target) -> None:
    from bot.services import openrouter as orr
    cfg = await orr.settings()
    today = sum((await orr.day_usage()).get("vision", {}).values())
    await show(target, "👁 <b>Зрение</b>\n\n"
                       "Бакси понимает фото, мемы, скриншоты и текст на картинках. Смотрит всегда, если его позвали "
                       "подписью к фото или реплаем на фото. Сам комментирует только одиночные обычные фото, с "
                       "шансом из настроек чата (по умолчанию 1 из 5). Альбомы, пачки фото и скриншоты сам не "
                       "трогает. Только в платных чатах.\n\n"
                       f"Ключ OpenRouter: {_or_key_line()}\n"
                       f"Модель: <code>{esc(cfg['vision_model'])}</code>\n"
                       f"Сегодня: {today} фото · лимит {cfg['vision_day']} на чат в день\n\n" + await _or_spend_line(),
               kb([[(f"{'✅' if cfg['vision_on'] else '❌'} Зрение", "vis:on"),
                    (f"📷 На чат: {cfg['vision_day']}", "vis:c:vision_day")],
                   [(f"💰 Потолок: ${float(cfg['month_cap']):g}", "vis:c:month_cap"), ("🧪 Проверить", "vis:test")],
                   [("🔧 Модель", "vis:model"), ("⬅️ ИИ и голос", "aiv:menu")]]))


async def _draw_screen(target) -> None:
    from bot.services import openrouter as orr
    cfg = await orr.settings()
    today = sum((await orr.day_usage()).get("draw", {}).values())
    await show(target, "🎨 <b>Рисование</b>\n\n"
                       "«Бакси, нарисуй ...» или /draw ... в платных чатах, где в фишках включено Рисование. Бакси "
                       "сам переводит просьбу для модели и не рисует 18+, кровь и известных людей.\n\n"
                       f"Ключ OpenRouter: {_or_key_line()}\n"
                       f"Модель: <code>{esc(cfg['draw_model'])}</code>\n"
                       f"Сегодня: {today} картинок · лимит {cfg['draw_day']} на чат в день\n\n" + await _or_spend_line(),
               kb([[(f"{'✅' if cfg['draw_on'] else '❌'} Рисование", "drw:on"),
                    (f"🖼 На чат: {cfg['draw_day']}", "drw:c:draw_day")],
                   [(f"💰 Потолок: ${float(cfg['month_cap']):g}", "drw:c:month_cap"), ("🧪 Нарисовать тест", "drw:test")],
                   [("🔧 Модель", "drw:model"), ("⬅️ ИИ и голос", "aiv:menu")]]))


@router.callback_query(lambda c: c.data in ("vis:menu", "drw:menu", "vis:on", "drw:on")
                       or c.data.startswith(("vis:c:", "drw:c:")))
async def cb_or(cb: CallbackQuery, state: FSMContext) -> None:
    from bot.services import openrouter as orr
    await state.clear()
    cfg = await orr.settings()
    side = cb.data.split(":")[0]
    if cb.data == "vis:on":
        await orr.save(vision_on=0 if cfg["vision_on"] else 1)
    elif cb.data == "drw:on":
        await orr.save(draw_on=0 if cfg["draw_on"] else 1)
    elif ":c:" in cb.data:
        field = cb.data.split(":c:")[1]
        steps = orr.STEPS.get(field)
        if steps:
            cur = float(cfg[field])
            nxt = next((v for v in steps if v > cur), steps[0])
            await orr.save(**{field: nxt})
    await cb.answer()
    await (_vision_screen(cb) if side == "vis" else _draw_screen(cb))


@router.callback_query(lambda c: c.data in ("vis:model", "drw:model"))
async def cb_or_model(cb: CallbackQuery, state: FSMContext) -> None:
    from bot.services import openrouter as orr
    side = cb.data.split(":")[0]
    await state.set_state(OrEdit.model)
    await state.update_data(side=side)
    cur = (await orr.settings())["vision_model" if side == "vis" else "draw_model"]
    await cb.answer()
    await show(cb, "🔧 <b>Модель</b>\n\nСейчас: <code>" + esc(cur) + "</code>\n\nПришли id модели с openrouter.ai, "
                   "например <code>" + esc(orr.DEFAULTS["vision_model" if side == "vis" else "draw_model"]) + "</code>. "
                   "Для зрения нужна модель, которая принимает картинки, для рисования та, что их выдаёт.",
               kb([[("↩️ По умолчанию", f"{side}:mdef"), ("Отмена", f"{side}:menu")]]))


@router.callback_query(lambda c: c.data in ("vis:mdef", "drw:mdef"))
async def cb_or_model_default(cb: CallbackQuery, state: FSMContext) -> None:
    from bot.services import openrouter as orr
    await state.clear()
    field = "vision_model" if cb.data.startswith("vis") else "draw_model"
    await orr.save(**{field: orr.DEFAULTS[field]})
    await cb.answer("Вернул модель по умолчанию")
    await (_vision_screen(cb) if field == "vision_model" else _draw_screen(cb))


@router.message(OrEdit.model, F.text)
async def on_or_model(message: Message, state: FSMContext) -> None:
    import re as _re

    from bot.services import openrouter as orr
    side = (await state.get_data()).get("side", "vis")
    mid = (message.text or "").strip().split("openrouter.ai/")[-1].strip("/")
    if not _re.fullmatch(r"[\w.\-]+/[\w.:\-]+", mid):
        return await message.answer("Не похоже на id модели: нужно вида автор/модель, например "
                                    + orr.DEFAULTS["vision_model" if side == "vis" else "draw_model"])
    await orr.save(**{"vision_model" if side == "vis" else "draw_model": mid})
    await state.clear()
    await message.answer(f"✅ Модель <code>{esc(mid)}</code>. Проверь кнопкой 🧪.", parse_mode="HTML",
                         reply_markup=kb([[("⬅️ Назад", f"{side}:menu")]]))


@router.callback_query(lambda c: c.data == "vis:test")
async def cb_vision_test(cb: CallbackQuery, state: FSMContext) -> None:
    from bot.services import openrouter as orr
    if not orr.available():
        return await cb.answer("Нет ключа OPENROUTER_API_KEY в .env", show_alert=True)
    await state.set_state(OrEdit.photo)
    await cb.answer()
    await show(cb, "🧪 Пришли сюда любое фото, мем или скриншот, можно с вопросом в подписи. Покажу, что Бакси на "
                   "нём видит.", kb([[("Отмена", "vis:menu")]]))


@router.message(OrEdit.photo, F.photo)
async def on_vision_test(message: Message, bot: Bot, state: FSMContext) -> None:
    from bot.services import openrouter as orr
    from bot.services import vision
    await state.clear()
    await bot.send_chat_action(message.chat.id, "typing")
    desc = await vision.look(bot, [vision.best_size(message.photo).file_id], message.caption or "")
    text = (f"👁 <b>Бакси видит:</b>\n{esc(desc)}" if desc
            else f"👁 Не вышло ❌\n{esc(orr.LAST_ERROR or 'модель ничего не ответила')}")
    await message.answer(text, parse_mode="HTML", reply_markup=kb([[("🧪 Ещё фото", "vis:test"), ("⬅️ Зрение", "vis:menu")]]))


@router.callback_query(lambda c: c.data == "drw:test")
async def cb_draw_test(cb: CallbackQuery, state: FSMContext) -> None:
    from bot.services import openrouter as orr
    if not orr.available():
        return await cb.answer("Нет ключа OPENROUTER_API_KEY в .env", show_alert=True)
    await state.set_state(OrEdit.draw)
    await cb.answer()
    await show(cb, "🧪 Напиши, что нарисовать, например: кот в костюме на яхте", kb([[("Отмена", "drw:menu")]]))


@router.message(OrEdit.draw, F.text)
async def on_draw_test(message: Message, bot: Bot, state: FSMContext) -> None:
    from aiogram.types import BufferedInputFile

    from bot.services import draw
    from bot.services import openrouter as orr
    await state.clear()
    await bot.send_chat_action(message.chat.id, "upload_photo")
    prompt, reason = await draw.make_prompt(message.text or "")
    if not prompt:
        return await message.answer(f"🎨 {esc(reason or 'нейросеть не придумала промпт')}",
                                    reply_markup=kb([[("🧪 Ещё", "drw:test"), ("⬅️ Рисование", "drw:menu")]]))
    img, cost = await draw.render(prompt)
    if not img:
        why = draw.MODERATED if draw.moderated() else esc(orr.LAST_ERROR or "модель не прислала картинку")
        return await message.answer(f"🎨 Не вышло ❌\n{why}\n\nЗапрос для модели: <code>{esc(prompt[:300])}</code>",
                                    parse_mode="HTML",
                                    reply_markup=kb([[("🧪 Ещё", "drw:test"), ("⬅️ Рисование", "drw:menu")]]))
    await orr.count("draw", 0, cost)
    await message.answer_photo(BufferedInputFile(img, "test.png"),
                               caption=f"🎨 {esc((message.text or '')[:150])}",
                               parse_mode="HTML", reply_markup=kb([[("🧪 Ещё", "drw:test"), ("⬅️ Рисование", "drw:menu")]]))


async def _search_screen(target) -> None:
    from bot.services import websearch as ws
    cfg, u, month = await ws.settings(), await ws.usage(), await ws.month_total()
    today = u.get("total", 0)
    fold = await ws.folder()
    if ws.PROVIDER == "yandex":
        key = "Яндекс · ключ " + ("✅" if ws.available() else "❌ нет, нажми 🔑 Ключ") + (
            f" · каталог <code>{esc(fold)}</code>" if fold else " · каталог не указан")
    else:
        key = ws.source_name() + ("" if config.SERPER_API_KEY else " · выдача Google: SERPER_API_KEY в .env")
    money = (lambda n: f" · ≈{n * ws.PRICE:.0f} ₸") if ws.PRICE else (lambda n: "")   # noqa: E731
    on = lambda v: "✅" if v else "❌"   # noqa: E731
    await show(target, "🌐 <b>Поиск в интернете</b>\n\n"
                       f"Поиск: {'✅ включён во всех чатах' if cfg['on'] else '❌ выключен'}\n"
                       f"Источник: {key}\n"
                       f"Сегодня: {today} из {cfg['bot_day']}{money(today)}\n"
                       f"За месяц: {month}{money(month)}\n"
                       f"Лимиты в день: человек {cfg['user_day']} · чат {cfg['chat_day']} · бот {cfg['bot_day']}\n"
                       f"🔔 Уведомлять о каждом поиске: {on(cfg['notify'])}\n\n"
                       "Бот ищет, только когда к нему обратились с вопросом про свежие события: новости, спорт, "
                       "цены, кто победил. Повтор того же вопроса 3 часа бесплатно. Лимит кончился: отвечает "
                       "без поиска. Нажми на лимит, чтобы поменять.",
               kb([[(f"{on(cfg['on'])} Поиск", "ws:on"), (f"🔔 Уведомления: {on(cfg['notify'])}", "ws:nt")],
                   [(f"👤 Человек: {cfg['user_day']}", "ws:c:user_day"), (f"💬 Чат: {cfg['chat_day']}", "ws:c:chat_day")],
                   [(f"🤖 Бот: {cfg['bot_day']}", "ws:c:bot_day"), ("🧪 Проверить", "ws:test")],
                   ([("🔑 Ключ", "ws:key")] if ws.PROVIDER == "yandex" else []) + [("⬅️ ИИ и голос", "aiv:menu")]]))


class SearchKey(StatesGroup):
    file = State()
    folder = State()


@router.callback_query(lambda c: c.data == "ws:key")
async def cb_search_key(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SearchKey.file)
    await cb.answer()
    await show(cb, "🔑 <b>Ключ для поиска</b>\n\n"
                   "В консоли Яндекса: сервисный аккаунт → Создать новый ключ → <b>Создать авторизованный ключ</b> "
                   "→ Создать → Скачать файл. Пришли этот файл (.json) сюда документом.\n\n"
                   "Я сохраню его только на сервере, а твоё сообщение с файлом сразу удалю.",
               kb([[("Отмена", "ws:menu")]]))


@router.message(SearchKey.file, F.document)
async def on_search_key_file(message: Message, bot: Bot, state: FSMContext) -> None:
    from io import BytesIO

    from bot.services import websearch as ws
    doc = message.document
    if doc.file_size and doc.file_size > 64 * 1024:
        return await message.answer("Это не похоже на ключ: файл слишком большой. Нужен .json авторизованного ключа.")
    buf = BytesIO()
    await bot.download(doc, destination=buf)
    try:
        await message.delete()
    except Exception:
        pass
    data = ws.check_key(buf.getvalue())
    if not data:
        return await message.answer("Это не авторизованный ключ. Нужен .json, в котором есть id, service_account_id "
                                    "и private_key. Пришли ещё раз или нажми Отмена.",
                                    reply_markup=kb([[("Отмена", "ws:menu")]]))
    ws.save_key(data)
    if await ws.folder():
        await state.clear()
        return await message.answer("✅ Ключ сохранён на сервере, сообщение с файлом удалил.",
                                    reply_markup=kb([[("🧪 Проверить", "ws:test"), ("⬅️ Поиск", "ws:menu")]]))
    await state.set_state(SearchKey.folder)
    await message.answer("✅ Ключ сохранён, сообщение с файлом удалил.\n\nТеперь пришли ID каталога: это часть "
                         "адреса в консоли после folders/, 20 букв и цифр.", reply_markup=kb([[("Отмена", "ws:menu")]]))


@router.message(SearchKey.folder, F.text)
async def on_search_folder(message: Message, state: FSMContext) -> None:
    import re as _re
    fid = (message.text or "").strip().split("folders/")[-1].split("/")[0].split("?")[0]
    if not _re.fullmatch(r"[a-z0-9]{20}", fid):
        return await message.answer("Не похоже на ID каталога: нужно 20 латинских букв и цифр, например "
                                    "ao7ecr4rfr7a0t123456. Можно прислать весь адрес из консоли.")
    await db.kv_set("search_folder", fid)
    await state.clear()
    await message.answer(f"✅ Каталог <code>{esc(fid)}</code> сохранён.", parse_mode="HTML",
                         reply_markup=kb([[("🧪 Проверить", "ws:test"), ("⬅️ Поиск", "ws:menu")]]))


@router.callback_query(lambda c: c.data == "ws:menu" or c.data in ("ws:on", "ws:nt") or c.data.startswith("ws:c:"))
async def cb_search(cb: CallbackQuery) -> None:
    from bot.services import websearch as ws
    cfg = await ws.settings()
    if cb.data == "ws:on":
        await ws.save(on=0 if cfg["on"] else 1)
    elif cb.data == "ws:nt":
        await ws.save(notify=0 if cfg["notify"] else 1)
    elif cb.data.startswith("ws:c:"):
        field = cb.data[5:]
        steps = ws.STEPS.get(field)
        if steps:
            nxt = next((v for v in steps if v > cfg[field]), steps[0])
            await ws.save(**{field: nxt})
    await cb.answer()
    await _search_screen(cb)


class SearchTest(StatesGroup):
    query = State()


@router.callback_query(lambda c: c.data == "ws:test")
async def cb_search_test(cb: CallbackQuery, state: FSMContext) -> None:
    from bot.services import websearch as ws
    if not await ws.ready():
        return await cb.answer("Нет ключа или каталога: нажми 🔑 Ключ", show_alert=True)
    await state.set_state(SearchTest.query)
    await cb.answer()
    await show(cb, "🧪 Напиши, что загуглить. Любой вопрос, например: цены на квартиры в Алматы",
               kb([[("Отмена", "ws:menu")]]))


@router.message(SearchTest.query, F.text)
async def on_search_test(message: Message, bot: Bot, state: FSMContext) -> None:
    from bot.services import websearch as ws
    await state.clear()
    query = (message.text or "").strip()[:300]
    await bot.send_chat_action(message.chat.id, "typing")
    q, fresh = await ws.plan(query)
    found = await ws.find(q, fresh)
    if found is None:
        text = "🧪 Поиск не ответил ❌\nНа сервере: journalctl -u baxi-guard -n 30 --no-pager | grep -i -E \"tavily|google|поиск\""
    elif not found:
        text = "🧪 Поиск ответил, но ничего не нашёл"
    else:
        await ws._count(0, 0)
        text = ("🧪 Так ответит «Бакси, загугли ...» в чате (источник: " + esc(ws.source_name()) + "):\n\n"
                + await ws.render_card(query, found)
                + f"\n\n<i>Искал: {esc(q)}" + (f" · только свежее: {fresh}" if fresh else "") + "</i>")
    await message.answer(text, parse_mode="HTML", link_preview_options=NO_PREVIEW,
                         reply_markup=kb([[("🧪 Ещё запрос", "ws:test"), ("⬅️ Поиск", "ws:menu")]]))


async def _delay_label() -> str:
    from bot.services import talk
    mode = await talk.delay_mode()
    return {"auto": "как человек", "0-0": "нет"}.get(mode, f"{mode} сек")


@router.callback_query(lambda c: c.data == "dl:menu" or (c.data or "").startswith("dl:s:"))
async def cb_delay(cb: CallbackQuery) -> None:
    """⏳ Пауза перед ответом Бакси во всех чатах."""
    from bot.services import talk
    if cb.data.startswith("dl:s:"):
        await talk.set_delay_mode(cb.data[5:])
    await cb.answer()
    mode = await talk.delay_mode()
    names = {"auto": "🧍 Как человек", "0-0": "⚡ Сразу"}
    opts = [(("✅ " if mode == m else "") + names.get(m, f"⏳ {m} сек"), f"dl:s:{m}") for m in talk.DELAY_STEPS]
    await show(cb, "⏳ <b>Пауза перед ответом</b>\n\n"
                   "Сколько Бакси ждёт, прежде чем отправить ответ. В это время в чате видно, что он печатает "
                   "или записывает голосовое. Действует во всех чатах.\n\n"
                   "🧍 Как человек: от 4 до 7 секунд с момента сообщения, по длине ответа. Если нейросеть думала "
                   "долго, ответ уходит сразу, как готов.\n"
                   "⏳ 1-5 сек и другие: ответ готов, и ещё случайно столько секунд пауза, каждый раз по-разному.\n"
                   "⚡ Сразу: без паузы.\n\n"
                   f"Сейчас: <b>{await _delay_label()}</b>",
               kb([opts[i:i + 2] for i in range(0, len(opts), 2)] + [[("⬅️ ИИ и голос", "aiv:menu"), BACK_MENU]]))


@router.callback_query(lambda c: c.data == "chk:ai")
async def cb_check_ai(cb: CallbackQuery) -> None:
    """Один короткий запрос к нейросети: отвечает ли, за сколько секунд и сколько стоило."""
    import time
    await cb.answer("спрашиваю нейросеть…")
    if not ai.enabled():
        return await show(cb, "🤖 Нейросеть выключена: в .env нет ключа AI_API_KEY.", kb([CHECK_BACK]))
    start = time.time()
    answer = await ai.chat([{"role": "system", "content": "Ты Бакси, живой участник чата: коротко, с юмором, без запятых."},
                            {"role": "user", "content": "Скажи одной фразой как у тебя дела"}],
                           max_tokens=60, kind="reply")
    took = time.time() - start
    if answer:
        text = (f"🤖 <b>Нейросеть работает</b> ✅\n\nМодель: <code>{esc(config.AI_MODEL)}</code>\n"
                f"Ответ за {took:.1f} с:\n<blockquote>{esc(answer)}</blockquote>\nСтоимость такого запроса меньше $0.0001.")
    else:
        why = "лимит на сегодня или пауза" if ai.LAST_FAIL == "limit" else "сервис не ответил или ошибка ключа"
        text = f"🤖 <b>Нейросеть не ответила</b> ❌\nПричина: {why} ({took:.1f} с).\nЛоги: journalctl -u baxi-guard -n 50"
    await show(cb, text, kb([[("🔁 Ещё раз", "chk:ai"), ("⬅️ Проверки", "chk:menu")]]))


@router.callback_query(lambda c: c.data == "chk:menu")
async def cb_check_menu(cb: CallbackQuery, state: FSMContext) -> None:
    from bot.services import voice
    await state.clear()
    await cb.answer()
    cur = await voice.settings()
    status = (f"ключ есть ✅, голос Бакси: <code>{esc(cur['voice'])}</code> · {esc(cur['role'] or 'обычный')} · "
              f"скорость {esc(cur['speed'])}"
              if voice.available() else "ключа нет ❌: добавь YANDEX_API_KEY в .env и перезапусти бота")
    await show(cb, f"🧪 <b>Проверки</b>\nЯндекс: {status}\n\n"
                   "🤖 <b>ИИ</b>: короткий запрос к нейросети, покажу ответ и сколько думала.\n"
                   "🗣 <b>Озвучка</b>: тестовая фраза голосовым.\n"
                   "👂 <b>Распознавание</b>: пришли голосовое, верну текст, который услышал.\n"
                   + ("" if config.LITE else "📰 <b>Новости</b>: соберу выпуск заново и покажу, какие ленты ответили.\n")
                   + "\n"
                   "Своя фраза для озвучки: /voicetest твой текст. MP3 и видео можно просто прислать мне в личку",
               kb([[("🤖 Проверить ИИ", "chk:ai"), ("🗣 Озвучить фразу", "chk:tts")],
                   [("👂 Распознать голосовое", "chk:stt")] + ([] if config.LITE else [("📰 Новости", "chk:news")]),
                   [("⬅️ ИИ и голос", "aiv:menu"), BACK_MENU]]))


@router.callback_query(lambda c: c.data == "chk:news")
async def cb_check_news(cb: CallbackQuery) -> None:
    from bot.services import news
    await cb.answer("Собираю выпуск...")
    html = await news.card(force=True)
    feeds = "\n".join(f"{'✅' if v.startswith('ok') else '❌'} {esc(u.split('/')[2])}: {esc(v)}"
                      for u, v in sorted(news.LAST_FEEDS.items()))
    await cb.message.answer(html, parse_mode="HTML", link_preview_options=NO_PREVIEW)
    await cb.message.answer(f"📡 <b>Ленты</b>\n{feeds or 'нет данных'}", parse_mode="HTML",
                            reply_markup=kb([[("🔁 Ещё раз", "chk:news"), ("⬅️ Проверки", "chk:menu")]]))


SAMPLE = ("Привет, мои хорошие! Соскучилась по вам. Рассказывайте, что у вас нового, я вся во внимании."
          if config.FEMALE else
          "Салам! Ну что, опять без меня всё обсудили? Ладно, рассказывайте, что у вас нового.")
VOICE_TITLES = {"jane": "Джейн", "zhanar_ru": "Жанар (с местным акцентом)", "zamira_ru": "Замира",
                "yulduz_ru": "Юлдуз", "dasha": "Даша", "masha": "Маша", "lera": "Лера",
                "marina": "Марина", "julia": "Юлия", "omazh": "Омаж", "saule_ru": "Сауле (с местным акцентом)",
                "anton": "Антон", "kirill": "Кирилл", "alexander": "Александр", "zahar": "Захар", "ermil": "Ермил",
                "filipp": "Филипп", "madi_ru": "Мади (с местным акцентом)"}


@router.callback_query(lambda c: c.data == "chk:pick")
async def cb_voice_pick(cb: CallbackQuery) -> None:
    from bot.services import voice
    cur = await voice.settings()
    rows, row = [], []
    for v, roles in voice.VOICES.items():
        role = "good" if "good" in roles else "-"
        mark = "✓ " if v == cur["voice"] else ""
        row.append((f"{mark}{VOICE_TITLES.get(v, v)}", f"chk:p:{v}:{role}:{cur['speed']}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    rows += [row] if row else []
    await show(cb, "🎛 <b>Голос Бакси</b>\n\nЖми на голос: пришлю пример. Под примером можно поменять амплуа и скорость "
                   "и сделать голос основным.\n\n💡 Живее всего обычно звучат Антон и Кирилл с амплуа good и "
                   "скоростью 1.1. Захар и Ермил старее, звучат ровнее." if not config.FEMALE else
               "🎛 <b>Голос</b>\n\nЖми на голос: пришлю пример. Под примером можно поменять амплуа и скорость "
               "и сделать голос основным.\n\n💡 Живее всего обычно звучат Даша, Маша и Жанар с амплуа good или "
               "friendly и скоростью 1.1.",
               kb(rows + [[("⬅️ Голоса", "ev:list")]]))


@router.callback_query(lambda c: c.data.startswith("chk:p:") or c.data.startswith("chk:s:"))
async def cb_voice_try(cb: CallbackQuery) -> None:
    from aiogram.types import BufferedInputFile

    from bot.services import voice
    _, op, v, role, speed = cb.data.split(":")
    if v not in voice.VOICES:
        return await cb.answer()
    role = "" if role == "-" else role
    if op == "s":
        await voice.save_settings(v, role, speed)
        return await cb.answer(f"✅ Теперь говорю голосом {VOICE_TITLES.get(v, v)}", show_alert=True)
    await cb.answer("озвучиваю…")
    audio = await voice.synth(SAMPLE, voice=v, role=role, speed=speed)
    if not audio:
        return await cb.message.answer("Яндекс не ответил ❌", reply_markup=kb([[("⬅️ Голоса", "chk:pick")]]))
    roles = voice.VOICES[v]
    rows = [[(("✓ " if r == role else "") + r, f"chk:p:{v}:{r}:{speed}") for r in roles]] if roles else []
    rows.append([(("✓ " if sp == speed else "") + sp, f"chk:p:{v}:{role or '-'}:{sp}") for sp in voice.SPEEDS])
    rows += [[("✅ Сделать голосом Бакси", f"chk:s:{v}:{role or '-'}:{speed}", "success")], [("⬅️ Голоса", "chk:pick")]]
    await cb.message.answer_voice(BufferedInputFile(audio, "sample.ogg"),
                                  caption=f"🎙 {VOICE_TITLES.get(v, v)} · {role or 'обычный'} · скорость {speed}",
                                  reply_markup=kb(rows))


@router.callback_query(lambda c: c.data == "chk:tts")
async def cb_check_tts(cb: CallbackQuery) -> None:
    from aiogram.types import BufferedInputFile

    from bot.services import voice
    if not voice.available():
        return await cb.answer("нет YANDEX_API_KEY в .env", show_alert=True)
    await cb.answer("озвучиваю…")
    audio = await voice.synth(f"Привет, я {config.DEFAULT_NAME or 'тут'}. Проверка связи: голос работает, можно болтать."
                              if config.FEMALE else "Салам, я Бакси. Проверка связи: голос работает, можно болтать.")
    if not audio:
        return await cb.message.answer("🗣 Яндекс не ответил ❌\nЛоги: journalctl -u baxi-guard -n 50 | grep -i озвуч",
                                       reply_markup=kb([CHECK_BACK]))
    await cb.message.answer_voice(BufferedInputFile(audio, "baxi.ogg"), caption="🗣 Озвучка работает ✅",
                                  reply_markup=kb([CHECK_BACK]))


@router.callback_query(lambda c: c.data == "chk:stt")
async def cb_check_stt(cb: CallbackQuery, state: FSMContext) -> None:
    from bot.services import voice
    if not voice.available():
        return await cb.answer("нет YANDEX_API_KEY в .env", show_alert=True)
    await state.set_state(VoiceCheck.wait)
    await show(cb, "👂 Пришли сюда голосовое (до 2 минут), верну текст, который услышал.",
               kb([[("Отмена", "chk:menu")]]))


@router.message(VoiceCheck.wait, F.voice)
async def on_check_voice(message: Message, state: FSMContext) -> None:
    from bot.services import voice
    await state.clear()
    await message.answer("👂 слушаю…")
    text = await voice.hear(message.bot, message)
    await message.answer(f"👂 <b>Услышал</b> ✅\n<blockquote>{esc(text)}</blockquote>" if text else
                         "👂 Распознать не вышло ❌ (тишина, длиннее 2 минут или Яндекс не ответил). "
                         "Логи: journalctl -u baxi-guard -n 50 | grep -i распозн",
                         parse_mode="HTML", reply_markup=kb([CHECK_BACK]))


# ---------- 🗣 произношение: словарь «слово = как сказать» ----------

class SayEdit(StatesGroup):
    pair = State()


async def _say_list(target) -> None:
    from bot.services import voice
    d = await voice.say_dict()
    lines = [f"• <code>{esc(w)}</code> → <code>{esc(s)}</code>" for w, s in sorted(d.items())]
    await show(target, "🗣 <b>Произношение</b>\n\nКак Бакси произносит слова голосом.\n"
                       "<b>Ударение:</b> <code>+</code> перед ударной гласной: <code>зам+ок</code>\n"
                       "<b>Пауза:</b> <code>sil&lt;[300]&gt;</code> (300 миллисекунд)\n"
                       "<b>Замена:</b> сленг и сокращения словами: <code>тг = телеграм</code>\n\n"
                       + ("\n".join(lines) or "Пусто"),
               kb([[("➕ Добавить или изменить", "say:add", "success")],
                   [("🗑 Убрать слово", "say:del"), ("↩️ Как было", "say:reset")],
                   [("⬅️ ИИ и голос", "aiv:menu"), BACK_MENU]]))


@router.callback_query(lambda c: c.data == "say:list")
async def cb_say_list(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _say_list(cb)


@router.callback_query(lambda c: c.data in ("say:add", "say:del"))
async def cb_say_add(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SayEdit.pair)
    await state.update_data(mode=cb.data[4:])
    hint = ("Пришли строкой: <code>слово = как произносить</code>\nМожно несколько строк сразу, например:\n"
            "<code>бакси = б+акси\nкруиз = кр+уиз</code>\n\nПотом пришлю пример голосом."
            if cb.data == "say:add" else "Пришли слово, которое убрать из словаря.")
    await show(cb, hint, kb([[("Отмена", "say:list")]]))


@router.message(SayEdit.pair, F.text)
async def on_say_pair(message: Message, state: FSMContext) -> None:
    from aiogram.types import BufferedInputFile

    from bot.services import voice
    mode = (await state.get_data()).get("mode")
    d = dict(await voice.say_dict())
    if mode == "del":
        d.pop(message.text.strip().lower(), None)
        await voice.save_say(d)
        await state.clear()
        return await _say_list(message)
    added = []
    for line in message.text.splitlines():
        if "=" not in line:
            continue
        word, spoken = (x.strip() for x in line.split("=", 1))
        if word and spoken:
            d[word.lower()] = spoken
            added.append(spoken)
    if not added:
        return await message.answer("Не разобрал. Нужно так: <code>слово = как произносить</code>", parse_mode="HTML")
    await voice.save_say(d)
    await state.clear()
    if voice.available():
        audio = await voice.synth(", ".join(added))
        if audio:
            await message.answer_voice(BufferedInputFile(audio, "say.ogg"), caption="🗣 Так теперь звучит")
    await _say_list(message)


# ---------- 🎙 ElevenLabs: движок, голоса, модель ----------

class ElevenAdd(StatesGroup):
    voice = State()


ELEVEN_SAMPLE = ("Привет, мои хорошие! Соскучилась по вам. [curious] Рассказывайте, что у вас нового, я вся во "
                 "внимании." if config.FEMALE else
                 "Салам! Ну что, опять без меня всё обсудили? [laughs] Ладно, рассказывайте, что у вас нового.")


OZV_SAMPLE_F = ("Так, солнышки мои, докладывайте обстановку! Сидите тут, как снежинки, весну ждёте? Переходим к "
                "самому интересному пункту повестки: кто сегодня меня порадует?")
OZV_SAMPLE = OZV_SAMPLE_F if config.FEMALE else ("Можно доколупаться? Ты чего тут сидишь, как подснежник, весну ждёшь? Давай, пирожок, "
              "вываливай суть происходящего, мы подошли к самому интересному разделу данной ситуации.")


async def _eleven_list(target) -> None:
    """🎛 Голоса: список голосов ElevenLabs (жмёшь на голос, открывается карточка), модель, движок, Яндекс."""
    from bot.services import voice
    voices = await voice.eleven_voices()
    vid, model = await voice.eleven_current()
    eng = await voice.engine()
    lines = [("✅ " if v["id"] == vid else "▫️ ") + esc(v["name"]) + f" · 🎭 {esc(await voice.manner_name(v.get('manner', '')))}"
             for v in voices]
    key = "ключ есть ✅" if config.ELEVENLABS_API_KEY else "❌ нет ELEVENLABS_API_KEY в .env"
    btns = [(("✅ " if v["id"] == vid else "") + v["name"][:24], f"ev:c:{i}") for i, v in enumerate(voices)]
    btns.append(("➕ Добавить голос", "ev:add"))
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    rows += [[(("✓ " if model == "eleven_v4" else "") + "v4 (живее)", "ev:m:eleven_v4"),
              (("✓ " if model == "eleven_v4_turbo" else "") + "v4 Turbo (дешевле)", "ev:m:eleven_v4_turbo")],
             [("🎭 Подачи", "mn:list"), ("🎛 Голоса Яндекса", "chk:pick")],
             [(f"🔁 Озвучка: {'ElevenLabs' if eng == 'eleven' else 'Яндекс'}", "ev:eng")],
             [("⬅️ ИИ и голос", "aiv:menu"), BACK_MENU]]
    await show(target, f"🎛 <b>Голоса</b> · ElevenLabs {key}\n\n" + ("\n".join(lines) or "Голосов пока нет") +
               "\n\nЖми на голос: послушать, сделать основным, подача. Основной голос один на все чаты",
               kb(rows))


async def _eleven_card(target, i: int) -> None:
    """Карточка голоса: послушать, основной, подача (только в голосовых или и в тексте), удалить."""
    from bot.services import voice
    voices = await voice.eleven_voices()
    if not 0 <= i < len(voices):
        return await _eleven_list(target)
    v = voices[i]
    vid, _ = await voice.eleven_current()
    all_m = await voice.manners()
    kind = v.get("manner", "") if v.get("manner", "") in all_m else ""
    main = v["id"] == vid
    text = (f"🎤 <b>{esc(v['name'])}</b>\n\nОсновной: {'✅ да' if main else 'нет'}\n"
            f"🎭 Подача: <b>{esc(await voice.manner_name(kind))}</b>")
    if kind:
        text += f"\n💬 В тексте: <b>{'вкл' if v.get('text') else 'выкл'}</b>"
        text += ("\n\nПодача работает, когда голос основной, и только в чатах, где админ включил "
                 "🎭 Подача в настройках (по умолчанию выключена)")
    rows = [[("▶️ Послушать", f"ev:p:{i}"), ("· основной ·" if main else "✅ Сделать основным", f"ev:s:{i}")],
            ]
    opts = [(("✅ " if not kind else "") + "🎭 Обычная", f"ev:mn:{i}:-")]
    opts += [(("✅ " if kind == mid else "") + "🎭 " + m["name"], f"ev:mn:{i}:{mid}") for mid, m in all_m.items()]
    rows += [opts[j:j + 2] for j in range(0, len(opts), 2)]
    if kind:
        rows.append([(f"💬 И в тексте: {'вкл' if v.get('text') else 'выкл'}", f"ev:tx:{i}")])
    rows.append([("✏️ Подачи: текст, свои", "mn:list")])
    rows.append([("🗑 Удалить", f"ev:d:{i}", "danger"), ("⬅️ Голоса", "ev:list")])
    await show(target, text, kb(rows))


@router.callback_query(lambda c: c.data.startswith(("ev:c:", "ev:mn:", "ev:tx:")))
async def cb_eleven_card(cb: CallbackQuery) -> None:
    import json

    from bot.services import voice
    parts = cb.data.split(":")
    i = int(parts[2])
    voices = await voice.eleven_voices()
    if not 0 <= i < len(voices):
        await cb.answer()
        return await _eleven_list(cb)
    if parts[1] == "mn":
        kind = "" if parts[3] == "-" else parts[3]
        if not kind or kind in await voice.manners():
            voices[i]["manner"] = kind
            await db.kv_set("eleven_voices", json.dumps(voices, ensure_ascii=False))
    elif parts[1] == "tx":
        voices[i]["text"] = not voices[i].get("text")
        await db.kv_set("eleven_voices", json.dumps(voices, ensure_ascii=False))
    await cb.answer()
    await _eleven_card(cb, i)


async def _manner_sample(mid: str) -> str:
    """Фраза для ▶️ Послушать в этой подаче: у Озвучки готовая, у своих нейросеть пишет по тексту подачи."""
    from bot.services import voice
    if mid == "ozv" and await voice.manner_text("ozv") == voice.default_ozv()["text"]:
        return OZV_SAMPLE
    text = await voice.manner_text(mid)
    if text and ai.enabled():
        answer = await ai.chat([{"role": "user", "content":
                                 f"{text}\n\nСкажи в этой подаче короткое приветствие чату, одну-две фразы, "
                                 "как будто зашёл в разговор. Без эмодзи, без кавычек."}],
                               max_tokens=120, kind="check")
        if answer:
            return answer.strip()[:300]
    return ELEVEN_SAMPLE


class MannerEdit(StatesGroup):
    name = State()
    text = State()


async def _manners_list(target) -> None:
    from bot.services import voice
    all_m = await voice.manners()
    voices = await voice.eleven_voices()
    lines = []
    for mid, m in all_m.items():
        used = [v["name"] for v in voices if v.get("manner") == mid]
        lines.append(f"🎭 <b>{esc(m['name'])}</b>" + (f" · у голоса {esc(', '.join(used))}" if used else ""))
    btns = [("🎭 " + m["name"][:24], f"mn:i:{mid}") for mid, m in all_m.items()] + [("➕ Новая подача", "mn:add")]
    rows = [btns[j:j + 2] for j in range(0, len(btns), 2)] + [[("⬅️ Голоса", "ev:list"), BACK_MENU]]
    await show(target, "🎭 <b>Подачи</b>\n\nПодача это как Бакси говорит: слова, обороты, манера. Характер чата "
                       "остаётся, подача ложится поверх. Выбирается в карточке голоса, в чате её включает админ.\n\n"
                       + "\n".join(lines), kb(rows))


async def _manner_card(target, mid: str) -> None:
    from bot.services import voice
    m = (await voice.manners()).get(mid)
    if not m:
        return await _manners_list(target)
    vid, _ = await voice.eleven_current()
    main = next((v for v in await voice.eleven_voices() if v["id"] == vid), None)
    on = bool(main and main.get("manner") == mid)
    rows = []
    if main:
        rows.append([(f"✅ Стоит у голоса {main['name'][:20]}" if on else f"🎤 Включить для {main['name'][:20]}",
                      f"mn:use:{mid}", "success" if not on else None)])
    rows.append([("✏️ Текст", f"mn:t:{mid}"), ("✏️ Название", f"mn:n:{mid}")])
    rows.append([("↩️ Как было", f"mn:r:{mid}")] if mid == "ozv" else [("🗑 Удалить", f"mn:d:{mid}", "danger")])
    rows.append([("⬅️ Подачи", "mn:list"), BACK_MENU])
    await show(target, f"🎭 <b>{esc(m['name'])}</b> · {len(m['text'])} символов\n\n"
                       f"<blockquote expandable>{esc(m['text'])}</blockquote>\n\n"
                       "Это текст, который получает нейросеть. Пиши как инструкцию: как говорить, какие приёмы, "
                       "примеры словечек, чего избегать", kb(rows))


@router.callback_query(lambda c: (c.data or "").startswith("mn:"))
async def cb_manners(cb: CallbackQuery, state: FSMContext) -> None:
    from bot.services import voice
    parts = cb.data.split(":")
    op, mid = parts[1], (parts[2] if len(parts) > 2 else "")
    await cb.answer()
    if op == "list":
        await state.clear()
        return await _manners_list(cb)
    if op == "i":
        await state.clear()
        return await _manner_card(cb, mid)
    if op == "add":
        await state.set_state(MannerEdit.name)
        await state.update_data(manner_id="")
        return await show(cb, "➕ Как назвать новую подачу? Например: Гопник, Диктор новостей, Бабушка",
                          kb([[("Отмена", "mn:list")]]))
    if op == "n":
        await state.set_state(MannerEdit.name)
        await state.update_data(manner_id=mid)
        return await show(cb, "✏️ Новое название подачи?", kb([[("Отмена", f"mn:i:{mid}")]]))
    if op == "t":
        await state.set_state(MannerEdit.text)
        await state.update_data(manner_id=mid)
        return await show(cb, "✏️ Пришли новый текст подачи целиком, до 3000 символов. Пиши как инструкцию: "
                              "как Бакси говорит, какие приёмы и словечки, чего избегать",
                          kb([[("Отмена", f"mn:i:{mid}")]]))
    if op == "use":   # поставить эту подачу основному голосу
        import json
        vid, _ = await voice.eleven_current()
        voices = await voice.eleven_voices()
        for v in voices:
            if v["id"] == vid:
                v["manner"] = mid
        await db.kv_set("eleven_voices", json.dumps(voices, ensure_ascii=False))
        return await _manner_card(cb, mid)
    if op == "r" and mid == "ozv":
        await voice.save_manner("ozv", text="")
        return await _manner_card(cb, "ozv")
    if op == "d":
        return await show(cb, "🗑 Удалить подачу? У голосов с ней станет Обычная",
                          kb([[("🗑 Да, удалить", f"mn:dd:{mid}", "danger"), ("Отмена", f"mn:i:{mid}")]]))
    if op == "dd":
        await voice.delete_manner(mid)
        return await _manners_list(cb)


@router.message(MannerEdit.name, F.text)
async def on_manner_name(message: Message, state: FSMContext) -> None:
    import uuid

    from bot.services import voice
    name = message.text.strip()[:30]
    if len(name) < 2:
        return await message.answer("Название от 2 символов, пришли ещё раз")
    mid = (await state.get_data()).get("manner_id") or ""
    if mid:
        await voice.save_manner(mid, name=name)
        await state.clear()
        await message.answer("✅ Переименовал")
        return await _manner_card(message, mid)
    mid = "m" + uuid.uuid4().hex[:6]
    await state.update_data(manner_id=mid, manner_name=name)
    await state.set_state(MannerEdit.text)
    await message.answer(f"Теперь текст подачи {esc(name)}: как Бакси говорит, какие приёмы и словечки, чего "
                         "избегать. До 3000 символов", parse_mode="HTML", reply_markup=kb([[("Отмена", "mn:list")]]))


@router.message(MannerEdit.text, F.text)
async def on_manner_text(message: Message, state: FSMContext) -> None:
    from bot.services import voice
    text = message.text.strip()
    if not 30 <= len(text) <= 3000:
        return await message.answer("Нужно от 30 до 3000 символов, пришли ещё раз")
    data = await state.get_data()
    mid = data.get("manner_id") or ""
    if not mid:
        await state.clear()
        return await _manners_list(message)
    await voice.save_manner(mid, name=data.get("manner_name"), text=text)
    await state.clear()
    await message.answer("✅ Сохранил. Работает сразу во всех чатах, где подача включена")
    await _manner_card(message, mid)


class FriendEdit(StatesGroup):
    add = State()
    about = State()


async def _friends_menu(target, bot) -> None:
    """🤝 Боты-друзья: кого из ботов видим в группах и как с ними общаемся."""
    from bot.services import b2b
    c = await b2b.cfg()
    items = await b2b.friends()
    me = await bot.me()
    lines = [f"🤖 @{esc(f.get('username') or '?')}" + ("" if f.get("id") else " · ещё не видела в чатах"
                                                        if config.FEMALE else " · ещё не видел в чатах")
             + (f"\n<i>{esc(short(f.get('about', ''), 120))}</i>" if f.get("about") else "") for f in items]
    cap = "без лимита" if not c["day_cap"] else f"{c['day_cap']} в день"
    text = ("🤝 <b>Боты-друзья</b>\n\n"
            "Другие твои боты, которых этот бот видит в группах и с кем может болтать. Чужих ботов не видит.\n\n"
            + ("\n".join(lines) if lines else "Пока никого.") +
            f"\n\nОбщение: <b>{'вкл' if c['on'] else 'выкл'}</b> · разговор до <b>{c['turns']}</b> сообщений, "
            f"на последнее реакция · пауза <b>{c['pause_min']} мин</b> · ответов <b>{cap}</b> на чат\n\n"
            f"Мой юзернейм для другого бота: <code>@{esc(me.username or '')}</code>\n\n"
            "<b>Чтобы видели друг друга</b>, у обоих ботов в @BotFather → Bot Settings: включить Bot-to-Bot "
            "Communication и выключить Group Privacy, и сделать обоих админами в группе. Добавь друг друга сюда "
            "в обоих ботах: тогда они ещё и здороваются, оживляют тишину и расшифровывают голосовые по очереди. Погода, курсы и игры от друга не зависят")
    rows = [[(f"🤖 @{(f.get('username') or '?')[:20]}", f"fb:i:{i}")] for i, f in enumerate(items)]
    rows.append([("➕ Добавить бота", "fb:add", "success"), (f"{'✅' if c['on'] else '❌'} Общение", "fb:on")])
    rows.append([(("✅ " if c["turns"] == v else "") + f"💬 До {v} сообщ.", f"fb:t:{v}") for v in b2b.TURN_STEPS])
    rows.append([(("✅ " if c["pause_min"] == v else "") + f"⏸ {v} мин", f"fb:p:{v}") for v in b2b.PAUSE_STEPS])
    caps = [(("✅ " if c["day_cap"] == v else "") + ("∞" if not v else str(v)) + " в день", f"fb:c:{v}")
            for v in b2b.CAP_STEPS]
    rows += [caps[:2], caps[2:]]
    rows.append([("⬅️ ИИ и голос", "aiv:menu"), BACK_MENU])
    await show(target, text, kb(rows))


@router.callback_query(lambda c: (c.data or "").startswith("fb:"))
async def cb_friends(cb: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    from bot.services import b2b
    parts = cb.data.split(":")
    op = parts[1]
    await cb.answer()
    if op == "menu":
        await state.clear()
        return await _friends_menu(cb, bot)
    if op == "on":
        await b2b.set_cfg(on=0 if (await b2b.cfg())["on"] else 1)
    elif op in ("t", "p", "c"):
        v = int(parts[2])
        key, steps = {"t": ("turns", b2b.TURN_STEPS), "p": ("pause_min", b2b.PAUSE_STEPS),
                      "c": ("day_cap", b2b.CAP_STEPS)}[op]
        if v in steps:
            await b2b.set_cfg(**{key: v})
    elif op == "add":
        await state.set_state(FriendEdit.add)
        return await show(cb, "➕ Пришли юзернейм бота-друга, например <code>@baksi_bot</code>. Его юзернейм "
                              "показан в его админке в этом же разделе.", kb([[("Отмена", "fb:menu")]]))
    elif op in ("i", "a", "d", "dd"):
        i = int(parts[2])
        items = await b2b.friends()
        if not 0 <= i < len(items):
            return await _friends_menu(cb, bot)
        f = items[i]
        if op == "a":
            await state.set_state(FriendEdit.about)
            await state.update_data(fb_i=i)
            return await show(cb, f"✏️ Кто для тебя @{esc(f.get('username', ''))}? Одной-двумя фразами, например: "
                                  "это Бакси, мой друг из Алматы, мы любим подкалывать друг друга",
                              kb([[("Отмена", f"fb:i:{i}")]]))
        if op == "d":
            return await show(cb, f"🗑 Убрать @{esc(f.get('username', ''))} из друзей? Этот бот перестанет его видеть",
                              kb([[("🗑 Да, убрать", f"fb:dd:{i}", "danger"), ("Отмена", f"fb:i:{i}")]]))
        if op == "dd":
            items.pop(i)
            await b2b.save_friends(items)
            return await _friends_menu(cb, bot)
        return await show(cb, f"🤖 <b>@{esc(f.get('username', ''))}</b>\n"
                              f"ID: {f.get('id') or 'узнаю, когда он напишет в общем чате'}\n\n"
                              f"<b>Кто он для тебя:</b> {esc(f.get('about') or 'не указано')}",
                          kb([[("✏️ Кто он для тебя", f"fb:a:{i}"), ("🗑 Убрать", f"fb:d:{i}", "danger")],
                              [("⬅️ Боты-друзья", "fb:menu")]]))
    await _friends_menu(cb, bot)


@router.message(FriendEdit.add, F.text)
async def on_friend_add(message: Message, state: FSMContext, bot: Bot) -> None:
    import re as _re

    from bot.services import b2b
    m = _re.match(r"^@?([A-Za-z][A-Za-z0-9_]{3,31})(?:\s+(\d{5,15}))?$", message.text.strip())
    if not m:
        return await message.answer("Нужен юзернейм бота, например @baksi_bot")
    me = await bot.me()
    if m.group(1).lower() == (me.username or "").lower():
        return await message.answer("Это я сам. Нужен юзернейм другого бота")
    items = [f for f in await b2b.friends() if f.get("username", "").lower() != m.group(1).lower()]
    items.append({"username": m.group(1), "id": int(m.group(2)) if m.group(2) else 0, "about": ""})
    await b2b.save_friends(items)
    await state.clear()
    await message.answer(f"✅ Добавил @{esc(m.group(1))}. Теперь напиши, кто он для тебя: открой его в списке",
                         parse_mode="HTML")
    await _friends_menu(message, bot)


@router.message(FriendEdit.about, F.text)
async def on_friend_about(message: Message, state: FSMContext, bot: Bot) -> None:
    from bot.services import b2b
    i = (await state.get_data()).get("fb_i", -1)
    items = await b2b.friends()
    await state.clear()
    if 0 <= i < len(items):
        items[i]["about"] = message.text.strip()[:300]
        await b2b.save_friends(items)
        await message.answer("✅ Сохранил")
    await _friends_menu(message, bot)


@router.callback_query(lambda c: c.data == "ev:list")
async def cb_eleven_list(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _eleven_list(cb)


@router.callback_query(lambda c: c.data == "ev:eng")
async def cb_eleven_engine(cb: CallbackQuery, state: FSMContext) -> None:
    from bot.services import voice
    now = await voice.engine()
    if now != "eleven" and not config.ELEVENLABS_API_KEY:
        return await cb.answer("Сначала добавь ELEVENLABS_API_KEY в .env и перезапусти бота", show_alert=True)
    if now == "eleven" and not config.YANDEX_API_KEY:
        return await cb.answer("Яндекса нет: нет YANDEX_API_KEY в .env", show_alert=True)
    await db.kv_set("voice_engine", "yandex" if now == "eleven" else "eleven")
    await cb.answer("🎙 Озвучка: " + ("Яндекс" if now == "eleven" else "ElevenLabs"))
    await _eleven_list(cb)


@router.callback_query(lambda c: c.data.startswith("ev:m:"))
async def cb_eleven_model(cb: CallbackQuery) -> None:
    await db.kv_set("eleven_model", cb.data[5:])
    await _eleven_list(cb)


@router.callback_query(lambda c: c.data.startswith(("ev:p:", "ev:s:", "ev:d:")))
async def cb_eleven_voice(cb: CallbackQuery) -> None:
    import json

    from aiogram.types import BufferedInputFile

    from bot.services import voice
    voices = await voice.eleven_voices()
    op, i = cb.data[3], int(cb.data[5:])
    if not 0 <= i < len(voices):
        return await cb.answer()
    v = voices[i]
    if op == "s":
        await db.kv_set("eleven_voice", v["id"])
        await cb.answer(f"✅ Основной голос: {v['name']}")
        return await _eleven_card(cb, i)
    elif op == "d":
        voices.pop(i)
        await db.kv_set("eleven_voices", json.dumps(voices, ensure_ascii=False))
        await cb.answer("убрал")
    else:
        await cb.answer("озвучиваю…")
        sample = await _manner_sample(v.get("manner", "")) if v.get("manner") else ELEVEN_SAMPLE
        audio = await voice.synth(sample, voice=v["id"], use="eleven")
        if not audio:
            return await cb.message.answer("ElevenLabs не ответил ❌ Проверь ключ, Voice ID и кредиты. "
                                           "Логи: journalctl -u baxi-guard -n 50 | grep -i eleven")
        return await cb.message.answer_voice(BufferedInputFile(audio, "eleven.ogg"), caption=f"🎙 {v['name']}",
                                             reply_markup=kb([[("✅ Сделать основным", f"ev:s:{i}", "success"),
                                                               ("⬅️ К голосу", f"ev:c:{i}")]]))
    await _eleven_list(cb)


@router.callback_query(lambda c: c.data == "ev:add")
async def cb_eleven_add(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(ElevenAdd.voice)
    await show(cb, "➕ Пришли строкой: <code>Имя = Voice ID</code>\nНапример: <code>Леонид = 21m00Tcm4TlvDq8ikWAM</code>\n"
                   "Voice ID в ElevenLabs: открой голос → три точки или карточка голоса → Copy Voice ID.",
               kb([[("Отмена", "ev:list")]]))


@router.message(ElevenAdd.voice, F.text)
async def on_eleven_add(message: Message, state: FSMContext) -> None:
    import json

    from bot.services import voice
    if "=" not in message.text:
        return await message.answer("Нужно так: <code>Имя = Voice ID</code>", parse_mode="HTML")
    name, vid = (x.strip() for x in message.text.split("=", 1))
    if not name or not vid or " " in vid:
        return await message.answer("Не разобрал Voice ID, пришли ещё раз")
    voices = [v for v in await voice.eleven_voices() if v["id"] != vid] + [{"id": vid, "name": name[:30]}]
    await db.kv_set("eleven_voices", json.dumps(voices, ensure_ascii=False))
    if len(voices) == 1:
        await db.kv_set("eleven_voice", vid)
    await state.clear()
    await message.answer(f"✅ Добавил голос {esc(name)}. Жми на него, чтобы послушать и выбрать подачу",
                         parse_mode="HTML")
    await _eleven_list(message)


class LimitEdit(StatesGroup):
    value = State()


@router.callback_query(lambda c: c.data == "lim:own")
async def cb_limit_own(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(LimitEdit.value)
    await show(cb, "✏️ Пришли лимит в долларах в сутки, например <code>5</code> или <code>2.5</code>",
               kb([[("Отмена", "spend")]]))


@router.message(LimitEdit.value, F.text)
async def on_limit_own(message: Message, state: FSMContext) -> None:
    try:
        value = round(float(message.text.replace(",", ".").replace("$", "").strip()), 2)
        if not 0 < value <= 100:
            raise ValueError
    except ValueError:
        return await message.answer("Нужно число от 0.01 до 100, например 5")
    await state.clear()
    config.DAILY_LIMIT_USD = value
    await db.kv_set("daily_limit", str(value))
    await message.answer(f"✅ Лимит ${value:g} в сутки, примерно ${value * 30:.0f} в месяц максимум",
                         reply_markup=kb([[("🤖 ИИ и расход", "spend"), BACK_MENU]]))


@router.callback_query(lambda c: c.data and c.data.startswith("lim:") and c.data != "lim:own")
async def cb_limit(cb: CallbackQuery) -> None:
    value = float(cb.data[4:])
    config.DAILY_LIMIT_USD = value
    await db.kv_set("daily_limit", str(value))
    await cb.answer(f"Лимит ${value:g} в сутки")
    await cb_spend(cb)
