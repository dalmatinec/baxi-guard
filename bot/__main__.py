"""Запуск: python -m bot"""

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from bot import ai, config, db, handlers
from bot.middlewares import CallbackThrottle, CommandResetsState, GroupTracker
from bot.services.out import sanitize_requests
from bot.services import adorders, ads, daily, emoji, stars
from bot.services.commands_menu import set_commands

log = logging.getLogger("bot")

async def main() -> None:
    config.check()
    logging.basicConfig(level=config.LOG_LEVEL,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)

    await db.connect()
    from bot.economy import store as economy_store
    await economy_store.init()  # таблицы кошельков, детей и животных
    await db.rescale_old_spend()   # один раз: старые дни по старым ценам приводим к реальным
    limit = await db.kv_get("daily_limit")
    if limit:
        config.DAILY_LIMIT_USD = float(limit)  # лимит, заданный в админке, главнее .env
    from bot.services import plans
    await plans.load()
    from bot.services import maint
    await maint.load()  # режим «меня обновляют» переживает перезапуск
    from bot.services import out
    await out.load_tags()  # чаты, где бот тегает человека в каждом сообщении
    from bot.services import menu
    await menu.upgrade_start()  # новый порядок кнопок главного меню
    await stars.refresh_looks()
    bot = Bot(config.BOT_TOKEN)
    bot.session.middleware(sanitize_requests)  # никаких длинных тире и ёлочек ни в одном сообщении
    dp = Dispatcher(storage=MemoryStorage())
    dp.message.outer_middleware(CommandResetsState())
    dp.message.outer_middleware(GroupTracker())
    dp.callback_query.outer_middleware(CallbackThrottle())   # защита от многократных нажатий
    dp.include_router(handlers.setup())
    from bot.services import errors
    dp.errors.register(errors.on_error)   # любая ошибка в обработчике: в лог и владельцу, бот работает дальше

    me = None
    for attempt in range(30):   # Telegram не отвечает (сеть сервера): ждём и пробуем, а не падаем
        try:
            me = await bot.me()
            break
        except Exception as exc:
            logging.getLogger(__name__).warning("Telegram не отвечает (%s), попытка %s из 30", exc, attempt + 1)
            await asyncio.sleep(10)
    if me is None:
        raise SystemExit("Telegram не отвечает 5 минут: проверь сеть сервера (curl https://api.telegram.org)")
    if not config.DEFAULT_NAME:
        config.DEFAULT_NAME = me.first_name or "бот"
        fixed = await db.fix_legacy_name(config.DEFAULT_NAME)
        if fixed:
            log.info("Переименовал бота из «%s» в «%s» в %s чатах", config.LEGACY_NAME, config.DEFAULT_NAME, fixed)
    if config.RENAME_FROM and config.DEFAULT_NAME:
        renamed = await db.rename_default(config.RENAME_FROM, config.DEFAULT_NAME)
        if renamed:
            log.info("Переименовал бота из «%s» в «%s» в %s чатах", config.RENAME_FROM[0], config.DEFAULT_NAME, renamed)
    log.info("Бот @%s запущен. ИИ: %s", me.username,
             "включён" if ai.enabled() else "выключен (нет AI_API_KEY)")
    await set_commands(bot)
    await emoji.load()
    from bot.services import creator
    await creator.refresh(bot, force=True)   # все юзернеймы создателя, в том числе NFT

    from bot.lobby import handlers as lobby
    await lobby.resume(bot)   # таймеры ходов в перестрелке после перезапуска
    scheduler = asyncio.create_task(ads.run_scheduler(bot))
    planner = asyncio.create_task(daily.run_scheduler(bot))
    orders = asyncio.create_task(adorders.run_scheduler(bot))
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler.cancel()
        planner.cancel()
        orders.cancel()
        await ai.close()
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit) as exc:
        if isinstance(exc, SystemExit) and exc.code not in (None, 0):
            raise
