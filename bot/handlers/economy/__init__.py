"""Экономика: 💵, уровни, Жизнь, кости.

  life.py     Жизнь в чате и в личке: свадьба, дети, дома, животные, развод, магазин /shop
  rob.py      ограбление: /rob или «ограбить» ответом
  chat.py     команды в чатах: кошелёк, бонус, топы, кости, переводы
  profile.py  личка бота: профиль у каждого свой, магазин, пополнение звёздами и криптой, как заработать
  common.py   общее: тексты профиля и топов, кнопки
Логика без Telegram: bot/economy/."""

from aiogram import Router

from bot.handlers.economy import bets, chat, life, profile, rob, work

router = Router(name="economy")
router.include_routers(life.router, work.router, bets.router, rob.router, chat.router, profile.router)
