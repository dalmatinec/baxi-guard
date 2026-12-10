"""Связка экономики с ботом: что происходит при сообщении в чате, после оплаты и по расписанию.
Вызывается из middlewares.GroupTracker, после оплаты (звёзды: services/stars.apply, USDT: services/adorders)
и из services/daily.tick. Тексты сообщений владелец меняет в админке (services/texts.py)."""

import logging
from datetime import datetime

from aiogram import Bot
from aiogram.types import Message

from bot import config
from bot.economy import catalog, service, store
from bot.services import texts
from bot.services.out import say
from bot.textutil import esc, mention

log = logging.getLogger(__name__)


def enabled(chat) -> bool:
    """Экономика в чате включена тумблером «Монеты и Жизнь» (колонка shop в настройках чата)."""
    from bot import config
    return bool(chat and chat["shop"]) and not config.LITE


async def on_group_message(bot: Bot, chat, message: Message, name: str) -> None:
    """Каждое сообщение в чате: ранг в чате, общий уровень и монеты (не чаще 2 раз в минуту).
    Новый ранг в чате поздравляем в чате, новый общий уровень в личке (там же новые плюшки)."""
    if not enabled(chat) or message.content_type != "text":
        return
    uid = message.from_user.id
    up = await service.on_message(chat["chat_id"], uid, name, message.text or "")
    if up["chat"] and up["chat"][1] >= catalog.ANNOUNCE_FROM:
        level = up["chat"][1]
        coins = catalog.CHAT_RANK_REWARD * level
        await store.add_coins(uid, coins)
        try:
            await say(bot, chat["chat_id"], await texts.render(
                "eco_level", кто=mention(uid, name), уровень=level, звание=catalog.title_for(level), монеты=coins))
        except Exception as exc:
            log.info("Поздравление с рангом не ушло: %s", exc)
    if up["global"] and up["global"][1] >= catalog.ANNOUNCE_FROM:
        level = up["global"][1]
        coins = catalog.LEVEL_REWARD * level
        await store.add_coins(uid, coins)
        perks = catalog.perks_text(catalog.perks_for(level))
        if catalog.perks_for(level) != catalog.perks_for(up["global"][0]):
            perks = "🆕 " + perks
        try:
            await say(bot, uid, await texts.render("eco_level_global", кто=esc(name), уровень=level,
                                                   звание=catalog.title_for(level), монеты=coins, плюшки=perks))
        except Exception:
            pass   # человек не запускал бота в личке: монеты всё равно начислены


# ---------- после оплаты ----------

async def paid_coins(bot: Bot, user_id: int, name: str, coins: int) -> str:
    """Монеты пришли (звёзды или USDT). Возвращает текст для лички покупателя."""
    balance = await store.add_coins(user_id, coins, name)
    return (await texts.render("eco_topup", кто=esc(name), сколько=coins)
            + f"\n\n💰 Баланс: <b>{catalog.money(balance)}</b>")


# ---------- по расписанию ----------

MEDALS = ["🥇", "🥈", "🥉"]


async def weekly(bot: Bot) -> None:
    """Воскресенье вечером: в каждом чате топ-3 по сообщениям за неделю получают монеты."""
    from datetime import timedelta

    from bot import db
    now = datetime.now(config.TZ)
    if now.weekday() != catalog.WEEKLY_DAY or now.hour != catalog.WEEKLY_HOUR:
        return
    week = now.strftime("%G-%V")
    days = [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]
    for chat in await db.list_chats():
        if not enabled(chat) or await db.kv_get(f"weekly_{chat['chat_id']}") == week:
            continue
        await db.kv_set(f"weekly_{chat['chat_id']}", week)
        top = [r for r in await db.top_talkers(chat["chat_id"], days, 3) if r["msgs"] >= catalog.WEEKLY_MIN_MSGS]
        if not top:
            continue
        lines = []
        for i, r in enumerate(top):
            prize = catalog.WEEKLY_PRIZES[i]
            await store.add_coins(r["user_id"], prize, r["name"])
            lines.append(f"{MEDALS[i]} {mention(r['user_id'], r['name'])} · {r['msgs']} сообщ. · +{catalog.money(prize)}")
        try:
            await say(bot, chat["chat_id"], await texts.render("eco_weekly", список="\n".join(lines)))
        except Exception as exc:
            log.info("Итоги недели в %s не ушли: %s", chat["chat_id"], exc)


async def tick(bot: Bot) -> None:
    """Раз в минуту: возврат ставок из брошенных костей, призы недели, один раз переход на Жизнь."""
    await weekly(bot)
    for d in await service.refund_expired():
        if d.accepted:
            try:
                await say(bot, d.chat_id, f"🎲 {mention(d.a, d.a_name)} и {mention(d.b, d.b_name)} не докинули кости, "
                                          f"ставки по {catalog.money(d.bet)} вернул")
            except Exception:
                pass
    await migrate_once(bot)
    from bot.economy import bets
    for chat_id, user_id, amount in await bets.refund_expired():   # не кинул за 90 секунд: ставку назад
        try:
            await say(bot, chat_id, f"⏳ Бросок не дождался, вернул {catalog.money(amount)} {mention(user_id, 'игроку')}")
        except Exception:
            pass
    from bot.handlers.economy.life import deliver_births
    await deliver_births(bot)   # кто родился за эту минуту: в чат с кнопкой «Дать имя»


_migrated = False


async def migrate_once(bot: Bot) -> None:
    """Один раз после обновления: балансы x15 и деньги за старых питомцев с письмом в личку."""
    global _migrated
    if _migrated:
        return
    _migrated = True
    from bot.economy import life
    await life.migrate_marriages()   # старые браки (общие) переезжают в чаты
    for user_id, refund, pet_name in await life.migrate():
        try:
            await say(bot, user_id, await texts.render("life_refund", кличка=esc(pet_name),
                                                       сколько=catalog.num(refund)))
        except Exception:
            pass   # не запускал бота в личке: деньги всё равно вернулись
