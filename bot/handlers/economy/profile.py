"""Личка бота: свой профиль у каждого человека. 💵, уровень, бонус, Жизнь (семья, дома, животные), магазин, пополнение
звёздами или криптой, как заработать, о боте, свой бот и сайт. Кнопки: pf:*, оплата криптой: pf:cx:*.

Открывается командой /profile (или /shop) в личке и ссылкой из чата (start=profile). В общем меню /start его нет."""

import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, LabeledPrice, Message, User

from bot import config, db
from bot.economy import catalog, service, store
from bot.handlers.economy.common import EARN_TEXT, kb, name_of, profile_text
from bot.services import adorders, stars
from bot.textutil import esc

log = logging.getLogger(__name__)
router = Router(name="economy_profile")
router.message.filter(F.chat.type == "private")


BACK = ("⬅️ Профиль", "pf:home")


class StickerWait(StatesGroup):
    sticker = State()


# ---------- экраны ----------

async def profile_screen(user: User) -> tuple[str, object]:
    w = await store.wallet(user.id, name_of(user))
    text = await profile_text(user)
    # профиль отдельно от общего меню (/start): только своё, мало кнопок, зелёная одна
    rows = [[("🎁 Забрать бонус", "pf:bonus", "success")] if service.bonus_ready(w) else [],
            [("🏠 Жизнь", "pf:life", "success"), ("🛒 Магазин", "pf:shop")],
            [("🎨 Оформление", "pf:look"), ("💳 Пополнить", "pf:top")],
            [("💡 Как заработать", "pf:earn")],
            [("📜 Правила", "sc:terms"), ("🤖 О боте", "pf:about")],
            [("🧪 Тесты (видишь только ты)", "eca:menu")] if user.id in config.OWNER_IDS else []]
    if user.id in config.OWNER_IDS:   # из тестов «назад» вернёт в профиль, а не в деньги админки
        from bot.handlers.admin.common import came_from
        came_from(user.id, BACK, "eca")
    return text, kb(rows)


async def shop_screen(user: User) -> tuple[str, object]:
    w = await store.wallet(user.id, name_of(user))
    perks = await db.get_perks(user.id)
    has_nick = bool(perks and perks["look_forever"])
    text = ("🛒 <b>Магазин</b>\n"
            f"На руках: <b>{catalog.money(w['coins'])}</b>\n\n"
            f"✨ <b>Свой ник навсегда</b> · {catalog.money(catalog.NICK_PRICE)}\n"
            "<i>Премиум-эмодзи и жирный ник у имени везде, где бот тебя упоминает: топы, итоги, игры. "
            "Любой шрифт, какой пришлёшь.</i>\n\n"
            "🏠 <b>Дома и животные</b>: в разделе Жизнь\n\n"
            "💳 <b>Пополнить</b> звёздами или криптой")
    rows = [[("✏️ Настроить мой ник", "st:vip")] if has_nick else
            [(f"✨ Ник навсегда · {catalog.num(catalog.NICK_PRICE)}", "pf:nick")],
            [("🏠 Дома и животные", "pf:life", "success"), ("💳 Пополнить", "pf:top")],
            [BACK]]
    return text, kb(rows)


async def topup_screen() -> tuple[str, object]:
    items = await stars.items_map()
    star_rows = [(f"{catalog.num(coins)} 💵 · {items[key]['stars']} ⭐", f"pf:st:{key}")
                 for key, (coins, *_) in catalog.COIN_PACKS.items() if key in items]
    rows = [star_rows[i:i + 2] for i in range(0, len(star_rows), 2)]
    text = ("💳 <b>Пополнить 💵</b>\n\n"
            "⭐ <b>Звёздами Telegram</b>: жми на сумму, 💵 придут сразу после оплаты.")
    if adorders.can_pay():
        rows.append([("💎 Криптой (USDT)", "pf:cr")])
        prices = ", ".join(f"{catalog.num(c)} за {usd} USDT" for c, _, usd in catalog.COIN_PACKS.values())
        text += f"\n💎 <b>Криптой</b>: USDT в сети TON или TRC20. {prices}."
    text += ("\n\n⚠️ 💵 игровые: их нельзя вывести или обменять на деньги, возврата после начисления нет. "
             "Оплачивая, ты соглашаешься с правилами.")
    return text, kb(rows + [[("📜 Правила", "sc:terms"), BACK]])


async def about_screen(bot: Bot) -> tuple[str, object]:
    me = await bot.me()
    text = (f"🤖 <b>{esc(config.DEFAULT_NAME or me.first_name or 'Бот')}</b>\n\n"
            "Живой участник твоего чата: болтает в своём характере, помнит людей, подводит итоги дня, "
            "устраивает викторины, зовёт всех в игру, а ещё 💵, уровни, свадьбы, дома, дети и животные.\n\n"
            "<b>Главное в чате:</b> /baksi всё, что я умею, /shop магазин, /marry, /family, /me кошелёк, /bonus бонус, "
            "/rich богачи, /dice 1000 ответом, /give 1000 ответом.\n\n"
            "Все команды и описание на сайте 👇")
    rows = [[("➕ Добавить в свой чат", f"https://t.me/{me.username}?startgroup=true", "success")],
            [("📖 Все команды на сайте", f"{config.SITE_URL}/baxi#commands")] if config.SITE_URL else [],
            [BACK]]
    return text, kb(rows)


async def show(target: Message | CallbackQuery, text: str, markup) -> None:
    """Показать экран: при нажатии кнопки заменяем текст, под картинкой шлём новое сообщение."""
    if isinstance(target, CallbackQuery):
        await target.answer()
        if target.message.text:
            try:
                return await target.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
            except Exception:
                pass
        target = target.message
    await target.answer(text, parse_mode="HTML", reply_markup=markup)


async def open_profile(message: Message) -> None:
    from bot.handlers.economy.common import sticker_of
    sticker = await sticker_of(message.from_user.id)
    if sticker:
        try:
            await message.answer_sticker(sticker)
        except Exception:
            pass
    await show(message, *await profile_screen(message.from_user))


async def look_menu(user: User) -> tuple[str, object]:
    """🎨 Оформление профиля: стикер и свой ник."""
    w = await store.wallet(user.id, name_of(user))
    perks = await db.get_perks(user.id)
    has_nick = bool(perks and perks["look_forever"])
    text = ("🎨 <b>Оформление профиля</b>\n\n"
            f"🖼 Стикер профиля: {'стоит ✅' if w['sticker'] else 'не стоит'} · {catalog.money(catalog.STICKER_PRICE)}\n"
            "<i>Любой стикер, хоть из своего пака. Его видят все, когда ты пишешь в чате профиль или /me.</i>\n\n"
            f"✨ Свой ник: {'есть ✅' if has_nick else 'обычный'} · {catalog.money(catalog.NICK_PRICE)} навсегда\n"
            "<i>Премиум-эмодзи и любой шрифт у твоего имени во всех топах, итогах и играх.</i>")
    rows = [[("🖼 Поставить стикер" if not w["sticker"] else "🖼 Сменить стикер", "pf:stk", "success")],
            [("✏️ Настроить ник", "st:vip")] if has_nick else [("✨ Свой ник", "pf:nick")],
            [("🗑 Убрать стикер", "pf:stx")] if w["sticker"] else [],
            [BACK]]
    return text, kb(rows)


async def open_shop(message: Message) -> None:
    """Магазин из чата и по /shop: сразу Жизнь (дома, животные), оттуда же назад в профиль."""
    from bot.handlers.economy.life import home_screen
    text, rows = await home_screen(message.from_user.id, name_of(message.from_user), in_chat=False)
    await show(message, text, kb(rows))


# кнопка «👤 Профиль и магазин» стоит в главном меню (bot/screens.py, действие pf:home)


# ---------- команды ----------

@router.message(Command("shop", "life"))
async def cmd_shop(message: Message, state: FSMContext) -> None:
    await state.clear()
    await open_shop(message)


@router.message(Command("profile", "me", "wallet"))
async def cmd_profile(message: Message, state: FSMContext) -> None:
    await state.clear()
    await open_profile(message)


# ---------- кнопки ----------

@router.callback_query(F.data.startswith("pf:"))
async def on_button(cb: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if cb.message.chat.type != "private":
        return await cb.answer()
    parts = cb.data.split(":")
    action, user = parts[1], cb.from_user
    await state.clear()
    try:
        await _button(cb, bot, state, user, action, parts)
    except Exception:
        log.exception("Профиль: кнопка %s", cb.data)
        await cb.answer("что-то пошло не так, попробуй ещё раз", show_alert=True)


async def _button(cb: CallbackQuery, bot: Bot, state: FSMContext, user: User, action: str, parts: list[str]) -> None:
    if action == "home":
        await show(cb, *await profile_screen(user))
    elif action == "bonus":
        got = await service.claim_bonus(user.id, name_of(user))
        if not got:
            return await cb.answer("бонус уже забран сегодня, приходи завтра", show_alert=True)
        await cb.answer(f"🎁 +{catalog.money(got[0])}, серия {got[1]} дн.", show_alert=True)
        await show(cb, *await profile_screen(user))
    elif action == "shop":
        await show(cb, *await shop_screen(user))
    elif action in ("life", "pets", "pet"):
        from bot.handlers.economy.life import home_screen
        text, rows = await home_screen(user.id, name_of(user), in_chat=False)
        await show(cb, text, kb(rows))
    elif action == "look":
        await show(cb, *await look_menu(user))
    elif action == "stk":
        w = await store.wallet(user.id, name_of(user))
        if w["coins"] < catalog.STICKER_PRICE:
            return await cb.answer(f"нужно {catalog.money(catalog.STICKER_PRICE)}, у тебя {catalog.num(w['coins'])}",
                                   show_alert=True)
        await state.set_state(StickerWait.sticker)
        await show(cb, f"🖼 Пришли стикер, который будет стоять в профиле. Спишу {catalog.money(catalog.STICKER_PRICE)}.",
                   kb([[("Отмена", "pf:look")]]))
    elif action == "stx":
        await store.update_wallet(user.id, sticker="")
        await cb.answer("стикер убран")
        await show(cb, *await look_menu(user))
    elif action == "top":
        await show(cb, *await topup_screen())
    elif action == "st":
        item = (await stars.items_map()).get(parts[2])
        if not item:
            return await cb.answer("недоступно", show_alert=True)
        await cb.answer()
        await bot.send_invoice(user.id, title=item["title"][:32], description=stars.item_text(parts[2])[:255],
                               payload=parts[2], currency="XTR",
                               prices=[LabeledPrice(label=item["title"][:32], amount=item["stars"])])
    elif action == "cr":
        rows = [[(f"{catalog.num(coins)} 💵 · {usd} USDT", f"pf:cx:{key}")]
                for key, (coins, _, usd) in catalog.COIN_PACKS.items()]
        await show(cb, "💎 <b>Пополнить криптой</b>\n\nВыбери сумму. Потом пришлю адрес и точную сумму в USDT, "
                       "💵 придут сами, как только оплата дойдёт.", kb(rows + [[("⬅️ Назад", "pf:top")]]))
    elif action == "cx":
        pack = catalog.COIN_PACKS.get(parts[2])
        if not pack or not adorders.can_pay():
            return await cb.answer("недоступно", show_alert=True)
        name = name_of(user) + (f" @{user.username}" if user.username else "")
        oid = await db.create_order(user.id, name, "coins", f"💵 {catalog.num(pack[0])}", pack[2], pack[0], "", "", "", [],
                                    "awaiting")
        await cb.answer()
        await adorders.start_payment(bot, oid)
    elif action == "earn":
        await show(cb, EARN_TEXT.replace("{bot}", esc(config.DEFAULT_NAME or "бот")),
                   kb([[("🛒 Магазин", "pf:shop")], [BACK]]))
    elif action == "about":
        await show(cb, *await about_screen(bot))
    elif action == "nick":
        w = await store.wallet(user.id, name_of(user))
        if w["coins"] < catalog.NICK_PRICE:
            return await cb.answer(f"нужно {catalog.money(catalog.NICK_PRICE)}, у тебя {catalog.num(w['coins'])}",
                                   show_alert=True)
        await show(cb, f"✨ Купить свой ник навсегда за <b>{catalog.money(catalog.NICK_PRICE)}</b>?\nПосле покупки сразу настроишь "
                       "премиум-эмодзи и ник.", kb([[("✅ Купить", "pf:nk", "success"), ("Отмена", "pf:shop")]]))
    elif action == "nk":
        why = await service.buy_look(user.id)
        if why:
            return await cb.answer(why, show_alert=True)
        await stars.refresh_looks()
        await cb.answer("✨ Ник твой навсегда!", show_alert=True)
        from bot.handlers.stars import look_screen
        await look_screen(cb, user)
    else:
        await cb.answer()


@router.message(StickerWait.sticker, F.sticker)
async def on_profile_sticker(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    if not await store.spend(user.id, catalog.STICKER_PRICE):
        return await message.answer(f"не хватает: стикер стоит {catalog.money(catalog.STICKER_PRICE)}")
    await store.update_wallet(user.id, sticker=message.sticker.file_id)
    await message.answer(f"✅ Стикер профиля поставлен, списано {catalog.money(catalog.STICKER_PRICE)}. "
                         "Теперь его видят все, когда пишешь в чате профиль или /me")
    await open_profile(message)


@router.message(StickerWait.sticker)
async def on_profile_sticker_wrong(message: Message) -> None:
    await message.answer("Нужен именно стикер. Пришли стикер или нажми Отмена.")
