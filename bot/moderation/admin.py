"""/admin → 👮 Модерация: только для владельца бота. Тексты всех новых фишек по группам, чаты, общие стоп-слова,
скам-фразы, журнал по всем чатам.

Экран текста показывает текущий текст целиком, его можно скопировать нажатием, и что встанет вместо каждой
подстановки. Владелец копирует, меняет слова, подстановки оставляет в фигурных скобках и присылает обратно."""

import time

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import config, db
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.moderation import texts
from bot.moderation.autoprotect import words
from bot.moderation.autoprotect.logic import DEFAULT_SCAM
from bot.textutil import esc, short, typed_tags

router = Router(name="moderation-admin")
BACK = ("⬅️ Модерация", "ma:menu")
GROUP_ICONS = {"Модерация": "👮", "Ошибки": "❓", "Пересылки": "📨", "Белый список": "📋", "Автозащита": "🛡",
               "Триггеры": "📝", "Должники": "💸", "Топы": "🥇", "Игры": "🎮", "Рулетка": "🎰", "Перестрелка": "🔫",
               "ФК": "♾", "Разделители": "➖"}


class MaEdit(StatesGroup):
    text = State()
    words = State()
    scam = State()


def _owner(user_id: int) -> bool:
    return user_id in config.OWNER_IDS


def _groups() -> list[str]:
    seen = []
    for group, *_ in texts.registry().values():
        if group not in seen:
            seen.append(group)
    return seen


@router.callback_query(F.data == "ma:menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    if not _owner(cb.from_user.id):
        return await cb.answer()
    await state.clear()
    start = time.time() - (time.time() % 86400)
    async with db.conn().execute("SELECT kind, COUNT(*) FROM mod_actions WHERE ts >= ? GROUP BY kind", (start,)) as cur:
        n = dict(await cur.fetchall())
    async with db.conn().execute("SELECT data FROM mod_settings") as cur:
        protected = sum(1 for (d,) in await cur.fetchall()
                        if any(f'"{k}": true' in d for k in ("fwd_on", "spam_on", "stop_on", "flood_on")))
    chats = len(await db.list_chats())
    text = ("👮 <b>Модерация</b>\n\n"
            f"Чатов с защитой: <b>{protected}</b> из {chats}\n"
            f"Сегодня: {n.get('mute', 0)} мутов · {n.get('ban', 0)} банов · {n.get('kick', 0)} киков · "
            f"{n.get('del', 0)} удалено")
    await show(cb, text, kb([
        [("✏️ Тексты", "ma:tx"), ("💬 Чаты", "ma:chats")],
        [("🚫 Общие стоп-слова", "ma:sw"), ("🧹 Скам-фразы", "ma:scam")],
        [("📜 Журнал", "ma:log"), BACK_MENU],
    ]))


# ---------- тексты ----------

@router.callback_query(F.data == "ma:tx")
async def cb_texts(cb: CallbackQuery, state: FSMContext) -> None:
    if not _owner(cb.from_user.id):
        return await cb.answer()
    await state.clear()
    reg = texts.registry()
    custom = 0
    buttons = []
    for i, group in enumerate(_groups()):
        keys = [k for k, v in reg.items() if v[0] == group]
        own = sum([1 for k in keys if await db.kv_get(k)])
        custom += own
        buttons.append((f"{GROUP_ICONS.get(group, '📝')} {group} · {len(keys)}{' ✏️' if own else ''}", f"ma:g:{i}"))
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    await show(cb, f"✏️ <b>Тексты</b>\n\nИзменено: {custom} из {len(reg)}. ✏️ значит в группе есть свои тексты.",
               kb(rows + [[BACK]]))


async def _group(cb: CallbackQuery, i: int) -> None:
    group = _groups()[i]
    rows = []
    for key, (g, title, _, _) in texts.registry().items():
        if g == group:
            rows.append([(("✏️ " if await db.kv_get(key) else "") + title, f"ma:t:{key}")])
    await show(cb, f"{GROUP_ICONS.get(group, '📝')} <b>{group}</b>\n\nНажми на текст, чтобы посмотреть и поменять.",
               kb(rows + [[("⬅️ Тексты", "ma:tx")]]))


@router.callback_query(F.data.startswith("ma:g:"))
async def cb_group(cb: CallbackQuery, state: FSMContext) -> None:
    if not _owner(cb.from_user.id):
        return await cb.answer()
    await state.clear()
    await _group(cb, int(cb.data[5:]))


async def text_screen(target, key: str, note: str = "") -> None:
    group, title, default, subs = texts.registry()[key]
    own = await db.kv_get(key)
    current = own or default
    legend = "\n".join(f"<code>{{{k}}}</code> → {v[1]}" for k, v in subs.items()) or "подстановок нет"
    text = (f"{note}✏️ <b>{title}</b> ({'свой' if own else 'стандартный'})\n\n"
            f"Сейчас стоит (нажми, чтобы скопировать):\n<pre>{esc(current)}</pre>\n\n"
            f"Что подставится:\n{legend}\n\n"
            f"Как увидят в чате:\n{texts.sample(key, current)}\n\n"
            "<i>Скопируй, поменяй слова, подстановки оставь в фигурных скобках и пришли сюда. "
            "Строка с пустой подстановкой пропадёт сама.</i>")
    rows = ([[("↩️ Стандартный", f"ma:tr:{key}")]] if own else []) + [[("⬅️ " + group, f"ma:g:{_groups().index(group)}")]]
    await show(target, text, kb(rows))


@router.callback_query(F.data.startswith(("ma:t:", "ma:tr:")))
async def cb_text(cb: CallbackQuery, state: FSMContext) -> None:
    if not _owner(cb.from_user.id):
        return await cb.answer()
    reset = cb.data.startswith("ma:tr:")
    key = cb.data[6:] if reset else cb.data[5:]
    if key not in texts.registry():
        return await cb.answer()
    if reset:
        await db.kv_set(key, "")
    await state.set_state(MaEdit.text)
    await state.update_data(key=key)
    await text_screen(cb, key, "↩️ Вернул стандартный\n\n" if reset else "")


@router.message(MaEdit.text, F.text)
async def on_text(message: Message, state: FSMContext) -> None:
    if not _owner(message.from_user.id):
        return
    key = (await state.get_data()).get("key")
    if key not in texts.registry():
        return await state.clear()
    await db.kv_set(key, typed_tags(message.html_text)[:2000])
    await text_screen(message, key, "✅ Сохранил\n\n")


# ---------- чаты ----------

@router.callback_query(F.data == "ma:chats")
async def cb_chats(cb: CallbackQuery) -> None:
    if not _owner(cb.from_user.id):
        return await cb.answer()
    chats = [c for c in await db.list_chats() if c["approved"]]
    rows = [[(f"💬 {short(c['title'] or str(c['chat_id']), 40)}", f"mm:o:{c['chat_id']}")] for c in chats[:40]]
    await show(cb, "💬 <b>Чаты</b>\n\nНастройки модерации чата, те же, что видит его админ.", kb(rows + [[BACK]]))


# ---------- общие стоп-слова и скам-фразы ----------

@router.callback_query(F.data.startswith(("ma:sw", "ma:swd:")))
async def cb_words(cb: CallbackQuery, state: FSMContext) -> None:
    if not _owner(cb.from_user.id):
        return await cb.answer()
    items = await words.words(0)
    if cb.data.startswith("ma:swd:"):
        i = int(cb.data[7:])
        if i < len(items):
            await words.remove(0, items[i])
        items = await words.words(0)
    elif cb.data == "ma:swa":
        await state.set_state(MaEdit.words)
        return await show(cb, "➕ Пришли слова сообщением, каждое с новой строки. Они будут работать во всех чатах, "
                              "где включены стоп-слова.", kb([[("Отмена", "ma:sw")]]))
    await state.clear()
    rows = [[("➕ Добавить", "ma:swa")]]
    rows += [[(short(w, 18), f"ma:swd:{i}") for i, w in enumerate(items[k:k + 3], k)] for k in range(0, min(len(items), 45), 3)]
    await show(cb, f"🚫 <b>Общие стоп-слова</b> · {len(items)}\n\nРаботают во всех чатах, где включены стоп-слова, "
                   "вместе со словами самого чата. Нажми на слово, чтобы убрать.", kb(rows + [[BACK]]))


@router.message(MaEdit.words, F.text)
async def on_words(message: Message, state: FSMContext) -> None:
    if not _owner(message.from_user.id):
        return
    await state.clear()
    n = await words.add(0, message.text.split("\n"))
    await message.answer(f"✅ Добавил слов: {n}", reply_markup=kb([[("🚫 Общие стоп-слова", "ma:sw")]]))


@router.callback_query(F.data.startswith(("ma:scam", "ma:scr")))
async def cb_scam(cb: CallbackQuery, state: FSMContext) -> None:
    if not _owner(cb.from_user.id):
        return await cb.answer()
    if cb.data == "ma:scr":
        await db.kv_set("mod_scam", "")
    items = await words.scam_phrases()
    await state.set_state(MaEdit.scam)
    own = bool(await db.kv_get("mod_scam"))
    await show(cb, "🧹 <b>Скам-фразы</b> (" + ("свои" if own else "стандартные") + ")\n\nАнтиспам удаляет сообщения "
                   "с этими фразами. Номера карт и крипто-кошельки ловятся всегда.\n\n"
                   f"Сейчас (нажми, чтобы скопировать):\n<pre>{esc(chr(10).join(items))}</pre>\n\n"
                   "<i>Чтобы поменять, пришли весь список заново, каждая фраза с новой строки.</i>",
               kb(([[("↩️ Стандартные", "ma:scr")]] if own else []) + [[BACK]]))


@router.message(MaEdit.scam, F.text)
async def on_scam(message: Message, state: FSMContext) -> None:
    if not _owner(message.from_user.id):
        return
    await state.clear()
    items = [p.strip().lower() for p in message.text.split("\n") if p.strip()]
    await db.kv_set("mod_scam", "\n".join(items) if items != DEFAULT_SCAM else "")
    await message.answer(f"✅ Скам-фраз: {len(items)}", reply_markup=kb([[("🧹 Скам-фразы", "ma:scam")], [BACK]]))


# ---------- журнал ----------

@router.callback_query(F.data == "ma:log")
async def cb_log(cb: CallbackQuery) -> None:
    if not _owner(cb.from_user.id):
        return await cb.answer()
    async with db.conn().execute("SELECT * FROM mod_actions ORDER BY ts DESC LIMIT 20") as cur:
        rows = await cur.fetchall()
    titles = {c["chat_id"]: c["title"] for c in await db.list_chats(active_only=False)}
    icons = {"mute": "🔇", "unmute": "🔊", "warn": "⚠️", "unwarn": "↩️", "ban": "🚫", "unban": "✅", "kick": "👋",
             "del": "🧹", "pin": "📌", "unpin": "📌"}
    lines = [f"{time.strftime('%d.%m %H:%M', time.localtime(r['ts']))} · {icons.get(r['kind'], '•')} "
             f"{esc(short(titles.get(r['chat_id'], ''), 18))}{' · ' + esc(short(r['reason'], 24)) if r['reason'] else ''}"
             for r in rows]
    await show(cb, "📜 <b>Журнал всех чатов</b>\n\n" + ("\n".join(lines) or "пока пусто"), kb([[BACK]]))
