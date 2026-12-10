from aiogram import Router

from bot.handlers import (adshop, admin, chatadmin, chatwizard, commands, economy, fun, games, group, members,
                          horo, owner_chat, private, rand, stars, voicetext, weather)


def _from_human(message) -> bool:
    return not (message.from_user and message.from_user.is_bot)


_OTHER_CMD = __import__("re").compile(r"^\s*/\w+@(\w+)")


async def _not_other_bots_command(message, bot) -> bool:
    """/start@crocodile_bot и любые команды другим ботам: не наши, ни один раздел на них не отвечает."""
    m = _OTHER_CMD.match(message.text or message.caption or "")
    if not m:
        return True
    me = await bot.me()
    return m.group(1).lower() == (me.username or "").lower()


def setup() -> Router:
    """Порядок важен: сначала админка и служебные события, потом игры, потом обычная болтовня."""
    from bot import config
    root = Router(name="root")
    from bot.fc.handlers import router as fc                                   # ♾ ФК: bot/fc/
    from bot.lobby.handlers import router as lobby                             # 🎮 игры с записью: bot/lobby/
    from bot.moderation.admin import router as moderation_admin                # 👮 /admin → Модерация
    from bot.moderation.autoprotect.handlers import router as autoprotect      # 🛡 автозащита
    from bot.moderation.handlers import router as moderation                   # 👮 команды в чате
    from bot.moderation.help import router as moderation_help                  # 📖 команды админов по разделам
    from bot.moderation.settings import router as moderation_settings          # 👮 /settings → Модерация
    full = not config.LITE   # облегчённая версия «для актива»: без денег, игр и гороскопа
    routers = [moderation_admin, moderation_settings, admin.router, autoprotect, members.router, moderation,
               moderation_help, lobby, fc,
               owner_chat.router, voicetext.router,
               economy.router if full else None, weather.router if full else None, horo.router if full else None,
               commands.router, rand.router if full else None,
               fun.router, games.router if full else None, group.router, stars.router, adshop.router,
               chatadmin.router, chatwizard.router, private.router]
    for r in routers:
        if r is not None:
            r.message.filter(_not_other_bots_command)
    for r in routers:   # игры, деньги, погода, команды: только для людей. Сообщения ботов (и бота-друга) видит
        if r is not None and r is not group.router:   # только болтовня, там у бота-друга свои правила
            r.message.filter(_from_human)
    root.include_routers(*[r for r in routers if r is not None])
    return root
