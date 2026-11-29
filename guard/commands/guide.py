"""📖 Справка (/faq, /help, «помощь») и 📋 все команды по разделам.

В личке: разделы кнопками, поиск по слову, связанные разделы, ссылка на тот же раздел на сайте. В чате: короткий
ответ с кнопкой «Открыть в личке» и сайтом, чтобы не засорять чат. Текст справки: guard/guide.py."""

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from guard import config, out
from guard.texts import guide
from guard.ui import DIV, btn, grid, kb

router = Router(name="guide")
TITLE = "📖 Справка Бакси Гарда"

class GuideInput(StatesGroup):
    query = State()


def site_link(key: str = "") -> str:
    if not config.SITE_URL:
        return ""
    return f"{config.SITE_URL}/help/#{key}" if key else f"{config.SITE_URL}/help/"


# ---------- экраны ----------

def home_screen() -> tuple[str, InlineKeyboardMarkup]:
    text = "\n".join([
        f"<b>{TITLE}</b>", DIV,
        "Как подключить, настроить и пользоваться ботом. Выберите раздел или нажмите «🔎 Поиск» и "
        "пришлите слово.",
        "<blockquote>Примеры поиска: капча, мут, перенос, ник, триггер</blockquote>"])
    sections = [btn(f"{s.icon} {s.title.split(':')[0]}", f"fq:s:{s.key}") for s in guide.SECTIONS]
    links = [btn("🔎 Поиск", "fq:find"), btn("📋 Все команды", "fq:cmd:g")]
    tail = [btn("🌐 Справка на сайте", url=site_link())] if config.SITE_URL else []
    return text, kb(*grid(sections, 2), links, tail)


def section_text(s: guide.Section) -> str:
    lines = [f"{s.icon} <b>{s.title}</b>", f"<i>{s.lead}</i>", ""]
    lines += [f"• {p}" for p in s.points]
    if s.commands:
        cmds = " · ".join(command_label(ru, lat) for ru, lat, _ in s.commands)
        lines += ["", f"📋 <b>Команды:</b> {cmds}"]
    lines += ["", f"🔎 <b>Ключевые слова:</b> {', '.join(s.words)}", f"👥 {guide.WHO[s.who]}"]
    return "\n".join(lines)


def command_label(ru: str, lat: str) -> str:
    return f"<code>{out.esc(ru)}</code>" + (f" (<code>{out.esc(lat)}</code>)" if lat != ru else "")


def commands_screen(origin: str = "g") -> tuple[str, InlineKeyboardMarkup]:
    """📋 Все команды по разделам. origin: s (пришли со старта) или g (из справки), чтобы «Назад» вёл туда же."""
    with_cmds = [s for s in guide.SECTIONS if s.commands]
    text = "\n".join([
        "📋 <b>Все команды</b>", DIV,
        "Выберите раздел. Команды пишутся в чате, у каждой русской есть латинская в скобках. Кого: ответом на "
        "сообщение, @username или ID. Время: 30m, 2h, 3d, 1w."])
    buttons = [btn(f"{s.icon} {s.title.split(':')[0]} · {len(s.commands)}", f"fq:c:{s.key}:{origin}") for s in with_cmds]
    rows = [*grid(buttons, 2)]
    if config.SITE_URL:
        rows.append(btn("🌐 Все команды на сайте", url=site_link()))
    rows.append(btn("⬅️ Назад", "g:home:0" if origin == "s" else "fq:home"))
    return text, kb(*rows)


def category_screen(key: str, origin: str = "g") -> tuple[str, InlineKeyboardMarkup]:
    s = guide.BY_KEY.get(key)
    if s is None or not s.commands:
        return commands_screen(origin)
    lines = [f"{s.icon} <b>{s.title}</b> · команды", DIV]
    lines += [f"{command_label(ru, lat)}\n    {out.esc(what)}" for ru, lat, what in s.commands]
    lines += ["", f"👥 {guide.WHO[s.who]}"]
    return "\n".join(lines), kb([btn("📖 Подробнее", f"fq:s:{s.key}"), btn("⬅️ Назад", f"fq:cmd:{origin}")])


def section_screen(key: str) -> tuple[str, InlineKeyboardMarkup]:
    s = guide.BY_KEY.get(key)
    if s is None:
        return home_screen()
    related = [btn(f"{guide.BY_KEY[k].icon} {guide.BY_KEY[k].title.split(':')[0]}", f"fq:s:{k}")
               for k in s.see if k in guide.BY_KEY]
    rows = [*grid(related, 2), [btn("⬅️ Назад", "fq:home"), btn("🔎 Поиск", "fq:find")]]
    tail = []
    if config.SITE_URL:
        tail.append(btn("🌐 На сайте", url=site_link(s.key)))
    tail.append(btn("🆘 Разработчику", "sp:home"))
    rows.append(tail)
    return section_text(s), kb(*rows)


def results_screen(query: str) -> tuple[str, InlineKeyboardMarkup]:
    found = guide.search(query)
    if not found:
        text = f"🔎 По слову «{out.esc(query[:40])}» ничего не нашёл. Попробуйте другое: капча, мут, роль, перенос."
        return text, kb([btn("🔎 Искать ещё", "fq:find"), btn("⬅️ К разделам", "fq:home")])
    text = f"🔎 «{out.esc(query[:40])}»: нашёл {len(found)}"
    buttons = [btn(f"{s.icon} {s.title}", f"fq:s:{s.key}") for s in found]
    return text, kb(*grid(buttons, 1), [btn("🔎 Искать ещё", "fq:find"), btn("⬅️ К разделам", "fq:home")])


async def show(cb: CallbackQuery, text: str, markup: InlineKeyboardMarkup) -> None:
    try:
        await cb.message.edit_text(text, reply_markup=markup, link_preview_options=out.NO_PREVIEW)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc):
            await cb.message.answer(text, reply_markup=markup, link_preview_options=out.NO_PREVIEW)
    await cb.answer()


async def send_home(message: Message, key: str = "") -> None:
    text, markup = section_screen(key) if key in guide.BY_KEY else home_screen()
    await message.answer(text, reply_markup=markup, link_preview_options=out.NO_PREVIEW)


# ---------- команды и кнопки ----------

HELP_WORDS = r"^\s*(помощь|справка|faq|/faq(@\w+)?|/help(@\w+)?)\s*$"


@router.message(F.chat.type == "private", F.text.regexp(HELP_WORDS))
async def dm_help(message: Message, state: FSMContext) -> None:
    await state.clear()
    await send_home(message)


GROUP_HELP = r"^\s*(справка|/faq(@\w+)?|/help(@\w+)?)\s*$"   # «помощь» в чате обычно просят у людей


@router.message(F.chat.type.in_({"group", "supergroup"}), F.text.regexp(GROUP_HELP))
async def group_help(message: Message, bot: Bot) -> None:
    me = await bot.me()
    rows = [btn("📖 Открыть справку в личке", url=f"https://t.me/{me.username}?start=faq", accent=True)]
    if config.SITE_URL:
        rows.append(btn("🌐 Справка на сайте", url=site_link()))
    await message.reply("📖 Справка по боту: разделы, команды и поиск.", reply_markup=kb(*rows))


@router.callback_query(F.data.startswith("fq:"))
async def on_guide(cb: CallbackQuery, state: FSMContext) -> None:
    parts = cb.data.split(":")
    op = parts[1]
    if op == "home":
        await state.clear()
        await show(cb, *home_screen())
    elif op == "s" and len(parts) > 2:
        await show(cb, *section_screen(parts[2]))
    elif op == "cmd":
        await show(cb, *commands_screen(parts[2] if len(parts) > 2 else "g"))
    elif op == "c" and len(parts) > 2:
        await show(cb, *category_screen(parts[2], parts[3] if len(parts) > 3 else "g"))
    elif op == "find":
        if cb.message.chat.type != "private":
            await cb.answer("Поиск работает в личке бота", show_alert=True)
            return
        await state.set_state(GuideInput.query)
        await cb.message.answer("🔎 Пришлите слово или команду, например: капча, мут, перенос, ник.\n"
                                "<i>Отменить: /cancel</i>")
        await cb.answer()
    else:
        await cb.answer()


@router.message(StateFilter(GuideInput.query), F.chat.type == "private", F.text, ~F.text.startswith("/"))
async def on_query(message: Message, state: FSMContext) -> None:
    await state.clear()
    found = guide.search(message.text)
    if len(found) == 1:
        text, markup = section_screen(found[0].key)
    else:
        text, markup = results_screen(message.text)
    await message.answer(text, reply_markup=markup, link_preview_options=out.NO_PREVIEW)
