"""OpenRouter: один ключ к нейросетям, которые видят картинки (👁 зрение) и рисуют (🎨 рисование).
Ключ OPENROUTER_API_KEY в .env. Оплата заранее на openrouter.ai, лимит трат стоит и на самом ключе.

Здесь общее для зрения и рисования: настройки (kv «or_cfg»), месячный потолок трат на обе фишки вместе,
счётчики в день на чат, и сам запрос. Цена каждого запроса берётся из ответа OpenRouter (usage.cost)."""

import json
import logging
from datetime import datetime

import httpx

from bot import config, db

log = logging.getLogger(__name__)

URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULTS = {
    "vision_on": 0, "draw_on": 0,
    "vision_day": 30, "draw_day": 3,           # на чат в день
    "month_cap": 5.0,                          # $ в месяц на зрение и рисование вместе
    "vision_model": "google/gemini-2.5-flash-lite",
    "draw_model": "black-forest-labs/flux.2-klein-4b",
}
STEPS = {"vision_day": (10, 20, 30, 50, 100), "draw_day": (1, 2, 3, 5, 10), "month_cap": (2.0, 3.0, 5.0, 10.0, 20.0)}
# если OpenRouter не прислал цену: примерно столько стоит одно фото и одна картинка
FALLBACK_COST = {"vision": 0.0005, "draw": 0.014}

_client: httpx.AsyncClient | None = None
LAST_ERROR = ""   # последняя ошибка OpenRouter: показываем в админке при проверке


def available() -> bool:
    return bool(config.OPENROUTER_API_KEY)


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=90, headers={
            "Authorization": f"Bearer {config.OPENROUTER_API_KEY}",
            "HTTP-Referer": "https://t.me/baksi_robot", "X-Title": "Baksi bot"})
    return _client


async def settings() -> dict:
    try:
        saved = json.loads(await db.kv_get("or_cfg") or "{}")
    except ValueError:
        saved = {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


async def save(**changes) -> dict:
    cur = await settings()
    cur.update({k: v for k, v in changes.items() if k in DEFAULTS})
    await db.kv_set("or_cfg", json.dumps(cur))
    return cur


# ---------- расход ----------

def _today() -> str:
    return datetime.now(config.TZ).strftime("%Y-%m-%d")


async def month_spent(month: str | None = None) -> dict:
    """{"vision": $, "draw": $, "vision_n": шт, "draw_n": шт} за месяц."""
    try:
        return json.loads(await db.kv_get("or_month:" + (month or _today()[:7])) or "{}")
    except ValueError:
        return {}


async def day_usage() -> dict:
    """{"vision": {chat_id: шт}, "draw": {chat_id: шт}} за сегодня."""
    try:
        return json.loads(await db.kv_get("or_day:" + _today()) or "{}")
    except ValueError:
        return {}


async def left_today(kind: str, chat_id: int) -> int:
    cfg, u = await settings(), await day_usage()
    return max(0, cfg[f"{kind}_day"] - u.get(kind, {}).get(str(chat_id), 0))


async def under_cap() -> bool:
    cfg, m = await settings(), await month_spent()
    return m.get("vision", 0) + m.get("draw", 0) < float(cfg["month_cap"])


async def count(kind: str, chat_id: int, cost: float | None) -> None:
    u = await day_usage()
    u.setdefault(kind, {})[str(chat_id)] = u.get(kind, {}).get(str(chat_id), 0) + 1
    await db.kv_set("or_day:" + _today(), json.dumps(u))
    m = await month_spent()
    m[kind] = round(m.get(kind, 0) + (cost if cost is not None else FALLBACK_COST[kind]), 6)
    m[f"{kind}_n"] = m.get(f"{kind}_n", 0) + 1
    await db.kv_set("or_month:" + _today()[:7], json.dumps(m))


# ---------- запрос ----------

async def ask(payload: dict) -> tuple[dict | None, float | None]:
    """(ответ, цена в $) или (None, None). В ответе цена usage.cost, если OpenRouter её прислал."""
    global LAST_ERROR
    if not available():
        LAST_ERROR = "нет ключа OPENROUTER_API_KEY в .env"
        return None, None
    body = {**payload, "usage": {"include": True}}
    try:
        resp = await _http().post(URL, json=body)
        if resp.status_code != 200:
            LAST_ERROR = f"{resp.status_code}: {resp.text[:200]}"
            log.warning("OpenRouter ответил %s: %s", resp.status_code, resp.text[:300])
            return None, None
        data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        LAST_ERROR = f"не ответил: {exc}"[:200]
        log.warning("OpenRouter недоступен: %s", exc)
        return None, None
    if data.get("error"):
        LAST_ERROR = str(data["error"])[:200]
        log.warning("OpenRouter ошибка: %s", str(data["error"])[:300])
        return None, None
    LAST_ERROR = ""
    cost = (data.get("usage") or {}).get("cost")
    return data, (float(cost) if isinstance(cost, (int, float)) else None)
