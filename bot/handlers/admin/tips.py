"""Админка → Реклама → 💡 Подсказки Бакси: список, добавить, открыть и поменять каждую (текст с премиум-эмодзи,
картинка, видео или гифка, кнопки с цветом), посмотреть как в чате, удалить, сколько раз в день."""

import html as _html
import re

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import db
from bot.handlers.admin.ads import BUTTONS_HINT
from bot.handlers.admin.common import BACK_MENU, kb, show
from bot.services import tips
from bot.textutil import buttons_to_text, esc, parse_buttons, short

router = Router(name="admin-tips")

LINKS_HINT = ("Ссылки на бота пиши с {bot}, он подставит себя:\n"
              "<code>🖼 Поставить стикер - https://t.me/{bot}?start=look - зелёная</code>\n"
              "start=look: оформление, start=shop: магазин, start=profile: профиль")
MEDIA = {"photo": "картинка", "video": "видео", "gif": "гифка"}


class TipEdit(StatesGroup):
    text = State()
    media = State()
    buttons = State()


def _plain(html: str) -> str:
    return _html.unescape(re.sub(r"<[^>]+>", "", html or ""))


async def _list(target) -> None:
    items = await tips.load()
    n = await tips.every_hours()
    only = await tips.chosen_chats()
    where = f"в {len(only)} выбранных чатах" if only else "во всех живых чатах"
    text = ("💡 <b>Подсказки Бакси</b>\n\n"
            f"Сейчас: <b>{f'раз в {n} ч' if n else 'выключены'}</b> {where}, с 12 до 22, по кругу.\n\n"
            "Нажми на подсказку, чтобы посмотреть или поменять текст, медиа и кнопки.\n"
            "🔘 с кнопкой · 🖼 с медиа · 🎙 только где включён голос")
    freq = [(("✓ " if n == v else "") + (f"{v} ч" if v else "выкл"), f"tip:n:{v}") for v in (0, 1, 2, 3, 4, 6)]
    rows = [freq[:3], freq[3:], [(f"💬 Чаты: {len(only) if only else 'все'}", "tip:chats")]]
    for i, t in enumerate(items):
        marks = ("🔘" if t.get("buttons") else "") + ("🖼" if t.get("media_kind") else "") + ("🎙" if t.get("voice") else "")
        rows.append([(f"{i + 1}. {short(_plain(t['html']), 30)} {marks}".strip(), f"tip:o:{i}")])
    rows += [[("➕ Добавить", "tip:add", "success"), ("↩️ Как было", "tip:reset")], [("⬅️ Реклама", "sec:ads"), BACK_MENU]]
    await show(target, text, kb(rows))


async def _card(target, i: int) -> None:
    items = await tips.load()
    if not 0 <= i < len(items):
        return await _list(target)
    t = items[i]
    buttons = buttons_to_text(t.get("buttons") or [])
    text = (f"💡 <b>Подсказка {i + 1}</b>\n\n<blockquote>{t['html'] if len(t['html']) < 900 else esc(_plain(t['html']))}"
            f"</blockquote>\n<b>Медиа:</b> {MEDIA.get(t.get('media_kind', ''), 'нет')}\n"
            f"<b>Кнопки:</b>\n{('<code>' + esc(buttons) + '</code>') if buttons else 'нет'}")
    await show(target, text, kb([
        [("👁 Показать как в чате", f"tip:v:{i}", "primary")],
        [("✏️ Текст", f"tip:t:{i}"), ("🖼 Медиа", f"tip:m:{i}")],
        [("🔘 Кнопки", f"tip:b:{i}"), ("🗑 Удалить", f"tip:d:{i}", "danger")],
        [("⬅️ Подсказки", "tip:list")],
    ]))


async def _update(i: int, **changes) -> None:
    items = await tips.load()
    if 0 <= i < len(items):
        items[i].update(changes)
        await tips.save(items)


@router.callback_query(F.data == "tip:list")
async def cb_list(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _list(cb)


@router.callback_query(F.data.startswith("tip:o:"))
async def cb_open(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _card(cb, int(cb.data[6:]))


async def _chats(target) -> None:
    from bot.textutil import short as _short
    only = await tips.chosen_chats()
    chats = [c for c in await db.list_chats() if c["approved"]]
    rows = [[(("✅ " if c["chat_id"] in only else "▫️ ") + _short(c["title"] or str(c["chat_id"]), 30),
              f"tip:c:{c['chat_id']}")] for c in chats]
    rows += [[("🌐 Во все чаты", "tip:c:all")] if only else [], [("⬅️ Подсказки", "tip:list")]]
    await show(target, "💬 <b>Куда слать подсказки</b>\n\nОтметь чаты галочкой. Ничего не отмечено: во все живые чаты, "
                       "где включены деньги и Жизнь.", kb(rows))


@router.callback_query(F.data == "tip:chats")
async def cb_chats(cb: CallbackQuery) -> None:
    await _chats(cb)


@router.callback_query(F.data.startswith("tip:c:"))
async def cb_chat_toggle(cb: CallbackQuery) -> None:
    import json
    arg = cb.data[6:]
    only = set() if arg == "all" else await tips.chosen_chats() ^ {int(arg)}
    await db.kv_set("tips_chats", json.dumps(sorted(only)) if only else "")
    await _chats(cb)


@router.callback_query(F.data.startswith("tip:n:"))
async def cb_freq(cb: CallbackQuery) -> None:
    await db.kv_set("tips_every_h", cb.data[6:])
    await _list(cb)


@router.callback_query(F.data == "tip:reset")
async def cb_reset(cb: CallbackQuery) -> None:
    await db.kv_set("tips", "")
    await cb.answer("вернул стандартные подсказки")
    await _list(cb)


@router.callback_query(F.data.startswith("tip:d:"))
async def cb_delete(cb: CallbackQuery) -> None:
    items = await tips.load()
    i = int(cb.data[6:])
    if 0 <= i < len(items):
        items.pop(i)
        await tips.save(items)
    await cb.answer("удалил")
    await _list(cb)


@router.callback_query(F.data.startswith("tip:v:"))
async def cb_view(cb: CallbackQuery, bot: Bot) -> None:
    items = await tips.load()
    i = int(cb.data[6:])
    if not 0 <= i < len(items):
        return await cb.answer()
    await cb.answer()
    await tips.send(bot, {"chat_id": cb.from_user.id}, items[i])
    await cb.message.answer("☝️ так увидят в чате", reply_markup=kb([[("⬅️ К подсказке", f"tip:o:{i}")]]))


# ---------- добавить новую: текст → кнопки ----------

@router.callback_query(F.data == "tip:add")
async def cb_add(cb: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(TipEdit.text)
    await state.update_data(i=None)
    await show(cb, "✏️ Пришли текст подсказки в стиле Бакси, можно с премиум-эмодзи и жирным. Коротко, 1-2 строки.\n"
                   "Можно сразу картинку, видео или гифку с этим текстом в подписи.\n\n"
                   "Например: <i>🤔 А ты знал, что можно поставить стикер в профиль?</i>",
               kb([[("Отмена", "tip:list")]]))


def _media_of(message: Message) -> tuple[str, str]:
    if message.animation:
        return "gif", message.animation.file_id
    if message.video:
        return "video", message.video.file_id
    if message.photo:
        return "photo", message.photo[-1].file_id
    return "", ""


@router.message(TipEdit.text, F.text | F.caption | F.photo | F.video | F.animation)
async def on_text(message: Message, state: FSMContext) -> None:
    i = (await state.get_data()).get("i")
    from bot.textutil import typed_tags
    html = typed_tags(message.html_text) if (message.text or message.caption) else ""
    kind, file_id = _media_of(message)
    if i is not None:   # меняем текст у готовой подсказки (медиа, если прислали, тоже)
        changes = {"html": html} if html else {}
        if kind:
            changes.update(media_kind=kind, file_id=file_id)
        await _update(i, **changes)
        await state.clear()
        await message.answer("✅ Сохранил")
        return await _card(message, i)
    if not html:
        return await message.answer("Нужен текст подсказки (можно подписью к картинке)")
    await state.update_data(html=html, media_kind=kind, file_id=file_id)
    await state.set_state(TipEdit.buttons)
    await message.answer("🔘 Кнопка?\n" + LINKS_HINT + "\n\n" + BUTTONS_HINT, parse_mode="HTML",
                         reply_markup=kb([[("Без кнопки", "tip:nob")], [("Отмена", "tip:list")]]))


# ---------- поменять у готовой: текст, медиа, кнопки ----------

@router.callback_query(F.data.startswith("tip:t:"))
async def cb_edit_text(cb: CallbackQuery, state: FSMContext) -> None:
    i = int(cb.data[6:])
    await state.set_state(TipEdit.text)
    await state.update_data(i=i)
    await show(cb, "✏️ Пришли новый текст: можно с премиум-эмодзи, жирным, ссылками.", kb([[("Отмена", f"tip:o:{i}")]]))


@router.callback_query(F.data.startswith("tip:m:"))
async def cb_edit_media(cb: CallbackQuery, state: FSMContext) -> None:
    i = int(cb.data[6:])
    await state.set_state(TipEdit.media)
    await state.update_data(i=i)
    await show(cb, "🖼 Пришли картинку, видео или гифку для подсказки. Убрать медиа: пришли -",
               kb([[("Отмена", f"tip:o:{i}")]]))


@router.message(TipEdit.media)
async def on_media(message: Message, state: FSMContext) -> None:
    i = (await state.get_data())["i"]
    kind, file_id = _media_of(message)
    if not kind and (message.text or "").strip() != "-":
        return await message.answer("Нужна картинка, видео, гифка или -")
    await _update(i, media_kind=kind, file_id=file_id)
    await state.clear()
    await message.answer("✅ Сохранил")
    await _card(message, i)


@router.callback_query(F.data.startswith("tip:b:"))
async def cb_edit_buttons(cb: CallbackQuery, state: FSMContext) -> None:
    i = int(cb.data[6:])
    await state.set_state(TipEdit.buttons)
    await state.update_data(i=i)
    await show(cb, "🔘 Пришли кнопки заново. Убрать все кнопки: пришли -\n\n" + LINKS_HINT + "\n\n" + BUTTONS_HINT,
               kb([[("Отмена", f"tip:o:{i}")]]))


async def _finish(message_or_cb, state: FSMContext, buttons: list) -> None:
    data = await state.get_data()
    await state.clear()
    i = data.get("i")
    if i is not None:
        await _update(i, buttons=buttons)
        return await _card(message_or_cb, i)
    items = await tips.load()
    items.append({"html": data["html"], "buttons": buttons, "media_kind": data.get("media_kind", ""),
                  "file_id": data.get("file_id", "")})
    await tips.save(items)
    await _card(message_or_cb, len(items) - 1)


@router.message(TipEdit.buttons, F.text)
async def on_buttons(message: Message, state: FSMContext) -> None:
    if message.text.strip() == "-":
        return await _finish(message, state, [])
    rows, errors = parse_buttons(message.text.replace("{bot}", "BOTNAME"))
    if errors or not rows:
        return await message.answer("Не разобрал:\n" + "\n".join(esc(e) for e in errors[:5]))
    from bot.services.ads import button_icons
    rows = [[[b[0], b[1].replace("BOTNAME", "{bot}"), *b[2:]] for b in row] for row in button_icons(rows, message)]
    await message.answer("✅ Сохранил")
    await _finish(message, state, rows)


@router.callback_query(TipEdit.buttons, F.data == "tip:nob")
async def cb_nob(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer("✅ Подсказка добавлена")
    await _finish(cb, state, [])
