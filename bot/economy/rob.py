"""Ограбление без Telegram: проверки, шанс, добыча, штраф. Цифры владелец меняет: /admin → Деньги →
💵 Деньги и Жизнь → 🦹 Ограбление (kv «rob_cfg»).

Ответом на сообщение: /rob или «ограбить». Удача (по умолчанию 40%): забираешь 5-15% наличных жертвы, не больше
50 000 💵. Провал: штраф половина от того, что хотел унести (но не больше половины своих денег), уходит жертве. Защита: грабить раз в
2 часа, одного и того же не чаще раза в 6 часов, у жертвы не меньше 500 💵, сам с собой минимум 500 💵 (было бы
чем платить штраф), жертва писала в этом чате за последние сутки. Нельзя грабить создателя, себя и ботов."""

import json
import random
import time

from bot import config, db
from bot.economy import catalog, store

DEFAULTS = {"chance": 40, "loot": "5-15", "cooldown_h": 2, "same_h": 6, "min_victim": 500, "min_self": 500,
            "max_take": 50_000, "active_h": 24}
CHANCE_STEPS = (25, 40, 55)
LOOT_STEPS = ("3-8", "5-15", "10-25")
COOLDOWN_STEPS = (1, 2, 4)
MAX_STEPS = (10_000, 50_000, 200_000)
_pairs: dict[tuple[int, int], float] = {}   # (вор, жертва) → когда грабил


async def cfg() -> dict:
    try:
        saved = json.loads(await db.kv_get("rob_cfg", "{}") or "{}")
    except ValueError:
        saved = {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


async def set_cfg(**changes) -> dict:
    c = await cfg()
    c.update({k: v for k, v in changes.items() if k in DEFAULTS})
    await db.kv_set("rob_cfg", json.dumps(c))
    return c


def _left(seconds: float) -> str:
    h, m = int(seconds // 3600), int(seconds % 3600 // 60)
    return f"{h} ч {m} мин" if h else f"{max(1, m)} мин"


async def check(chat_id: int, thief_id: int, victim_id: int, victim_is_bot: bool) -> str:
    """'' если грабить можно, иначе причина для служебного ответа."""
    c = await cfg()
    if victim_is_bot:
        return "🤖 У ботов карманы пустые"
    if victim_id == thief_id:
        return "🤨 Себя ограбить не выйдет"
    if victim_id in config.CREATOR_IDS:
        return "🛡 Создателя не грабят. Даже не думай"
    now = time.time()
    w = await store.wallet(thief_id)
    wait = w["last_rob"] + c["cooldown_h"] * 3600 - now
    if wait > 0:
        return f"⏳ Следующее ограбление через {_left(wait)}"
    wait = _pairs.get((thief_id, victim_id), 0) + c["same_h"] * 3600 - now
    if wait > 0:
        return f"⏳ Этого человека ты уже грабил. Снова через {_left(wait)}"
    if w["coins"] < c["min_self"]:
        return f"💸 Нужно хотя бы {catalog.money(c['min_self'])} на руках, вдруг попадёшься и придётся платить штраф"
    v = await store.wallet(victim_id)
    if v["coins"] < c["min_victim"]:
        return f"🙅 У него меньше {catalog.money(c['min_victim'])}, грабить нечего"
    row = await db.get_user(chat_id, victim_id)
    if not row or now - (row["last_seen"] or 0) > c["active_h"] * 3600:
        return "😴 Он давно не писал в чате. Спящих не грабим"
    return ""


async def attempt(thief_id: int, victim_id: int) -> dict:
    """Само ограбление (проверки уже прошли). {'ok', 'amount', 'thief_coins'}."""
    c = await cfg()
    lo, _, hi = str(c["loot"]).partition("-")
    v = await store.wallet(victim_id)
    want = min(int(v["coins"] * random.uniform(float(lo), float(hi or lo)) / 100), int(c["max_take"]))
    want = max(want, 1)
    now = time.time()
    await store.update_wallet(thief_id, last_rob=now)
    _pairs[(thief_id, victim_id)] = now
    if random.uniform(0, 100) < c["chance"] and await store.spend(victim_id, want):
        coins = await store.add_coins(thief_id, want)
        return {"ok": True, "amount": want, "thief_coins": coins}
    fine = min(max(want // 2, 1), (await store.wallet(thief_id))["coins"] // 2)   # но не больше половины своих
    if fine and await store.spend(thief_id, fine):
        await store.add_coins(victim_id, fine)
    else:
        fine = 0
    return {"ok": False, "amount": fine, "thief_coins": (await store.wallet(thief_id))["coins"]}
