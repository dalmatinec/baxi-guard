"""/settings → карточка чата → 👮 Модерация и 🎮 Игры. Здесь только основные настройки: что включено, лимиты,
сроки, действия. Тексты админ чата не видит и не меняет, их меняет владелец в /admin → 👮 Модерация.
Значения переключаются нажатием по кругу. Доступ как ко всем настройкам чата (handlers/chatadmin.can_manage)."""

import time

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import db
from bot.handlers.chatadmin import _guard, _kb, _show, can_manage
from bot.moderation import logic, rights, store
from bot.moderation.autoprotect import words
from bot.textutil import esc, short

router = Router(name="moderation-settings")


class MmEdit(StatesGroup):
    words = State()
    domains = State()
    log_chat = State()


ON = lambda v: "✅" if v else "❌"   # noqa: E731
CYCLES = {
    "warn_limit": [2, 3, 4, 5], "warn_action": logic.WARN_ACTIONS, "warn_ttl": [7, 30, 90, 0],
    "fwd_limit": [2, 3, 5], "fwd_mute": [1800, 3600, 86400],
    "spam_action": ["delete", "warn", "mute", "ban"], "spam_newbie_h": [0, 24, 72],
    "stop_action": ["delete", "warn", "mute"], "flood_mute": [600, 1800, 3600], "attack_min": [15, 30, 60],
    "notice_ttl": [0, 15, 30, 60],
}
ACTION_TEXT = {"delete": "удалить", "warn": "удалить + пред", "mute": "удалить + мут 1 ч", "ban": "удалить + бан"}
BOOLS = {"fwd_on", "spam_on", "spam_links", "stop_on", "flood_on", "attack_auto", "svc_join", "svc_left", "svc_pin",
         "svc_photo", "svc_title", "game_roul", "game_shoot", "trig_reply"}
SVC = [("svc_join", "Вошёл"), ("svc_left", "Вышел"), ("svc_pin", "Закрепил"), ("svc_photo", "Фото чата"),
       ("svc_title", "Название")]


def _secs(v: int) -> str:
    return logic.span(int(v))


async def _today(chat_id: int) -> str:
    start = time.time() - (time.time() % 86400)
    async with db.conn().execute("SELECT kind, COUNT(*) FROM mod_actions WHERE chat_id = ? AND ts >= ? GROUP BY kind",
                                 (chat_id, start)) as cur:
        n = dict(await cur.fetchall())
    return f"{n.get('mute', 0)} мут. · {n.get('ban', 0)} бан. · {n.get('del', 0)} удалено"


async def main(target, bot: Bot, cid: int) -> None:
    c = await store.settings(cid)
    chat = await db.get_chat(cid)
    title = (chat["title"] if chat else "") or str(cid)
    rights.forget(cid, bot.id)
    marks = []
    for right, label in ((rights.DELETE, "удаление"), (rights.RESTRICT, "блокировка"), (rights.PIN, "закреп")):
        marks.append(f"{ON(await rights.bot_can(bot, cid, right))} {label}")
    text = (f"👮 <b>Модерация</b> · {esc(short(title, 40))}\n\n"
            f"Права бота: {' '.join(marks)}\n"
            f"Предупреждения: {c['warn_limit']}, затем {logic.WARN_ACTION_TEXT[c['warn_action']]}\n"
            f"Сегодня: {await _today(cid)}")
    rows = [
        [(f"{ON(c['spam_on'])} Антиспам", f"mm:s:{cid}:spam"), (f"{ON(c['stop_on'])} Стоп-слова", f"mm:s:{cid}:stop")],
        [(f"{ON(c['fwd_on'])} Пересылки", f"mm:s:{cid}:fwd"), (f"{ON(c['flood_on'])} Антифлуд", f"mm:s:{cid}:flood")],
        [(f"{ON(any(c[k] for k, _ in SVC))} Служебные", f"mm:s:{cid}:svc"),
         (f"{ON(c['attack_auto'] or float(c['attack_until']) > time.time())} Режим атаки", f"mm:s:{cid}:attack")],
        [("⚠️ Предупреждения", f"mm:s:{cid}:warn"), ("📋 Белый список", f"mm:s:{cid}:wl")],
        [("📜 Журнал", f"mm:s:{cid}:log"), ("⬅️ К чату", f"mc:o:{cid}")],
    ]
    await _show(target, text, _kb(rows))


async def section(target, bot: Bot, cid: int, sec: str) -> None:
    c = await store.settings(cid)
    back = [("⬅️ Модерация", f"mm:o:{cid}")]
    t, cy = f"mm:t:{cid}:", f"mm:c:{cid}:"
    if sec == "spam":
        domains = c.get("spam_domains", [])
        text = ("🧹 <b>Антиспам</b>\n\nУдаляю у всех, кроме админов и белого списка: приглашения, кнопки-ссылки, "
                "скам (номера карт, кошельки, типовые фразы) и ссылки на сайты.\n"
                f"Действие: <b>{ACTION_TEXT[c['spam_action']]}</b>\n"
                f"Новичкам строже: <b>{'выкл' if not c['spam_newbie_h'] else str(c['spam_newbie_h']) + ' ч'}</b>, "
                "любая ссылка удаляется\n"
                f"Разрешённые сайты: <b>{esc(', '.join(domains)) or 'нет'}</b>")
        rows = [[(f"{ON(c['spam_on'])} Включён", t + "spam_on"), (f"⚡ {ACTION_TEXT[c['spam_action']]}", cy + "spam_action")],
                [(f"{ON(c.get('spam_links', True))} Ссылки всем", t + "spam_links"),
                 (f"👶 Новички: {c['spam_newbie_h'] or 'выкл'}{' ч' if c['spam_newbie_h'] else ''}", cy + "spam_newbie_h")],
                [("🌐 Разрешённые сайты", f"mm:dom:{cid}"),
                 (f"🔕 Уведомления: {_secs(c['notice_ttl']) if c['notice_ttl'] else 'не убирать'}", cy + "notice_ttl")],
                back]
    elif sec == "stop":
        items = await words.words(cid)
        text = (f"🚫 <b>Стоп-слова</b> · {len(items)}\n\nЛовлю и обходы: регистр, латиница вместо русских букв, "
                "точки между буквами, повторы букв. Проверяю и исправленные сообщения.\n"
                f"Действие: <b>{ACTION_TEXT[c['stop_action']]}</b>\n\nНажми на слово, чтобы убрать.")
        rows = [[(f"{ON(c['stop_on'])} Включены", t + "stop_on"), (f"⚡ {ACTION_TEXT[c['stop_action']]}", cy + "stop_action")],
                [("➕ Добавить слова", f"mm:sw:{cid}")]]
        rows += [[(short(w, 18), f"mm:swd:{cid}:{i}") for i, w in enumerate(items[k:k + 3], k)]
                 for k in range(0, min(len(items), 30), 3)]
        rows.append(back)
    elif sec == "fwd":
        people = await store.people_list(cid, "fwd")
        text = ("📨 <b>Пересылки</b>\n\nУдаляю любые пересылки: из избранного, групп, каналов, от ботов и людей. "
                "Админов и тех, кому разрешено, не трогаю.\n"
                f"На {c['fwd_limit']}-й пересылке за сутки мут на <b>{_secs(c['fwd_mute'])}</b>\n"
                f"Разрешено: <b>{len(people)}</b> (в чате: +пересылка или /fwd ответом)")
        rows = [[(f"{ON(c['fwd_on'])} Включено", t + "fwd_on"), (f"🔢 Лимит: {c['fwd_limit']}", cy + "fwd_limit")],
                [(f"🔇 Мут: {_secs(c['fwd_mute'])}", cy + "fwd_mute")]]
        rows += await _people_rows(cid, "fwd", people)
        rows.append(back)
    elif sec == "flood":
        text = ("🌊 <b>Антифлуд</b>\n\nБольше 5 сообщений за 10 секунд или 3 одинаковых подряд: мут.\n"
                f"Срок мута: <b>{_secs(c['flood_mute'])}</b>")
        rows = [[(f"{ON(c['flood_on'])} Включён", t + "flood_on"), (f"🔇 Мут: {_secs(c['flood_mute'])}", cy + "flood_mute")],
                back]
    elif sec == "svc":
        text = "🧽 <b>Служебные сообщения</b>\n\nКакие удалять. Приветствие бота работает как обычно."
        rows = [[(f"{ON(c[k])} {label}", t + k) for k, label in SVC[i:i + 2]] for i in range(0, len(SVC), 2)] + [back]
    elif sec == "attack":
        active = float(c["attack_until"]) > time.time()
        text = ("🛡 <b>Режим атаки</b>\n\nПока включён, каждого нового участника сразу удаляю. Включается в чате "
                f"командой /attack, выключается /attack off или сам через <b>{c['attack_min']} мин</b>.\n"
                f"Сейчас: <b>{'включён' if active else 'выключен'}</b>\n"
                "Сам при набеге: больше 10 входов за минуту.")
        rows = [[(f"{ON(c['attack_auto'])} Сам при набеге", t + "attack_auto"),
                 (f"⏳ На {c['attack_min']} мин", cy + "attack_min")], back]
    elif sec == "warn":
        ttl = f"{c['warn_ttl']} дн" if c["warn_ttl"] else "никогда"
        text = (f"⚠️ <b>Предупреждения</b>\n\n{c['warn_limit']} преда, затем "
                f"<b>{logic.WARN_ACTION_TEXT[c['warn_action']]}</b>. Сгорают через <b>{ttl}</b>.")
        rows = [[(f"🔢 Лимит: {c['warn_limit']}", cy + "warn_limit"),
                 (f"⚡ {logic.WARN_ACTION_TEXT[c['warn_action']]}", cy + "warn_action")],
                [(f"⏳ Сгорают: {ttl}", cy + "warn_ttl")], back]
    elif sec == "wl":
        people = await store.people_list(cid, "wl")
        text = (f"📋 <b>Белый список</b> · {len(people)}\n\nАвтозащита этих людей не трогает. Добавить в чате: "
                "/wl ответом, @username или ID. Нажми на человека, чтобы убрать.")
        rows = await _people_rows(cid, "wl", people) + [back]
    elif sec == "log":
        async with db.conn().execute("SELECT * FROM mod_actions WHERE chat_id = ? ORDER BY ts DESC LIMIT 12",
                                     (cid,)) as cur:
            rows_db = await cur.fetchall()
        icons = {"mute": "🔇", "unmute": "🔊", "warn": "⚠️", "unwarn": "↩️", "ban": "🚫", "unban": "✅", "kick": "👋",
                 "del": "🧹", "pin": "📌", "unpin": "📌"}
        lines = []
        for r in rows_db:
            who = await store.name_of(cid, r["user_id"]) if r["user_id"] else ""
            by = "авто" if not r["by_id"] else (await store.name_of(cid, r["by_id"]) or "админ")
            lines.append(f"{time.strftime('%d.%m %H:%M', time.localtime(r['ts']))} · {icons.get(r['kind'], '•')} "
                         f"{esc(short(who, 20))}{' · ' + esc(short(r['reason'], 20)) if r['reason'] else ''} · {esc(by)}")
        text = ("📜 <b>Журнал</b>\n\n" + ("\n".join(lines) or "пока пусто") +
                f"\n\nКанал для журнала: <b>{c['log_chat'] or 'не задан'}</b>")
        rows = [[("📤 Канал для журнала", f"mm:lc:{cid}")], back]
    else:
        return await main(target, bot, cid)
    await _show(target, text, _kb(rows))


async def _people_rows(cid: int, kind: str, people) -> list:
    rows, row = [], []
    for p in people[:20]:
        name = await store.name_of(cid, p["user_id"]) or str(p["user_id"])
        row.append((f"❌ {short(name, 16)}", f"mm:pd:{cid}:{kind}:{p['user_id']}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    return rows + ([row] if row else [])


async def games(target, cid: int) -> None:
    c = await store.settings(cid)
    text = ("🎮 <b>Игры</b>\n\nИгры с записью. Открывает админ в чате: рулетка (/roul), перестрелка (/shoot), "
            "закрыть запись: стоп запись (/close), ход: рандом 6 (/rand 6).")
    rows = [[(f"{ON(c['game_roul'])} Рулетка", f"mm:t:{cid}:game_roul"),
             (f"{ON(c['game_shoot'])} Перестрелка", f"mm:t:{cid}:game_shoot")],
            [("⬅️ К чату", f"mc:o:{cid}")]]
    await _show(target, text, _kb(rows))


SECTION_OF = {"spam": "spam", "stop": "stop", "fwd": "fwd", "flood": "flood", "svc": "svc", "attack": "attack",
              "warn": "warn", "notice": "spam", "game": "games", "trig": "trig"}


def _section_for(key: str) -> str:
    return SECTION_OF.get(key.split("_")[0], "main")


async def _back_to(cb: CallbackQuery, bot: Bot, cid: int, key: str) -> None:
    sec = _section_for(key)
    if sec == "games":
        return await games(cb, cid)
    if sec == "trig":
        from bot.handlers.chatadmin import section as chat_section
        return await chat_section(cb, cid, "trig")
    await section(cb, bot, cid, sec)


# ---------- кнопки ----------

@router.callback_query(F.data.startswith(("mm:o:", "mm:s:", "mm:g:")))
async def cb_open(cb: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    parts = cb.data.split(":")
    cid = int(parts[2])
    if not await _guard(cb, bot, cid):
        return
    await state.clear()
    if parts[1] == "o":
        return await main(cb, bot, cid)
    if parts[1] == "g":
        return await games(cb, cid)
    await section(cb, bot, cid, parts[3])


@router.callback_query(F.data.startswith(("mm:t:", "mm:c:")))
async def cb_change(cb: CallbackQuery, bot: Bot) -> None:
    _, op, cid, key = cb.data.split(":", 3)
    cid = int(cid)
    if not await _guard(cb, bot, cid):
        return
    c = await store.settings(cid)
    if op == "t" and key in BOOLS:
        await store.set_setting(cid, key, not c.get(key, True if key == "spam_links" else False))
    elif op == "c" and key in CYCLES:
        await store.set_setting(cid, key, logic_next(CYCLES[key], c[key]))
    await _back_to(cb, bot, cid, key)


def logic_next(values: list, current):
    try:
        return values[(values.index(current) + 1) % len(values)]
    except ValueError:
        return values[0]


@router.callback_query(F.data.startswith("mm:pd:"))
async def cb_people_del(cb: CallbackQuery, bot: Bot) -> None:
    _, _, cid, kind, uid = cb.data.split(":")
    cid = int(cid)
    if not await _guard(cb, bot, cid):
        return
    await store.people_del(cid, int(uid), kind)
    await section(cb, bot, cid, kind)


@router.callback_query(F.data.startswith("mm:swd:"))
async def cb_word_del(cb: CallbackQuery, bot: Bot) -> None:
    _, _, cid, i = cb.data.split(":")
    cid = int(cid)
    if not await _guard(cb, bot, cid):
        return
    items = await words.words(cid)
    if int(i) < len(items):
        await words.remove(cid, items[int(i)])
    await section(cb, bot, cid, "stop")


PROMPTS = {
    "sw": (MmEdit.words, "➕ <b>Стоп-слова</b>\n\nПришли слова сообщением, каждое с новой строки.", "stop"),
    "dom": (MmEdit.domains, "🌐 <b>Разрешённые сайты</b>\n\nПришли домены через запятую или с новой строки, "
                            "например: <code>youtube.com, instagram.com</code>. Пришли 0, чтобы очистить.", "spam"),
    "lc": (MmEdit.log_chat, "📤 <b>Канал для журнала</b>\n\nДобавь бота в канал или чат админом и пришли его ID "
                            "(начинается с -100). Пришли 0, чтобы не слать.", "log"),
}


@router.callback_query(F.data.startswith(("mm:sw:", "mm:dom:", "mm:lc:")))
async def cb_prompt(cb: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    _, what, cid = cb.data.split(":")
    cid = int(cid)
    if not await _guard(cb, bot, cid):
        return
    st, text, back = PROMPTS[what]
    await state.set_state(st)
    await state.update_data(cid=cid, back=back)
    await _show(cb, text, _kb([[("Отмена", f"mm:s:{cid}:{back}")]]))


async def _after_input(message: Message, bot: Bot, state: FSMContext) -> int | None:
    data = await state.get_data()
    await state.clear()
    cid = data.get("cid")
    if cid is None or not await can_manage(bot, message.from_user.id, cid):
        return None
    return cid


@router.message(MmEdit.words, F.text)
async def on_words(message: Message, bot: Bot, state: FSMContext) -> None:
    cid = await _after_input(message, bot, state)
    if cid is None:
        return
    n = await words.add(cid, message.text.split("\n"))
    await message.answer(f"✅ Добавил слов: {n}")
    await section(message, bot, cid, "stop")


@router.message(MmEdit.domains, F.text)
async def on_domains(message: Message, bot: Bot, state: FSMContext) -> None:
    cid = await _after_input(message, bot, state)
    if cid is None:
        return
    raw = message.text.strip()
    items = [] if raw == "0" else [d.strip().lower().removeprefix("https://").removeprefix("http://").strip("/")
                                   for d in raw.replace("\n", ",").split(",") if d.strip()]
    await store.set_setting(cid, "spam_domains", items[:30])
    await section(message, bot, cid, "spam")


@router.message(MmEdit.log_chat, F.text)
async def on_log_chat(message: Message, bot: Bot, state: FSMContext) -> None:
    cid = await _after_input(message, bot, state)
    if cid is None:
        return
    raw = message.text.strip()
    if raw.lstrip("-").isdigit():
        await store.set_setting(cid, "log_chat", int(raw))
    await section(message, bot, cid, "log")
