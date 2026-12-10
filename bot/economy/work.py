"""Работа без Telegram: выбор профессии, смена раз в 4 часа, события, стаж. Цифры: catalog.JOBS, WORK_*.

10 профессий, по 2 на каждую ступень уровня (спокойная и рискованная). Открыты все профессии до твоего уровня,
сменить можно раз в сутки. Стаж: каждые 10 смен в одной профессии +2% к зарплате (до +20%), при смене обнуляется.
Свой особняк: +10%."""

import random
import time

from bot.economy import catalog, life, store


def left_text(seconds: float) -> str:
    h, m = int(seconds // 3600), int(seconds % 3600 // 60)
    return f"{h} ч {m} мин" if h else f"{max(1, m)} мин"


def seniority_pct(shifts: int) -> int:
    return min(catalog.SENIORITY_MAX, shifts // catalog.SENIORITY_STEP * catalog.SENIORITY_PCT)


async def choose(user_id: int, key: str) -> str:
    """'' если выбрал, иначе причина (уровень мал, сменить пока нельзя)."""
    job = catalog.JOBS.get(key)
    if not job:
        return "Такой профессии нет"
    w = await store.wallet(user_id)
    if w["level"] < job["level"]:
        return f"🔒 Нужен уровень {job['level']}\nТвой уровень: {w['level']}"
    if w["job"] == key:
        return f"Ты и так {job['name'].lower()}"
    wait = w["job_set"] + catalog.JOB_CHANGE_EVERY - time.time()
    if w["job"] and wait > 0:
        return f"⏳ Сменить профессию можно через {left_text(wait)}"
    await store.update_wallet(user_id, job=key, job_set=time.time(), job_shifts=0)
    return ""


async def shift(user_id: int, name: str = "") -> dict | str:
    """Смена. Возвращает {'job', 'line', 'pay', 'event', 'senior'} или причину."""
    w = await store.wallet(user_id, name)
    job = catalog.JOBS.get(w["job"])
    if not job:
        return "nojob"
    wait = w["last_work"] + catalog.WORK_EVERY - time.time()
    if wait > 0:
        return f"⏳ Смена будет через {left_text(wait)}"
    base = random.randint(*job["pay"])
    senior = seniority_pct(w["job_shifts"])
    pay = base * (100 + senior) / 100 * await life.income_mult(user_id)
    event = ""
    roll = random.uniform(0, 100)
    acc = 0
    for kind, chance, pct in catalog.WORK_EVENTS:
        acc += chance
        if roll < acc:
            event, pay = kind, pay * pct / 100
            break
    pay = int(round(pay, -1))
    await store.update_wallet(user_id, last_work=time.time(), job_shifts=w["job_shifts"] + 1)
    if pay:
        await store.add_coins(user_id, pay)
    return {"job": job, "line": random.choice(job["lines"]), "pay": pay, "event": event, "senior": senior}


async def status(user_id: int) -> str:
    """Строка для профиля: «🚕 Таксист · стаж +4% · смена через 1 ч 20 мин» или «не работаешь»."""
    w = await store.wallet(user_id)
    job = catalog.JOBS.get(w["job"])
    if not job:
        return "💼 Без работы · /work в чате"
    wait = w["last_work"] + catalog.WORK_EVERY - time.time()
    senior = seniority_pct(w["job_shifts"])
    return (f"💼 {job['emoji']} {job['name']}" + (f" · стаж +{senior}%" if senior else "")
            + (f" · смена через {left_text(wait)}" if wait > 0 else " · смена готова ✅"))
