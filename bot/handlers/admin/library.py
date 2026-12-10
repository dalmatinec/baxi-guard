"""Админка → 🗂 Фразы, стикеры → 📁 Заготовки: свои песни, музыка файлом, фото, видео, гифки, файлы, голосовые, стикеры и тексты.
Сохраняешь один раз (присылаешь боту в личку), потом отправляешь в любой чат от имени бота. Только владелец.

Хранится в kv «library» списком {"id", "kind", "file_id", "caption", "title"}: по file_id Telegram отдаёт файл
снова сколько угодно раз, исходное сообщение можно удалить. Отправить можно из самих заготовок (выбор чата)
или из Чаты → чат → 🗣 Написать от бота → 📁 Из заготовок (сразу в этот чат)."""

import json
import uuid

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import db
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.textutil import esc, short

router = Router(name="admin-library")
ICON = {"audio": "🎵", "voice": "🎙", "photo": "🖼", "video": "🎬", "animation": "🎞", "document": "📄",
        "sticker": "🩷", "video_note": "⏺", "text": "💬"}
NAMES = {"audio": "Музыка", "voice": "Голосовое", "photo": "Фото", "video": "Видео", "animation": "Гифка",
         "document": "Файл", "sticker": "Стикер", "video_note": "Кружок", "text": "Текст"}
LIMIT = 100


class LibEdit(StatesGroup):
    add = State()
    title = State()


async def load() -> list[dict]:
    try:
        return json.loads(await db.kv_get("library", "[]") or "[]")
    except ValueError:
        return []


async def save(items: list[dict]) -> None:
    await db.kv_set("library", json.dumps(items, ensure_ascii=False))


def _find(items: list[dict], item_id: str) -> dict | None:
    return next((x for x in items if x["id"] == item_id), None)


def from_message(message: Message) -> dict | None:
    """Сообщение → заготовка (что прислали, file_id, подпись) или None, если такое не поддерживаем."""
    caption = message.html_text if (message.caption or message.text) else ""
    if message.audio:
        a = message.audio
        title = " - ".join(x for x in (a.performer, a.title) if x) or a.file_name or "Трек"
        return {"kind": "audio", "file_id": a.file_id, "caption": caption, "title": title}
    for kind in ("voice", "video", "animation", "document", "sticker", "video_note"):
        obj = getattr(message, kind)
        if obj:
            title = getattr(obj, "file_name", None) or (message.caption or "")[:40] or NAMES[kind]
            return {"kind": kind, "file_id": obj.file_id, "caption": caption, "title": title}
    if message.photo:
        return {"kind": "photo", "file_id": message.photo[-1].file_id, "caption": caption,
                "title": (message.caption or "")[:40] or "Фото"}
    if message.text:
        return {"kind": "text", "file_id": "", "caption": message.html_text, "title": message.text[:40]}
    return None


async def send_item(bot: Bot, chat_id: int, item: dict):
    """Отправляет заготовку. Подпись с премиум-эмодзи и форматированием как была."""
    kind, fid, cap = item["kind"], item["file_id"], item.get("caption") or None
    if kind == "text":
        return await bot.send_message(chat_id, cap or item["title"], parse_mode="HTML")
    if kind in ("sticker", "video_note"):
        send = bot.send_sticker if kind == "sticker" else bot.send_video_note
        return await send(chat_id, fid)
    send = {"audio": bot.send_audio, "voice": bot.send_voice, "photo": bot.send_photo, "video": bot.send_video,
            "animation": bot.send_animation, "document": bot.send_document}[kind]
    return await send(chat_id, fid, caption=cap, parse_mode="HTML")


def _label(item: dict) -> str:
    return f"{ICON.get(item['kind'], '📁')} {short(item['title'], 40)}"


def _grid(btns: list) -> list:
    """Короткие названия по 2 в ряд, если есть длинные, по одной, чтобы ничего не обрезалось."""
    per = 2 if all(len(b[0]) <= 18 for b in btns) else 1
    return [btns[i:i + per] for i in range(0, len(btns), per)]


async def _menu(target, state: FSMContext) -> None:
    await state.clear()
    items = await load()
    rows = _grid([(_label(x), f"lib:i:{x['id']}") for x in items])
    rows += [[("➕ Добавить", "lib:add")], [("⬅️ Фразы, стикеры", "ph:menu"), BACK_MENU]]
    text = ("📁 <b>Заготовки</b>\n\n"
            "Песни, музыка файлом, фото, видео, гифки, файлы, голосовые, стикеры и тексты. Сохраняешь один раз, "
            "потом отправляешь в любой чат от имени бота.\n\n"
            + (f"Сохранено: <b>{len(items)}</b>" if items else "Пока пусто. Жми ➕ Добавить"))
    await show(target, text, kb(rows))


@router.callback_query(F.data == "lib:menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    await _menu(cb, state)


@router.callback_query(F.data == "lib:add")
async def cb_add(cb: CallbackQuery, state: FSMContext) -> None:
    if len(await load()) >= LIMIT:
        return await cb.answer(f"Больше {LIMIT} заготовок нельзя, удали ненужные", show_alert=True)
    await state.set_state(LibEdit.add)
    await cb.answer()
    await show(cb, "➕ Пришли сюда, что сохранить: песню или любой аудиофайл, фото, видео, гифку, файл, голосовое, "
                   "стикер, кружок или текст. Подпись с премиум-эмодзи сохранится.\n\n"
                   "Можно несколько подряд, каждое станет отдельной заготовкой.",
               kb([[("✅ Готово", "lib:menu")]]))


@router.message(LibEdit.add)
async def on_add(message: Message, state: FSMContext) -> None:
    item = from_message(message)
    if not item:
        return await message.answer("Такое сохранить не могу. Пришли аудио, фото, видео, гифку, файл, голосовое, "
                                    "стикер, кружок или текст")
    items = await load()
    if len(items) >= LIMIT:
        return await message.answer(f"Больше {LIMIT} заготовок нельзя, удали ненужные")
    item["id"] = uuid.uuid4().hex[:10]
    item["title"] = item["title"].strip()[:60] or NAMES[item["kind"]]
    items.append(item)
    await save(items)
    await message.answer(f"✅ Сохранил: {esc(_label(item))}\nМожно ещё или ✅ Готово",
                         reply_markup=kb([[("✏️ Название", f"lib:t:{item['id']}"), ("✅ Готово", "lib:menu")]]))


async def _item(target, item: dict, back: str = "lib:menu") -> None:
    cap = item.get("caption") or ""
    text = (f"{ICON.get(item['kind'], '📁')} <b>{esc(item['title'])}</b>\n{NAMES.get(item['kind'], '')}"
            + (f"\n\nПодпись: {cap[:300]}" if cap and item["kind"] != "text" else ""))
    await show(target, text, kb([
        [("📤 Отправить в чат", f"lib:to:{item['id']}"), ("👁 Показать", f"lib:p:{item['id']}")],
        [("✏️ Название", f"lib:t:{item['id']}"), ("🗑 Удалить", f"lib:d:{item['id']}", "danger")],
        [("⬅️ Заготовки", back), BACK_MENU],
    ]))


@router.callback_query(F.data.startswith("lib:i:"))
async def cb_item(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    item = _find(await load(), cb.data[6:])
    if not item:
        return await cb.answer("Заготовки уже нет", show_alert=True)
    await cb.answer()
    await _item(cb, item)


@router.callback_query(F.data.startswith("lib:p:"))
async def cb_preview(cb: CallbackQuery, bot: Bot) -> None:
    item = _find(await load(), cb.data[6:])
    if not item:
        return await cb.answer("Заготовки уже нет", show_alert=True)
    await cb.answer()
    try:
        await send_item(bot, cb.from_user.id, item)
    except Exception as exc:
        await cb.message.answer(f"Не открылось: {esc(str(exc)[:200])}")


@router.callback_query(F.data.startswith("lib:t:"))
async def cb_title(cb: CallbackQuery, state: FSMContext) -> None:
    item = _find(await load(), cb.data[6:])
    if not item:
        return await cb.answer("Заготовки уже нет", show_alert=True)
    await state.set_state(LibEdit.title)
    await state.update_data(lib_id=item["id"])
    await cb.answer()
    await show(cb, f"✏️ Новое название для {esc(item['title'])}? Его видишь только ты, в чат оно не уходит.",
               kb([[("Отмена", f"lib:i:{item['id']}")]]))


@router.message(LibEdit.title, F.text)
async def on_title(message: Message, state: FSMContext) -> None:
    item_id = (await state.get_data()).get("lib_id")
    items = await load()
    item = _find(items, item_id or "")
    await state.clear()
    if not item:
        return await message.answer("Заготовки уже нет")
    item["title"] = message.text.strip()[:60]
    await save(items)
    await message.answer("✅ Переименовал")
    await _item(message, item)


@router.callback_query(F.data.startswith("lib:d:"))
async def cb_delete(cb: CallbackQuery) -> None:
    item = _find(await load(), cb.data[6:])
    if not item:
        return await cb.answer("Заготовки уже нет", show_alert=True)
    await cb.answer()
    await show(cb, f"🗑 Удалить {esc(_label(item))}? Вернуть не получится.",
               kb([[("🗑 Да, удалить", f"lib:dd:{item['id']}", "danger"), ("Отмена", f"lib:i:{item['id']}")]]))


@router.callback_query(F.data.startswith("lib:dd:"))
async def cb_delete_yes(cb: CallbackQuery, state: FSMContext) -> None:
    items = [x for x in await load() if x["id"] != cb.data[7:]]
    await save(items)
    await cb.answer("Удалил")
    await _menu(cb, state)


@router.callback_query(F.data.startswith("lib:to:"))
async def cb_to(cb: CallbackQuery) -> None:
    """Куда отправить: список чатов."""
    item = _find(await load(), cb.data[7:])
    if not item:
        return await cb.answer("Заготовки уже нет", show_alert=True)
    await cb.answer()
    chats = await db.list_chats()
    rows = _grid([(short(c["title"] or str(c["chat_id"]), 40), f"lib:s:{item['id']}:{c['chat_id']}") for c in chats])
    await show(cb, f"📤 Куда отправить {esc(_label(item))}?", kb(rows + [[("⬅️ Назад", f"lib:i:{item['id']}")]]))


async def _send_to_chat(bot: Bot, cid: int, item: dict) -> str:
    """Отправляет в чат и записывает в историю, чтобы бот помнил, что сам это прислал. '' или текст ошибки."""
    try:
        sent = await send_item(bot, cid, item)
    except Exception as exc:
        return str(exc)[:200]
    chat = await db.get_chat(cid)
    if chat:
        said = item.get("caption") or f"[{NAMES.get(item['kind'], 'файл').lower()}: {item['title']}]"
        await db.add_history(cid, getattr(sent, "message_id", 0), bot.id, chat["bot_name"], said[:1000], is_bot=True)
    return ""


@router.callback_query(F.data.startswith("lib:s:"))
async def cb_send(cb: CallbackQuery, bot: Bot) -> None:
    _, _, item_id, cid = cb.data.split(":")
    item = _find(await load(), item_id)
    if not item:
        return await cb.answer("Заготовки уже нет", show_alert=True)
    error = await _send_to_chat(bot, int(cid), item)
    if error:
        return await cb.answer(f"Не отправилось: {error}", show_alert=True)
    chat = await db.get_chat(int(cid))
    await cb.answer(f"✅ Отправил в {(chat['title'] if chat else cid)}", show_alert=True)


# ---------- из Чаты → чат → 🗣 Написать от бота: сразу в этот чат ----------

@router.callback_query(F.data.startswith("lib:c:"))
async def cb_chat_list(cb: CallbackQuery) -> None:
    cid = int(cb.data.split(":")[2])
    items = await load()
    if not items:
        return await cb.answer("Заготовок пока нет: /admin → 📁 Заготовки → ➕ Добавить", show_alert=True)
    await cb.answer()
    rows = _grid([(_label(x), f"lib:cs:{cid}:{x['id']}") for x in items])
    await show(cb, "📁 Что отправить в чат? Уйдёт сразу от имени бота",
               kb(rows + [[("⬅️ Назад", f"lib:cb:{cid}")]]))


@router.callback_query(F.data.startswith("lib:cs:"))
async def cb_chat_send(cb: CallbackQuery, bot: Bot) -> None:
    _, _, cid, item_id = cb.data.split(":")
    item = _find(await load(), item_id)
    if not item:
        return await cb.answer("Заготовки уже нет", show_alert=True)
    error = await _send_to_chat(bot, int(cid), item)
    await cb.answer(f"Не отправилось: {error}" if error else f"✅ Отправил: {item['title'][:40]}", show_alert=True)


@router.callback_query(F.data.startswith("lib:cb:"))
async def cb_chat_back(cb: CallbackQuery, state: FSMContext) -> None:
    """Назад в «Написать от бота» этого чата."""
    from bot.handlers.admin.chats import SayAs, _say_screen
    cid = int(cb.data.split(":")[2])
    data = await state.get_data()
    if data.get("chat_id") != cid:
        await state.update_data(chat_id=cid, voice=False, mentions=[], raw=[])
    await state.set_state(SayAs.msg)
    await cb.answer()
    await _say_screen(cb, state)
