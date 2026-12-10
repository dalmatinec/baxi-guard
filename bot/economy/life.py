"""Жизнь без Telegram: свадьба, дети, дома, животные, развод. Цифры: catalog.py (HOUSES, LIFE_PETS, BABY_*).

Браки свои в каждом чате: в CRUISE можно быть в браке с одним, в другом чате с другим. Дети рождаются в чате
брака (через 9 часов после согласия, можно ускорить за 💵), в топах браков чата и во всех чатах.
Дома и животные общие на человека: дом у того, кто купил, семья живёт в лучшем доме из двух.
Развод в чате стирает этот брак, его детей и ожидание ребёнка. Дома и животные остаются у хозяев.
Предложения (свадьба, ребёнок) живут в памяти 10 минут."""

import random
import time
from dataclasses import dataclass, field

from bot.economy import catalog, store


def clean_name(name: str) -> str:
    """Имя ребёнка или животного: до 20 символов, без ссылок, @, команд и мата. '' если не подходит."""
    from bot.textutil import is_mat
    name = " ".join((name or "").split())[:20]
    if not name or "http" in name.lower() or "@" in name or name.startswith("/") or "<" in name or is_mat(name):
        return ""
    return name


def cap(text: str) -> str:
    """Служебные сообщения с заглавной буквы, даже если впереди эмодзи: «🔒 Нужен уровень 20»."""
    for i, ch in enumerate(text or ""):
        if ch.isalpha():
            return text[:i] + ch.upper() + text[i + 1:]
    return text


def days_since(ts: float) -> int:
    return max(1, int((time.time() - ts) / 86400) + 1)


# ---------- семья в чате ----------

@dataclass
class Family:
    me: object
    spouse: object | None
    since: float
    home: str                       # ключ дома семьи или ''
    kids: list = field(default_factory=list)
    animals: list = field(default_factory=list)
    chat_id: int = 0

    @property
    def house(self) -> dict | None:
        return catalog.HOUSES.get(self.home)

    @property
    def kids_max(self) -> int:
        return self.house["kids"] if self.house else 0

    @property
    def pets_max(self) -> int:
        return self.house["pets"] if self.house else 0


def best_home(*wallets) -> str:
    keys = [w["house"] for w in wallets if w is not None and w["house"] in catalog.HOUSES]
    return max(keys, key=catalog.HOUSE_ORDER.index) if keys else ""


async def family(user_id: int, chat_id: int = 0, name: str = "") -> Family:
    """Семья человека в этом чате (брак, дети чата) плюс его дом и животные. chat_id=0: без брака."""
    me = await store.wallet(user_id, name)
    m = await store.marriage(chat_id, user_id) if chat_id else None
    spouse = await store.wallet(m["spouse"]) if m else None
    kids = await store.chat_kids(chat_id, user_id, m["spouse"]) if m else []
    animals = await store.animals_of(user_id, m["spouse"] if m else 0)
    return Family(me, spouse, m["since"] if m else 0, best_home(me, spouse), kids, animals, chat_id)


def married_word(spouse_name: str) -> str:
    return f"В браке с {spouse_name}"


def kid_line(k) -> str:
    emoji = "👦" if k["gender"] == "m" else "👧"
    age = catalog.kid_age((time.time() - k["born"]) / 86400)
    return f"{emoji} {k['name'] or 'без имени'} · {age}"


def animal_line(a) -> str:
    info = catalog.LIFE_PETS.get(a["species"], {"emoji": "🐾", "name": "Животное"})
    return f"{info['emoji']} {info['name']} {a['name']}" if a["name"] else f"{info['emoji']} {info['name']}"


async def income_mult(user_id: int) -> float:
    """Свой особняк: +10% к доходу (сообщения, бонус, работа)."""
    house = catalog.HOUSES.get((await store.wallet(user_id))["house"])
    return 1 + (house["bonus"] / 100 if house else 0)


# ---------- предложения: свадьба и ребёнок ----------

@dataclass
class Offer:
    kind: str           # marry / baby
    chat_id: int
    a: int
    a_name: str
    b: int
    b_name: str
    created: float = field(default_factory=time.time)
    id: int = 0


OFFERS: dict[int, Offer] = {}
_next = 0


def _new_offer(kind: str, chat_id: int, a: int, a_name: str, b: int, b_name: str) -> Offer:
    global _next
    for k, o in list(OFFERS.items()):
        if time.time() - o.created > catalog.PROPOSAL_TTL:
            OFFERS.pop(k, None)
    _next += 1
    o = Offer(kind, chat_id, a, a_name, b, b_name, id=_next)
    OFFERS[o.id] = o
    return o


def offer(offer_id: int) -> Offer | None:
    o = OFFERS.get(offer_id)
    return o if o and time.time() - o.created <= catalog.PROPOSAL_TTL else None


async def propose_marry(chat_id: int, a: int, a_name: str, b: int, b_name: str) -> str | Offer:
    if a == b:
        return "На себе жениться нельзя 🙃"
    wa = await store.wallet(a, a_name)
    await store.wallet(b, b_name)
    if await store.marriage(chat_id, a):
        return "Ты уже в браке в этом чате. Сначала /divorce"
    if await store.marriage(chat_id, b):
        return f"{b_name} уже в браке в этом чате"
    if wa["coins"] < catalog.WEDDING_PRICE:
        return (f"💸 Свадьба стоит {catalog.money(catalog.WEDDING_PRICE)}\nУ тебя: {catalog.money(wa['coins'])}")
    if any(o.kind == "marry" and o.a == a and o.chat_id == chat_id for o in OFFERS.values() if offer(o.id)):
        return "Ты уже сделал предложение, подожди ответа"
    return _new_offer("marry", chat_id, a, a_name, b, b_name)


async def accept_marry(o: Offer, user_id: int) -> str:
    if user_id != o.b:
        return "Это предложение не тебе"
    if await store.marriage(o.chat_id, o.a) or await store.marriage(o.chat_id, o.b):
        OFFERS.pop(o.id, None)
        return "Кто-то из вас уже в браке в этом чате"
    if not await store.spend(o.a, catalog.WEDDING_PRICE):
        OFFERS.pop(o.id, None)
        return "У того, кто предлагал, не хватило на свадьбу"
    await store.marry(o.chat_id, o.a, o.b)
    OFFERS.pop(o.id, None)
    return ""


async def propose_baby(chat_id: int, a: int, a_name: str) -> str | Offer:
    fam = await family(a, chat_id, a_name)
    if not fam.spouse:
        return "Дети только в браке: сначала /marry"
    if not fam.house:
        return "Детям нужен дом. Купить: /shop в личке бота"
    if len(fam.kids) >= fam.kids_max:
        return (f"В доме «{fam.house['name']}» места на {fam.kids_max} "
                f"{'ребёнка' if fam.kids_max == 1 else 'детей'}. Нужен дом побольше")
    if await store.birth(chat_id, a, fam.spouse["user_id"]):
        return "🤰 Вы уже ждёте ребёнка"
    if any(o.kind == "baby" and o.chat_id == chat_id and a in (o.a, o.b) for o in OFFERS.values() if offer(o.id)):
        return "Вы уже решаете про ребёнка, ждём ответа"
    return _new_offer("baby", chat_id, a, a_name, fam.spouse["user_id"], fam.spouse["name"])


async def accept_baby(o: Offer, user_id: int, thread: int = 0) -> str | float:
    """Согласие на ребёнка: ставим ожидание на 9 часов. Возвращает, когда родится, или причину."""
    if user_id != o.b:
        return "Решает вторая половинка"
    OFFERS.pop(o.id, None)
    m = await store.marriage(o.chat_id, o.a)
    if not m or m["spouse"] != o.b:
        return "Вы уже не в браке"
    if await store.birth(o.chat_id, o.a, o.b):
        return "Вы уже ждёте ребёнка"
    due = time.time() + catalog.BABY_HOURS * 3600
    await store.add_birth(o.chat_id, o.a, o.b, due, thread)
    return due


def speedup_price(w) -> int:
    """Ускорить рождение: примерно 2 смены своей работы (выгоднее подождать, но и не грабёж), не меньше минимума."""
    job = catalog.JOBS.get(w["job"]) if w["job"] else None
    top = job["pay"][1] if job else 0
    return max(catalog.BABY_SPEEDUP_MIN, top * 2)


async def speed_up(chat_id: int, user_id: int) -> str | int:
    """Ускорить за 💵: ребёнок родится в ближайшую минуту. Возвращает цену или причину."""
    m = await store.marriage(chat_id, user_id)
    if not m or not await store.birth(chat_id, user_id, m["spouse"]):
        return "Вы сейчас не ждёте ребёнка"
    w = await store.wallet(user_id)
    price = speedup_price(w)
    if not await store.spend(user_id, price):
        return f"💸 Ускорить стоит {catalog.money(price)}\nУ тебя: {catalog.money(w['coins'])}"
    await store.set_birth_due(chat_id, user_id, m["spouse"], time.time())
    return price


async def born_now() -> list[tuple]:
    """Кто родился к этому моменту: [(чат, родитель1, родитель2, id ребёнка, пол, ветка)]."""
    out = []
    for b in await store.due_births(time.time()):
        await store.delete_birth(b["chat_id"], b["p1"], b["p2"])
        if not await store.marriage(b["chat_id"], b["p1"]):
            continue
        gender = random.choice("mf")
        kid_id = await store.add_chat_kid(b["chat_id"], b["p1"], b["p2"], gender)
        out.append((b["chat_id"], b["p1"], b["p2"], kid_id, gender, b["thread"]))
    return out


# ---------- развод ----------

async def divorce(chat_id: int, user_id: int) -> dict | str:
    """Стирает брак в этом чате, его детей и ожидание ребёнка. Дома и животные остаются у хозяев."""
    fam = await family(user_id, chat_id)
    if not fam.spouse:
        return "Ты не в браке в этом чате"
    other = fam.spouse["user_id"]
    out = {"spouse_id": other, "spouse_name": fam.spouse["name"], "days": days_since(fam.since),
           "kids": [k["name"] for k in fam.kids if k["name"]], "animals": []}
    await store.unmarry(chat_id, user_id, other)
    return out


# ---------- дома ----------

async def buy_house(user_id: int, key: str) -> str | int:
    """Покупка дома. Старый свой дом продаётся за 70% автоматически. Возвращает вернувшуюся за старый сумму."""
    house = catalog.HOUSES.get(key)
    if not house:
        return "Такого дома нет"
    w = await store.wallet(user_id)
    old = w["house"]
    if old and catalog.HOUSE_ORDER.index(old) >= catalog.HOUSE_ORDER.index(key):
        return "У тебя уже такой дом или лучше"
    back = catalog.sell_price(w["house_price"]) if old else 0
    if w["coins"] + back < house["price"]:
        return (f"💸 {house['name']} стоит {catalog.money(house['price'])}\nУ тебя: {catalog.money(w['coins'])}"
                + (f", за старый дом вернётся {catalog.money(back)}" if back else ""))
    if back:
        await store.add_coins(user_id, back)
    if not await store.spend(user_id, house["price"]):
        if back:
            await store.add_coins(user_id, -back)
        return "💸 Не хватает денег"
    await store.update_wallet(user_id, house=key, house_price=house["price"])
    return back


async def sell_house(user_id: int) -> str | int:
    w = await store.wallet(user_id)
    if not w["house"]:
        return "У тебя нет своего дома"
    if await store.animals_of(user_id):
        return "Нельзя: животным будет негде жить. Сначала продай их или купи дом побольше"
    for m in await store.marriages_of(user_id):   # дети в браках по чатам: хватит ли места у второй половинки
        sw = await store.wallet(m["spouse"])
        rest = catalog.HOUSES.get(sw["house"])
        if len(await store.chat_kids(m["chat_id"], user_id, m["spouse"])) > (rest["kids"] if rest else 0):
            return "Нельзя: детям будет негде жить. Сначала купи дом побольше"
    back = catalog.sell_price(w["house_price"])
    await store.update_wallet(user_id, house="", house_price=0)
    await store.add_coins(user_id, back)
    return back


# ---------- животные (у хозяина, место по его дому) ----------

async def buy_animal(user_id: int, species: str) -> str | int:
    """Возвращает id животного (имя пишут следом) или причину."""
    info = catalog.LIFE_PETS.get(species)
    if not info:
        return "Такого животного нет"
    w = await store.wallet(user_id)
    house = catalog.HOUSES.get(w["house"])
    if not house:
        return "Животным нужен дом: 🏠 Дома"
    if house["tier"] < info["tier"]:
        need = next(h["name"] for h in catalog.HOUSES.values() if h["tier"] >= info["tier"])
        return f"{info['name']} в доме «{house['name']}» не поместится. Нужен дом от «{need}»"
    mine = await store.animals_of(user_id)
    if len(mine) >= house["pets"]:
        return f"В доме «{house['name']}» места на {house['pets']} животн. Нужен дом побольше"
    discount = catalog.perks_for(w["level"])["food"]
    price = info["price"] * (100 - discount) // 100
    if not await store.spend(user_id, price):
        return f"💸 {info['name']} стоит {catalog.money(price)}\nУ тебя: {catalog.money(w['coins'])}"
    return await store.add_animal(user_id, species, "", price)


async def sell_animal(user_id: int, animal_id: int) -> str | int:
    a = await store.animal(animal_id)
    if not a or a["owner_id"] != user_id:
        return "Это не твоё животное"
    back = catalog.sell_price(a["price"])
    await store.delete_animal(animal_id)
    await store.add_coins(user_id, back)
    return back


# ---------- старые браки (общие на всех) переносим в чаты, один раз ----------

async def migrate_marriages() -> None:
    """Браки, заключённые до «браков по чатам», переезжают в чат, где оба писали; туда же их дети."""
    from bot import db
    from bot.db import conn
    if await db.kv_get("life_chat_marriages") == "1":
        return
    await db.kv_set("life_chat_marriages", "1")
    async with conn().execute("SELECT user_id, spouse, married_at FROM eco_users WHERE spouse != 0 AND user_id < spouse") as cur:
        pairs = list(await cur.fetchall())
    for a, b, since in pairs:
        async with conn().execute("SELECT u1.chat_id FROM users u1 JOIN users u2 ON u2.chat_id = u1.chat_id "
                                  "AND u2.user_id = ? WHERE u1.user_id = ? ORDER BY u1.msg_count DESC LIMIT 1",
                                  (b, a)) as cur:
            row = await cur.fetchone()
        if row:
            chat_id = row[0]
            await conn().executemany("INSERT OR IGNORE INTO eco_marriages (chat_id, user_id, spouse, since) "
                                     "VALUES (?, ?, ?, ?)", [(chat_id, a, b, since or time.time()),
                                                             (chat_id, b, a, since or time.time())])
            await conn().execute("UPDATE eco_kids SET chat_id = ? WHERE chat_id = 0 AND ((parent1 = ? AND parent2 = ?) "
                                 "OR (parent1 = ? AND parent2 = ?))", (chat_id, a, b, b, a))
    await conn().execute("UPDATE eco_users SET spouse = 0, married_at = 0")
    await conn().commit()


# ---------- переход со старых питомцев и x15 (один раз) ----------

async def migrate() -> list[tuple[int, int, str]]:
    """Умножает все балансы на 15 и возвращает деньги за старых питомцев и примерно за их корм.
    Возвращает [(user_id, сколько вернули, кличка)], чтобы написать людям в личку. Повторно не срабатывает."""
    from bot import db
    from bot.db import conn
    if await db.kv_get("life_migrated") == "1":
        return []
    await db.kv_set("life_migrated", "1")   # сначала флаг: даже если упадём посередине, второй раз не умножим
    await conn().execute("UPDATE eco_users SET coins = coins * 15, earned = earned * 15")
    out = []
    for pet in await store.all_pets():
        info = catalog.OLD_PETS.get(pet["species"])
        if not info:
            continue
        name, emoji, food_price, food_xp = info["food"]
        food = min(int(pet["xp"] * food_price / max(1, food_xp)), info["price"] * 3)   # примерно сколько ушло на корм
        refund = (info["price"] + food) * 15
        await conn().execute("UPDATE eco_users SET coins = coins + ? WHERE user_id = ?", (refund, pet["user_id"]))
        out.append((pet["user_id"], refund, pet["name"] or info["name"]))
    await conn().execute("DELETE FROM eco_pets")
    for key, (coins, *_) in catalog.COIN_PACKS.items():   # названия пакетов в магазине звёзд
        await conn().execute("UPDATE shop_items SET title = ? WHERE key = ?", (f"💵 {catalog.num(coins)}", key))
    await conn().commit()
    # свои тексты владельца с 🪙 тоже переводим на 💵
    from bot.services import texts
    for key in texts.TEXTS:
        own = await db.kv_get(key)
        if own and "🪙" in own:
            await db.kv_set(key, own.replace("🪙", catalog.CUR))
    return out
