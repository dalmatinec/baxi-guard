"""Логика экономики без Telegram: начисления за сообщения, бонус дня, переводы, ник, кости.
Кошелёк общий на человека (во всех чатах один). Семья, дома и животные: life.py. Обработчики: bot/handlers/economy/,
картинки: bot/economy/cards.py, цифры: bot/economy/catalog.py."""

import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from bot import config
from bot.economy import catalog, store


def today() -> str:
    return datetime.now(config.TZ).strftime("%Y-%m-%d")


# ---------- опыт и монеты за сообщения ----------

async def on_message(chat_id: int, user_id: int, name: str, text: str) -> dict:
    """Сообщение в чате. Два счёта опыта:
      ранг в этом чате: не чаще раза в 30 секунд в этом чате;
      общий уровень и монеты: не чаще раза в 30 секунд во всех чатах вместе (плюшки зависят от него).
    Возвращает {'chat': (старый, новый) или None, 'global': (старый, новый) или None}."""
    out = {"chat": None, "global": None}
    text = (text or "").strip()
    if len(text) < catalog.MIN_TEXT or text.startswith("/"):
        return out
    now = time.time()
    r = await store.chat_rank(chat_id, user_id, name)
    if now - r["last_award"] >= catalog.AWARD_COOLDOWN:
        cxp = r["xp"] + random.randint(*catalog.XP_PER_MSG)
        clevel = catalog.level_for(cxp)
        await store.update_chat_rank(chat_id, user_id, xp=cxp, level=clevel, last_award=now)
        if clevel > r["level"]:
            out["chat"] = (r["level"], clevel)
    out["global"] = await _global_award(user_id, name, now)
    return out


async def _global_award(user_id: int, name: str, now: float) -> tuple[int, int] | None:
    w = await store.wallet(user_id, name)
    if now - w["last_award"] < catalog.AWARD_COOLDOWN:
        return None
    xp = w["xp"] + random.randint(*catalog.XP_PER_MSG)
    got = random.randint(*catalog.COINS_PER_MSG) + catalog.perks_for(w["level"])["coins"]   # плюшка ранга
    if w["house"] == "mansion":
        from bot.economy import life
        got = round(got * await life.income_mult(user_id))   # особняк в семье: +10%
    level = catalog.level_for(xp)
    await store.update_wallet(user_id, xp=xp, coins=w["coins"] + got, earned=w["earned"] + got, level=level,
                              last_award=now)
    return (w["level"], level) if level > w["level"] else None


# ---------- бонус дня ----------

def bonus_ready(w) -> bool:
    return w["bonus_day"] != today()


async def claim_bonus(user_id: int, name: str) -> tuple[int, int] | None:
    """Бонус раз в день. Возвращает (сколько дали, серия дней) или None, если уже забирал."""
    w = await store.wallet(user_id, name)
    if not bonus_ready(w):
        return None
    yesterday = (datetime.now(config.TZ) - timedelta(days=1)).strftime("%Y-%m-%d")
    streak = w["streak"] + 1 if w["bonus_day"] == yesterday else 1
    amount = min(catalog.BONUS_BASE + catalog.BONUS_STEP * (streak - 1), catalog.BONUS_MAX)
    amount = round(amount * (100 + catalog.perks_for(w["level"])["bonus"]) / 100)   # плюшка ранга
    from bot.economy import life
    amount = round(amount * await life.income_mult(user_id))
    await store.update_wallet(user_id, coins=w["coins"] + amount, earned=w["earned"] + amount, bonus_day=today(),
                              streak=streak)
    return amount, streak


def next_bonus(streak: int, level: int = 1) -> int:
    base = min(catalog.BONUS_BASE + catalog.BONUS_STEP * streak, catalog.BONUS_MAX)
    return round(base * (100 + catalog.perks_for(level)["bonus"]) / 100)


# ---------- переводы и ник ----------

async def gift(from_id: int, from_name: str, to_id: int, to_name: str, amount: int) -> str:
    if from_id == to_id:
        return "себе переводить нельзя 🙃"
    if amount < catalog.GIFT_MIN:
        return f"минимум {catalog.money(catalog.GIFT_MIN)}"
    await store.wallet(from_id, from_name)
    if not await store.spend(from_id, amount):
        return "не хватает монет"
    await store.add_coins(to_id, amount, to_name)
    return ""


async def buy_look(user_id: int) -> str:
    """Свой ник и премиум-эмодзи навсегда за монеты. Сам вид настраивается в личке бота."""
    from bot import db
    perks = await db.get_perks(user_id)
    if perks and perks["look_forever"]:
        return "у тебя уже есть свой ник навсегда"
    if not await store.spend(user_id, catalog.NICK_PRICE):
        return f"нужно {catalog.money(catalog.NICK_PRICE)}"
    await db.set_perks(user_id, look_forever=1)
    return ""


# ---------- кости: ставка ответом на сообщение (игра идёт в чате, монеты общие) ----------

@dataclass
class Duel:
    chat_id: int
    a: int
    a_name: str
    b: int
    b_name: str
    bet: int
    accepted: bool = False
    rolls: dict = field(default_factory=dict)     # кто сколько выбросил
    created: float = field(default_factory=time.time)
    id: int = 0


# Несколько игр в кости в чате одновременно (до DUEL_MAX). Каждый человек может быть только в одной игре чата,
# поэтому его кубик всегда однозначно относится к его игре, а ставки и игроки не путаются.
DUELS: dict[int, Duel] = {}       # номер игры → игра
DUEL_TIMEOUT = 180
DUEL_MAX = 10
_next_id = 0


def _alive(d: Duel) -> bool:
    return time.time() - d.created <= DUEL_TIMEOUT


def chat_duels(chat_id: int) -> list[Duel]:
    return [d for d in DUELS.values() if d.chat_id == chat_id and _alive(d)]


def duel_of(chat_id: int, user_id: int) -> Duel | None:
    """Игра, в которой человек сейчас участвует в этом чате."""
    return next((d for d in chat_duels(chat_id) if user_id in (d.a, d.b)), None)


def get_duel(duel_id: int) -> Duel | None:
    d = DUELS.get(duel_id)
    return d if d and _alive(d) else None


def active_duel(chat_id: int) -> Duel | None:
    """Совместимость: любая живая игра в чате."""
    games = chat_duels(chat_id)
    return games[0] if games else None


async def start_duel(chat_id: int, a: int, a_name: str, b: int, b_name: str, bet: int) -> str | Duel:
    """Вызов на кости. Возвращает игру или текст, почему нельзя."""
    global _next_id
    await refund_expired()
    if not catalog.DICE_MIN <= bet <= catalog.DICE_MAX:
        return f"ставка от {catalog.num(catalog.DICE_MIN)} до {catalog.money(catalog.DICE_MAX)}"
    if a == b:
        return "с собой играть нельзя 🙃"
    if duel_of(chat_id, a):
        return "ты уже в игре, доиграй сначала 🎲"
    if duel_of(chat_id, b):
        return f"{b_name} сейчас уже играет, подожди"
    if len(chat_duels(chat_id)) >= DUEL_MAX:
        return f"в чате уже {DUEL_MAX} игр в кости, подождите, пока кто-нибудь доиграет"
    w = await store.wallet(a, a_name)
    if w["coins"] < bet:
        return f"у тебя только {catalog.money(w['coins'])}"
    _next_id += 1
    d = Duel(chat_id, a, a_name, b, b_name, bet, id=_next_id)
    DUELS[d.id] = d
    return d


def _pick(chat_id: int, user_id: int, duel_id: int | None) -> Duel | None:
    if duel_id:
        d = get_duel(duel_id)
        return d if d and d.chat_id == chat_id else None
    return duel_of(chat_id, user_id)   # старые кнопки без номера игры


async def accept_duel(chat_id: int, user_id: int, duel_id: int | None = None) -> tuple[str, Duel | None]:
    d = _pick(chat_id, user_id, duel_id)
    if not d or d.accepted:
        return "игра уже закончилась", None
    if user_id != d.b:
        return "это не тебе вызов", None
    await store.wallet(d.b, d.b_name)
    if not await store.spend(d.a, d.bet):
        DUELS.pop(d.id, None)
        return "у вызвавшего уже не хватает монет", None
    if not await store.spend(d.b, d.bet):
        await store.add_coins(d.a, d.bet)
        DUELS.pop(d.id, None)
        return f"у тебя не хватает, нужно {catalog.money(d.bet)}", None
    d.accepted, d.created = True, time.time()
    return "", d


async def roll(chat_id: int, user_id: int, value: int) -> tuple[str, Duel | None]:
    """Кубик от участника. Возвращает ('wait'|'tie'|'done'|'', игра). Кубик идёт в игру того, кто кинул;
    кубики людей не из игры и лишние кубики игнорируются."""
    d = duel_of(chat_id, user_id)
    if not d or not d.accepted or user_id in d.rolls:
        return "", None
    d.rolls[user_id] = value   # кто первым кинул, тот и первый: очерёдность не важна
    d.created = time.time()   # пока кидают, игра не протухает
    if len(d.rolls) < 2:
        return "wait", d
    if d.rolls[d.a] == d.rolls[d.b]:
        d.rolls.clear()
        return "tie", d
    winner = d.a if d.rolls[d.a] > d.rolls[d.b] else d.b
    await store.add_coins(winner, d.bet * 2)
    DUELS.pop(d.id, None)
    return "done", d


async def give_up(chat_id: int, user_id: int, duel_id: int | None = None) -> tuple[str, Duel | None]:
    """Сдаться. До принятия: вызов просто отменяется. После: банк забирает соперник."""
    d = _pick(chat_id, user_id, duel_id)
    if not d or user_id not in (d.a, d.b):
        return "", None
    DUELS.pop(d.id, None)
    if not d.accepted:
        return "cancel", d
    await store.add_coins(d.b if user_id == d.a else d.a, d.bet * 2)
    return "lost", d


async def refund_expired() -> list[Duel]:
    """Возвращает ставки, если игру в кости бросили посередине."""
    gone = []
    for duel_id, d in list(DUELS.items()):
        if time.time() - d.created > DUEL_TIMEOUT:
            DUELS.pop(duel_id, None)
            if d.accepted:
                await store.add_coins(d.a, d.bet)
                await store.add_coins(d.b, d.bet)
            gone.append(d)
    return gone
