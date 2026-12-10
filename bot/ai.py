"""Запросы к нейросети через API в формате OpenAI.
Следит за дневным лимитом трат: кончился лимит, функции возвращают None,
и бот отвечает фразами из базы."""

import asyncio
import json
import logging
from contextvars import ContextVar
import re
import time

import httpx

from bot import config, db

log = logging.getLogger(__name__)

_client: httpx.AsyncClient | None = None
_slots = asyncio.Semaphore(3)  # не больше 3 запросов к ИИ одновременно


def enabled() -> bool:
    return bool(config.AI_API_KEY)


async def budget_left() -> bool:
    return enabled() and await db.spent_today() < config.DAILY_LIMIT_USD


def is_peak(now=None) -> bool:
    """Часы пика у сервиса (по UTC, пн-пт): в это время всё дороже в PRICE_PEAK_X раз."""
    from datetime import datetime, timezone
    now = now or datetime.now(timezone.utc)
    if now.weekday() >= 5:
        return False
    for part in config.PEAK_HOURS_UTC.replace(" ", "").split(","):
        if "-" in part:
            start, end = (int(x) for x in part.split("-", 1))
            if start <= now.hour < end:
                return True
    return False


def cost(tok_in: int, tok_out: int, tok_cached: int = 0, now=None) -> float:
    """Цена запроса как в счёте сервиса: вход вне кэша, вход из кэша (характер и правила), ответ, плюс часы пика."""
    tok_cached = min(tok_cached, tok_in)
    usd = ((tok_in - tok_cached) * config.PRICE_IN + tok_cached * config.PRICE_CACHE
           + tok_out * config.PRICE_OUT) / 1e6
    return usd * (config.PRICE_PEAK_X if is_peak(now) else 1)


def cached_tokens(usage: dict) -> int:
    """Сколько входа пришло из кэша: у одних сервисов prompt_cache_hit_tokens, у других prompt_tokens_details."""
    details = usage.get("prompt_tokens_details") or {}
    return int(usage.get("prompt_cache_hit_tokens") or details.get("cached_tokens") or 0)


# вызывается после каждого запроса с ценой и чатом (регистрирует services/plans: дневной лимит пробных чатов)
on_spend = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            base_url=config.AI_BASE_URL,
            headers={"Authorization": f"Bearer {config.AI_API_KEY}"},
            timeout=config.AI_TIMEOUT,
        )
    return _client


async def close() -> None:
    if _client is not None:
        await _client.aclose()


# Чат, для которого сейчас работает бот (ставит GroupTracker и планировщик), и проверка тарифа
# (её регистрирует services/plans): у бесплатных чатов нейросеть выключена или ограничена.
CURRENT_CHAT: ContextVar = ContextVar("current_chat", default=None)
gate = None
# режим «меня обновляют» (services/maint): до этого времени нейросеть не вызывается вообще
PAUSED_UNTIL = 0.0
# почему последний chat() вернул None, и когда подряд не было связи с сервисом (для сообщения владельцу)
LAST_FAIL = ""
NET_FAILS: list[float] = []


def _net_fail() -> None:
    NET_FAILS.append(time.time())
    del NET_FAILS[:-50]


def net_down_minutes() -> float:
    """Сколько минут подряд нет связи с сервисом нейросети (0, если последний запрос прошёл)."""
    return (time.time() - NET_FAILS[0]) / 60 if len(NET_FAILS) >= 3 else 0.0


# штраф за повторы слов в ответах (frequency/presence penalty); если сервис его не примет, выключаем сами
_penalty_ok = True
# У DeepSeek V4 (deepseek-flash) режим «размышления» включён по умолчанию: модель сначала пишет скрытые
# рассуждения (платные токены ответа, медленнее), а при маленьком max_tokens ответ вообще выходит пустым.
# Боту для чата он не нужен, выключаем. Если сервис параметр не знает (другие модели), убираем его сами.
_thinking_param = True
# вид запроса для разбивки расхода в админке: reply ответы, memory заметки, results итоги и т.д.
KINDS = {"reply": "💬 ответы в чате", "memory": "🧠 заметки о людях", "results": "📊 итоги дня",
         "event": "🎉 приветствия, вопрос дня, оживление", "quiz": "🎯 викторины", "joke": "😂 шутки",
         "roast": "🔥 прожарки", "summary": "📝 что тут было", "life": "💍 тосты и шутки Жизни",
         "guard": "🛡 защита создателя", "horo": "🔮 гороскопы", "news": "📰 новости", "search": "🌐 решить, нужен ли поиск", "draw": "🎨 придумать картинку", "check": "🧪 проверки из админки"}


async def chat_as(kind: str, messages: list[dict], **kw) -> str | None:
    """То же, что chat, но с пометкой, на что запрос (для разбивки расхода)."""
    return await chat(messages, kind=kind, **kw)


async def chat_json_as(kind: str, messages: list[dict], **kw) -> dict | None:
    return await chat_json(messages, kind=kind, **kw)


async def chat(messages: list[dict], max_tokens: int | None = None,
               temperature: float | None = None, json_mode: bool = False, kind: str = "reply",
               penalties: bool = False) -> str | None:
    """Один запрос к модели. None, если ИИ выключен, лимит исчерпан, тариф чата не позволяет или ошибка.
    Почему None, видно в LAST_FAIL: "limit" (лимит, пауза, тариф) или "net" (сервис не ответил или ошибка)."""
    global LAST_FAIL
    LAST_FAIL = "limit"
    if time.time() < PAUSED_UNTIL:
        return None
    if not await budget_left():
        return None
    row = CURRENT_CHAT.get()
    if row is not None and gate is not None and not gate(row):
        return None
    LAST_FAIL = "net"
    payload = {
        "model": config.AI_MODEL,
        "messages": messages,
        "max_tokens": max_tokens or config.AI_MAX_TOKENS,
        "temperature": config.AI_TEMPERATURE if temperature is None else temperature,
        "stream": False,
    }
    global _penalty_ok, _thinking_param
    if _thinking_param and config.AI_NO_THINKING:
        payload["thinking"] = {"type": "disabled"}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if penalties and _penalty_ok and config.AI_FREQ_PENALTY:
        payload["frequency_penalty"] = config.AI_FREQ_PENALTY
        payload["presence_penalty"] = config.AI_PRES_PENALTY
    async with _slots:
        try:
            resp = await _http().post("/chat/completions", json=payload)
            if resp.status_code == 400 and "thinking" in payload and "thinking" in resp.text.lower():
                log.warning("Сервис не знает параметр thinking, убираю его: %s", resp.text[:200])
                _thinking_param = False
                payload.pop("thinking")
                resp = await _http().post("/chat/completions", json=payload)
            if resp.status_code == 400 and "frequency_penalty" in payload:
                log.warning("Сервис не принял штраф за повторы, выключаю его: %s", resp.text[:200])
                _penalty_ok = False
                payload.pop("frequency_penalty")
                payload.pop("presence_penalty")
                resp = await _http().post("/chat/completions", json=payload)
            if resp.status_code != 200:
                log.warning("ИИ ответил %s: %s", resp.status_code, resp.text[:300])
                _net_fail()
                return None
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("ИИ недоступен: %s", exc)
            _net_fail()
            return None
    NET_FAILS.clear()
    usage = data.get("usage") or {}
    tok_in = int(usage.get("prompt_tokens", 0))
    tok_out = int(usage.get("completion_tokens", 0))
    usd = cost(tok_in, tok_out, cached_tokens(usage))
    await db.add_spend(usd, tok_in, tok_out)
    await db.add_ai_log(row["chat_id"] if row is not None else 0, kind, usd)
    if row is not None and on_spend is not None:
        await on_spend(row, usd)
    try:
        return data["choices"][0]["message"]["content"] or None
    except (KeyError, IndexError, TypeError):
        log.warning("Странный ответ ИИ: %s", str(data)[:300])
        return None


def parse_json(text: str | None) -> dict | None:
    """JSON из ответа модели. Модель иногда оборачивает его в ```json ... ```, это тоже понимаем."""
    if not text:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except ValueError:
            return None
    return data if isinstance(data, dict) else None


async def chat_json(messages: list[dict], max_tokens: int = 600, temperature: float = 0.9,
                    kind: str = "reply") -> dict | None:
    return parse_json(await chat(messages, max_tokens=max_tokens, temperature=temperature, json_mode=True, kind=kind))
