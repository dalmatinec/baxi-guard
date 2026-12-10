"""Общее для экономики в чате и в личке: тексты профиля и топов, кнопки."""

import time

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, User

from bot.economy import catalog, service, store
from bot.textutil import esc, full_name, mention

MEDALS = ["🥇", "🥈", "🥉"]
_card_seen: dict[tuple[int, int], float] = {}
CARD_COOLDOWN = 15                        # одну и ту же карточку в чате не чаще раза в 15 секунд


def name_of(user: User) -> str:
    return full_name(user.first_name, user.last_name, user.username)


def kb(rows: list[list[tuple]]) -> InlineKeyboardMarkup:
    """Ряды кнопок: (текст, callback или https-ссылка, стиль). Пустые ряды пропускаются."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=t, url=d, style=s[0] if s else None) if d.startswith("http") else
        InlineKeyboardButton(text=t, callback_data=d, style=s[0] if s else None) for t, d, *s in row]
        for row in rows if row])


def bar(part: float, total: float, width: int = 10) -> str:
    full = max(0, min(width, round(width * part / total))) if total else 0
    return "▰" * full + "▱" * (width - full)


async def married_elsewhere(user_id: int, chat_id: int) -> str:
    """Брака в этом чате нет, а в других есть: «В браке в другом чате: CRUISE». Иначе «Не в браке»."""
    titles = [esc((m["title"] or "чат")[:24]) for m in await store.marriages_of(user_id) if m["chat_id"] != chat_id]
    if not titles:
        return "Не в браке"
    return ("В браке в другом чате: " if len(titles) == 1 else "В браке в других чатах: ") + ", ".join(titles[:3])


def _family_short(fam, single: str = "Не в браке") -> list[str]:
    """Семья в этом чате: брак, дом, дети, животные. single: что писать, если брака в этом чате нет."""
    from bot.economy import life
    first = (f"💍 {life.married_word(esc(fam.spouse['name']))} · {life.days_since(fam.since)} дн." if fam.spouse
             else f"💍 {single}")
    first += f" · {fam.house['emoji']} {fam.house['name']}" if fam.house else " · без дома"
    rest = [" · ".join(esc(life.kid_line(k)) for k in fam.kids)] if fam.kids else []
    rest += [" · ".join(esc(life.animal_line(a)) for a in fam.animals)] if fam.animals else []
    return [first, *rest]


async def family_all_lines(user_id: int) -> list[str]:
    """Для профиля в личке: браки во всех чатах, дом и животные."""
    from bot.economy import life
    w = await store.wallet(user_id)
    house = catalog.HOUSES.get(w["house"])
    lines = []
    for m in await store.marriages_of(user_id):
        kids = await store.chat_kids(m["chat_id"], user_id, m["spouse"])
        lines.append(f"💍 {life.married_word(esc(m['spouse_name'] or 'кем-то'))} · {esc((m['title'] or 'чат')[:24])} · "
                     f"{life.days_since(m['since'])} дн." + (f" · 👶 {len(kids)}" if kids else ""))
    if not lines:
        lines.append("💍 Не в браке")
    lines.append(f"🏠 {house['emoji']} {house['name']}" if house else "🏠 Без дома")
    animals = await store.animals_of(user_id)
    if animals:
        lines.append(" · ".join(esc(life.animal_line(a)) for a in animals))
    return lines


async def chat_ranks_lines(user_id: int) -> list[str]:
    """Ранги человека в чатах, где он пишет: для профиля."""
    rows = await store.my_chat_ranks(user_id, limit=3)
    if not rows:
        return ["🏅 Ранги в чатах: пока нет, пиши в чатах с ботом"]
    return ["🏅 <b>Ранги в чатах:</b>"] + [f"   • {esc(r['title'] or 'чат')[:30]}: {r['level']} · "
                                          f"{catalog.title_for(r['level'])}" for r in rows]


async def profile_values(user: User, chat_id: int = 0) -> dict:
    """Подстановки для карточек профиля (шаблоны eco_profile и eco_card, меняются в админке)."""
    from bot import db
    from bot.economy import life
    name = name_of(user)
    w = await store.wallet(user.id, name)
    lvl = w["level"]
    lo, hi = catalog.xp_for(lvl), catalog.xp_for(lvl + 1)
    fam = await life.family(user.id, chat_id, name)
    perks = await db.get_perks(user.id)
    vals = {"ник": mention(user.id, name), "деньги": catalog.money(w["coins"]), "уровень": lvl,
            "звание": catalog.title_for(lvl), "место": await store.global_place(user.id),
            "прогресс": f"{bar(w['xp'] - lo, hi - lo, 8)} {w['xp'] - lo}/{hi - lo}",
            "бонус": (f"можно забрать 🎁 (+{catalog.money(service.next_bonus(w['streak'] if w['bonus_day'] else 0, lvl))})"
                      if service.bonus_ready(w) else f"забран ✅, серия {w['streak']} дн."),
            "семья": ("\n".join(f"   {line}" if i else line for i, line in enumerate(
                _family_short(fam, "" if fam.spouse else await married_elsewhere(user.id, chat_id)))) if chat_id
                      else "\n".join(await family_all_lines(user.id))),
            "плюшки": catalog.perks_text(catalog.perks_for(lvl)),
            "ранги": "\n".join(await chat_ranks_lines(user.id)),
            "ник_навсегда": "✨ Свой ник: навсегда ✅" if perks and perks["look_forever"] else ""}
    tips = []
    if not w["sticker"]:
        tips.append("💡 Стикер профиля не стоит: поставь в 🎨 Оформление, его увидят все в чате")
    if not (perks and perks["look_forever"]):
        tips.append("💡 Ник обычный: сделай свой с премиум-эмодзи в 🎨 Оформление")
    vals["подсказки"] = "\n".join(tips)
    from bot.economy import work
    vals["работа"] = await work.status(user.id)
    if chat_id:
        r = await store.chat_rank(chat_id, user.id, name)
        place, total = await store.chat_rank_place(chat_id, user.id)
        clo, chi = catalog.xp_for(r["level"]), catalog.xp_for(r["level"] + 1)
        vals.update({"ранг": r["level"], "звание_ранга": catalog.title_for(r["level"]),
                     "место_в_чате": f" · {place} место из {total}" if r["xp"] else "",
                     "прогресс_ранга": f"{bar(r['xp'] - clo, chi - clo)} {r['xp'] - clo}/{chi - clo}"})
    return vals


def _tidy(text: str) -> str:
    """Пустые подстановки не оставляют лишних пустых строк."""
    import re
    return re.sub(r"\n{3,}", "\n\n", text).strip()


async def profile_text(user: User) -> str:
    from bot.services import texts
    return _tidy(await texts.render("eco_profile", **await profile_values(user)))


async def sticker_of(user_id: int) -> str:
    return (await store.wallet(user_id))["sticker"]


async def rank_card(chat_id: int, user: User) -> str:
    """Для чата: ранг в этом чате, общий уровень, деньги и семья (шаблон eco_card)."""
    from bot.services import texts
    return _tidy(await texts.render("eco_card", **await profile_values(user, chat_id)))


def card_allowed(chat_id: int, user_id: int) -> bool:
    """Защита от спама карточками в чате."""
    now = time.time()
    if now - _card_seen.get((chat_id, user_id), 0) < CARD_COOLDOWN:
        return False
    _card_seen[(chat_id, user_id)] = now
    if len(_card_seen) > 5000:
        _card_seen.clear()
    return True


TOPS = {"rich": "💵 <b>Богачи чата</b>", "ranks": "🏅 <b>Ранги этого чата</b>",
        "global": "🌍 <b>Общий топ: все чаты с ботом</b>"}


async def top_text(chat_id: int, kind: str) -> str:
    """rich: монеты среди людей чата; ranks: ранг в этом чате; global: общий уровень во всех чатах."""
    rows = await {"rich": store.rich_top, "ranks": store.chat_rank_top}[kind](chat_id) if kind != "global" \
        else await store.global_top()
    title = TOPS[kind]
    if not rows:
        return f"{title}\n\nПока пусто. Пишите в чат, монеты и опыт капают сами."
    lines = [title, ""]
    for i, r in enumerate(rows):
        place = MEDALS[i] if i < 3 else f"{i + 1}."
        value = catalog.money(r["coins"]) if kind == "rich" else f"{r['level']} · {catalog.title_for(r['level'])}"
        lines.append(f"{place} {mention(r['user_id'], r['name'])}: <b>{value}</b>")
    return "\n".join(lines)


async def marriages_text(chat_id: int | None) -> str:
    """Топ браков: самые долгие в чате или во всех чатах, с детьми."""
    from bot.economy import life
    rows = await store.marriages_top(chat_id)
    title = "💍 <b>Самые крепкие браки чата</b>" if chat_id else "🌍 <b>Самые крепкие браки</b> во всех чатах"
    if not rows:
        return f"{title}\n\nПока никто не женат. Сделай предложение: /marry ответом на сообщение"
    lines = [title, ""]
    for i, r in enumerate(rows):
        place = MEDALS[i] if i < 3 else f"{i + 1}."
        where = f" · {esc((r['title'] or 'чат')[:20])}" if not chat_id else ""
        kids = f" · 👶 {r['kids']}" if r["kids"] else ""
        lines.append(f"{place} {mention(r['a'], r['a_name'])} 💞 {mention(r['b'], r['b_name'])}{where}\n"
                     f"      ⏳ {life.days_since(r['since'])} дн.{kids}")
    return "\n".join(lines)


TOPS_KB_ROWS = [[("🏅 Ранги чата", "eco:ranks"), ("🌍 Общий топ", "eco:global")],
                [("💍 Браки чата", "eco:marr"), ("💞 Браки везде", "eco:marrg")],
                [("💵 Богачи", "eco:rich"), ("🎲 Кости", "eco:dice")],
                [("💜 Репутация", "gm:rep_top"), ("🧠 Викторина", "gm:quiz_top")]]


EARN_TEXT = (
    "💡 <b>Как заработать 💵</b>\n\n"
    "💬 <b>Общайся в чатах</b>, где есть {bot}: за сообщения капают 💵 и опыт (не чаще 2 раз в минуту, "
    "короткие ок и + не считаются).\n"
    "🎁 <b>Бонус дня</b>: напиши в чате <b>бонус</b> или нажми кнопку в профиле. Каждый день подряд бонус больше, "
    f"от {catalog.money(catalog.BONUS_BASE)} до {catalog.money(catalog.BONUS_MAX)}.\n"
    "🆙 <b>Новый уровень</b>: за каждый уровень награда, чем выше уровень, тем больше.\n"
    "🎲 <b>Кости</b>: ответь в чате на сообщение соперника <b>/dice 1000</b>. У кого на кубике больше, тот забирает банк.\n"
    "💸 <b>Подарки</b>: друзья могут передать 💵: ответом <b>/give 1000</b>.\n"
    "💳 <b>Пополнить</b>: звёздами Telegram или криптой (USDT), если не хочется ждать.\n\n"
    "🏅 <b>Самые активные недели</b>: в воскресенье вечером топ-3 по сообщениям в каждом чате получают "
    f"{catalog.num(catalog.WEEKLY_PRIZES[0])}, {catalog.num(catalog.WEEKLY_PRIZES[1])} и "
    f"{catalog.money(catalog.WEEKLY_PRIZES[2])}.\n\n"
    "🎖 <b>Плюшки ранга</b>: чем выше уровень, тем выгоднее.\n"
    + "\n".join(f"• {lvl} ур. {catalog.title_for(lvl)}: {catalog.perks_text(catalog.perks_for(lvl))}"
                for lvl, *_ in catalog.RANK_PERKS[1:]) + "\n\n"
    "🏠 <b>На что тратить</b>: свадьба, дом, дети, животные, свой ник навсегда. Магазин: /shop в чате или "
    "🏠 Жизнь в профиле.\n"
    "Всё общее: один кошелёк и одна семья во всех чатах."
)
