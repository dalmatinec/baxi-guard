"""📖 Команды админов по разделам: игры, муты и баны, белый список и пересылки, триггеры, долги и топы.
Открывается кнопкой из /games и из /baksi → 👮 Админам. Сообщение меняется на месте, кнопки только для админов.
Каждая команда показана по-русски и через слэш."""

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from bot.moderation import rights

router = Router(name="moderation-help")

WHO = "Кого: ответом на сообщение, @юзер или ID"
SECTIONS = {
    "games": ("🎮 Игры", "🎮 <b>Игры</b>\n\n"
              "/games: выбор игры кнопками\n"
              "<b>рулетка</b> · /roul: открыть запись на рулетку\n"
              "<b>перестрелка</b> · /shoot: открыть запись на перестрелку\n"
              "Запись: кнопка под списком или @ в чат. Топы и временные топы могут 2 раза\n\n"
              "Список сам закрепляется, после игры открепляется\n"
              "<b>стоп запись</b> · /close: закрыть список\n"
              "<b>открыть запись</b> · /open: открыть снова, пока игра не пошла\n"
              "<b>рандом 6</b> · /rand 6: число от 1 до 6, сколько угодно раз, и без игры тоже. "
              "В рулетке выпадает игрок, в перестрелке стрелок. "
              "Стрелок пишет номер цели или жмёт Наугад, на ход 1 минута\n"
              "<b>+втоп</b> · /vtop: временный топ на эту игру, 2 записи (ответом, @юзер или ID)\n"
              "<b>стоп игра</b> · /stopgame: завершить игру, список и временные топы сбросятся"),
    "mute": ("🔇 Муты и баны", "🔇 <b>Муты и баны</b>\n\n" + WHO + "\nСрок: 30м 2ч 3д 1н или 30m 2h 3d 1w\n\n"
             "<b>мут 2ч флуд</b> · /mute 2h флуд\n"
             "<b>размут</b> · /unmute\n"
             "<b>пред реклама</b> · /warn реклама: на 3-м преде мут на 24 ч\n"
             "<b>снять пред</b> · /unwarn\n"
             "<b>преды</b> · /warns: список предупреждений\n"
             "<b>бан 7д спам</b> · /ban 7d спам\n"
             "<b>разбан</b> · /unban: работает и для тех, кто уже вышел\n"
             "<b>кик</b> · /kick: выгнать без бана\n"
             "<b>дел</b> · /del: удалить сообщение, на которое ответил\n"
             "<b>пин</b>, <b>пин тихо</b> · /pin, <b>анпин</b> · /unpin\n\n"
             "Без срока: мут на 1 ч, бан навсегда. Под ответом бота кнопка отмены"),
    "wl": ("📋 Белый список", "📋 <b>Белый список и пересылки</b>\n\n" + WHO + "\n\n"
           "/wl: в белый список, автозащита его не трогает\n"
           "/unwl: убрать · /wls: список\n\n"
           "<b>+пересылка</b> · /fwd: разрешить пересылать\n"
           "<b>-пересылка</b> · /unfwd: забрать разрешение\n"
           "<b>пересылки</b> · /fwds: кому можно\n\n"
           "/attack: режим атаки, новых сразу удаляю · /attack off: выключить\n"
           "Что включено в защите: /settings в личке → чат → 👮 Модерация"),
    "trig": ("📝 Триггеры", "📝 <b>Триггеры</b>\n\n"
             "<b>+тр прайс</b> · /tr прайс: ответом на сообщение, которое станет ответом на слово\n"
             "Пересланный пост придёт пересылкой, с видео и кнопками. Обычное сообщение придёт копией\n"
             "<b>-тр прайс</b> · /deltr прайс: удалить\n"
             "<b>тр</b> · /trs: список"),
    "debt": ("💸 Долги и топы", "💸 <b>Долги и топы</b>\n\n" + WHO + "\n\n"
             "<b>+долг текст</b> · /dolg текст: записать долг, текст любой, как напишешь. Дату поставлю сам\n"
             "<b>-долг</b> · /deldolg: закрыть\n"
             "<b>долги</b> · /dolgs: карточка должников\n\n"
             "<b>+топ</b> · /addtop: выдать статус Топ\n"
             "<b>-топ</b> · /deltop: забрать\n"
             "<b>топы</b> · /tops: список. Топы записываются в игры 2 раза"),
    "other": ("ℹ️ Другое", "ℹ️ <b>Другое</b>\n\n"
              "/fc: счётчик сообщений чата\n/chat: права бота в чате\n/id: ID человека (ответом) или свой\n"
              "/ping: жив ли бот\n/settings: все настройки, в личке"),
}
MENU = "📖 <b>Команды админов</b>\n\nКаждая команда работает и по-русски, и через слэш. Выбери раздел."


# откуда открыли справку, туда и «Назад»: bx: /baksi в чате, dm: главное меню лички
BACK = {"bx": ("⬅️ Разделы", "bx:home"), "dm": ("⬅️ В меню", "sc:start")}


def menu_kb(ctx: str = "") -> InlineKeyboardMarkup:
    keys = list(SECTIONS)
    rows = [[InlineKeyboardButton(text=SECTIONS[k][0], callback_data=f"mh:{k}:{ctx}") for k in keys[i:i + 2]]
            for i in range(0, len(keys), 2)]
    if ctx in BACK:
        rows.append([InlineKeyboardButton(text=BACK[ctx][0], callback_data=BACK[ctx][1])])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def screen(key: str, ctx: str = "") -> tuple[str, InlineKeyboardMarkup]:
    if key in SECTIONS:
        back = InlineKeyboardButton(text="⬅️ Назад", callback_data=f"mh:menu:{ctx}")
        return SECTIONS[key][1], InlineKeyboardMarkup(inline_keyboard=[[back]])
    return MENU, menu_kb(ctx)


async def edit_in_place(msg, text: str, markup: InlineKeyboardMarkup) -> None:
    """Всегда правим то же сообщение, новых не шлём. У сообщения с картинкой меняем подпись."""
    try:
        if msg.photo or msg.video or msg.animation:
            await msg.edit_caption(caption=text, parse_mode="HTML", reply_markup=markup)
        else:
            await msg.edit_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception:
        pass


@router.callback_query(F.data.startswith("mh:"))
async def on_help(cb: CallbackQuery, bot: Bot) -> None:
    msg = cb.message
    if msg is None:
        return await cb.answer()
    if msg.chat.type != "private" and not await rights.user_can(bot, msg.chat.id, cb.from_user.id, None):
        return await cb.answer("Только для администраторов", show_alert=True)
    parts = cb.data.split(":")
    key, ctx = parts[1], (parts[2] if len(parts) > 2 else "")
    await cb.answer()
    text, markup = screen(key, ctx)
    await edit_in_place(msg, text, markup)
