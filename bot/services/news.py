"""📰 Новости: «Бакси новости» или /news. Пять рубрик: Казахстан, политика, мир, спорт и одна сменная
(крипта, наука, из жизни, культура, экономика, путешествия, интернет), каждый выпуск другая.

Откуда: новостные ленты (RSS) изданий, бесплатно. Казахстан: Курсив (запасной Tengrinews), политика: РБК,
мир и сменные рубрики: Лента.ру по рубрикам, крипта: ForkLog, спорт: Sports.ru.
Нейросеть выбирает из ленты по одной главной новости на рубрику и пересказывает в 1-2 предложениях.
Ссылка всегда из ленты, нейросеть её не пишет. Не ответила нейросеть: заголовок и начало текста из ленты.

Выпуск два раза в сутки, общий на все чаты: утренний собирается при первом запросе после 9:00 и живёт до 20:00,
вечерний после 20:00 и до 9:00. Остальные запросы берут готовый из памяти."""

import asyncio
import html as htmllib
import json
import logging
import re
import time
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree

import httpx

from bot import config, db

log = logging.getLogger(__name__)

RBC = "https://rssexport.rbc.ru/rbcnews/news/30/full.rss"
LENTA = "https://lenta.ru/rss/news"

# рубрика: (значок, название, [(издание, лента, нужные рубрики ленты или пусто)])
FIXED = [
    ("kz", "🇰🇿", "Казахстан", [("Курсив", "https://kz.kursiv.media/feed/", ()),
                                ("Tengrinews", "https://tengrinews.kz/news.rss", ())]),
    ("politics", "🏛", "Политика", [("РБК", RBC, ("Политика",)), ("Лента.ру", LENTA, ("Политика",))]),
    ("world", "🌍", "Мир", [("Лента.ру", LENTA, ("Мир",)), ("РБК", RBC, ("Общество",))]),
    ("sport", "⚽", "Спорт", [("Sports.ru", "https://www.sports.ru/rss/topnews.xml", ())]),
]
ROTATE = [
    ("crypto", "🪙", "Крипта", [("ForkLog", "https://forklog.com/feed", ())]),
    ("science", "🔬", "Наука и техника", [("Лента.ру", LENTA, ("Наука и техника",))]),
    ("life", "🌿", "Из жизни", [("Лента.ру", LENTA, ("Из жизни",))]),
    ("culture", "🎬", "Культура", [("Лента.ру", LENTA, ("Культура",))]),
    ("economy", "💼", "Экономика", [("РБК", RBC, ("Экономика", "Финансы")), ("Лента.ру", LENTA, ("Экономика",))]),
    ("travel", "✈️", "Путешествия", [("Лента.ру", LENTA, ("Путешествия",))]),
    ("internet", "📱", "Интернет", [("Лента.ру", LENTA, ("Интернет и СМИ",))]),
]
MORNING, EVENING = 9, 20
PER_CAT = 12          # сколько свежих новостей рубрики показываем нейросети на выбор
FRESH_H = 36          # новости старше не берём

_client: httpx.AsyncClient | None = None
_lock = asyncio.Lock()
LAST_FEEDS: dict[str, str] = {}   # лента → «ok 40» или ошибка: для проверки в админке


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=12, follow_redirects=True,
                                    headers={"User-Agent": "Mozilla/5.0 (compatible; baxi-bot/1.0)"})
    return _client


# ---------- выпуск: утро или вечер ----------

def slot(now: datetime | None = None) -> tuple[str, int, str, str]:
    """(ключ выпуска, номер для сменной рубрики, когда, следующий выпуск)."""
    now = now or datetime.now(config.TZ)
    if MORNING <= now.hour < EVENING:
        day, part, nxt = now.date(), 0, f"в {EVENING}:00"
    else:
        day = now.date() if now.hour >= EVENING else now.date() - timedelta(days=1)
        part, nxt = 1, f"в {MORNING}:00"
    from bot.textutil import human_date
    when = f"{human_date(day.strftime('%m-%d'))}, {'утро' if part == 0 else 'вечер'}"
    return f"{day.isoformat()}-{part}", day.toordinal() * 2 + part, when, nxt


def rotating(n: int):
    return ROTATE[n % len(ROTATE)]


# ---------- ленты ----------

_TAG = re.compile(r"<[^>]+>")


def clean(text: str) -> str:
    text = htmllib.unescape(_TAG.sub(" ", htmllib.unescape(text or "")))
    return " ".join(text.split())


def parse_feed(xml: str) -> list[dict]:
    """RSS 2.0 (и Atom на всякий случай): заголовок, ссылка, текст, рубрики, время."""
    root = ElementTree.fromstring(xml)
    items = []
    for it in root.iter():
        tag = it.tag.rsplit("}", 1)[-1]
        if tag not in ("item", "entry"):
            continue
        get = {}
        cats = []
        for ch in it:
            name = ch.tag.rsplit("}", 1)[-1]
            if name == "category":
                cats.append(clean(ch.text or ch.get("term") or ""))
            elif name == "link" and not (ch.text or "").strip() and ch.get("href"):
                get["link"] = ch.get("href")
            elif name not in get:
                get[name] = ch.text or ""
        title, link = clean(get.get("title", "")), (get.get("link") or "").strip()
        if not title or not link.startswith("http"):
            continue
        text = clean(get.get("description") or get.get("summary") or get.get("encoded") or "")
        ts = 0.0
        for key in ("pubDate", "published", "updated", "date"):
            if get.get(key):
                try:
                    raw = get[key].strip()
                    dt = (parsedate_to_datetime(raw) if not raw[:4].isdigit()
                          else datetime.fromisoformat(raw.replace("Z", "+00:00")))
                    ts = dt.timestamp()
                except (TypeError, ValueError, IndexError):
                    pass
                break
        items.append({"title": title, "link": link, "text": text[:500], "cats": cats, "ts": ts})
    return items


async def _fetch(url: str) -> list[dict]:
    try:
        resp = await _http().get(url)
        resp.raise_for_status()
        items = parse_feed(resp.text)
        LAST_FEEDS[url] = f"ok, {len(items)}"
        return items
    except (httpx.HTTPError, ElementTree.ParseError, ValueError) as exc:
        LAST_FEEDS[url] = f"ошибка: {str(exc)[:80] or type(exc).__name__}"
        log.warning("Новости: лента %s не загрузилась: %s", url, exc)
        return []


async def candidates(cats: list) -> dict[str, list[dict]]:
    """Свежие новости по рубрикам: {рубрика: [{title, link, text, source}]}."""
    urls = {url for _, _, _, feeds in cats for _, url, _ in feeds}
    got = dict(zip(urls, await asyncio.gather(*(_fetch(u) for u in urls)), strict=True))
    now, out, seen = time.time(), {}, set()   # одна статья не попадает в две рубрики
    for key, _, _, feeds in cats:
        picked = []
        for source, url, want in feeds:
            for it in got.get(url, []):
                if want and not any(c in want for c in it["cats"]):
                    continue
                if it["ts"] and now - it["ts"] > FRESH_H * 3600:
                    continue
                if it["link"] in seen:
                    continue
                seen.add(it["link"])
                picked.append({**it, "source": source})
            if len(picked) >= PER_CAT:
                break
        picked.sort(key=lambda x: x["ts"], reverse=True)
        out[key] = picked[:PER_CAT]
    return out


# ---------- пересказ ----------

def _no_marks(text: str) -> str:
    """Без ёлочек и длинных тире: правило бота."""
    return (text or "").replace("«", "").replace("»", "").replace("—", "-").replace("–", "-").strip()


def _short(text: str, limit: int = 200) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    dot = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:dot + 1] if dot > 60 else cut.rsplit(" ", 1)[0] + "..."


async def retell(cats: list, pool: dict[str, list[dict]]) -> list[dict]:
    """Нейросеть выбирает по новости на рубрику и пересказывает. Ссылка и издание берутся из ленты."""
    from bot import ai
    lines = []
    for key, _, name, _ in cats:
        if not pool.get(key):
            continue
        lines.append(f"\nРубрика {key} ({name}):")
        lines += [f"{i}. {it['title']}. {it['text'][:300]}" for i, it in enumerate(pool[key])]
    picks: dict[str, dict] = {}
    if lines:
        system = ("Ты редактор новостей для телеграм-чата. В каждой рубрике выбери одну самую важную и интересную "
                  "новость и перескажи её простым живым языком: заголовок до 8 слов и пересказ в 1-2 коротких "
                  "предложениях, всего до 200 символов. Только факты из текста новости, ничего не добавляй и не "
                  "оценивай. Без кавычек-ёлочек и длинных тире. Ответ строго JSON: "
                  '{"items": [{"cat": "kz", "i": 3, "title": "...", "text": "..."}]}')
        token = ai.CURRENT_CHAT.set(None)   # выпуск общий на все чаты: не от тарифа того, кто спросил первым
        try:
            data = await ai.chat_json_as("news", [{"role": "system", "content": system},
                                                  {"role": "user", "content": "\n".join(lines)}],
                                         max_tokens=900, temperature=0.4)
        finally:
            ai.CURRENT_CHAT.reset(token)
        for it in (data or {}).get("items") or []:
            if isinstance(it, dict) and it.get("cat") in pool and str(it.get("i", "")).isdigit():
                picks[it["cat"]] = it
    result = []
    for key, emoji_, name, _ in cats:
        items = pool.get(key) or []
        if not items:
            continue
        p = picks.get(key)
        i = int(p["i"]) if p else 0
        valid = bool(p) and 0 <= i < len(items)
        src = items[i] if valid else items[0]
        title = _no_marks(p.get("title") if valid and p.get("title") else src["title"])
        text = _no_marks(p.get("text") if valid and p.get("text") else _short(src["text"] or ""))
        result.append({"cat": key, "emoji": emoji_, "name": name, "title": title[:120], "text": _short(text, 260),
                       "link": src["link"], "source": src["source"]})
    return result


# ---------- выпуск ----------

async def issue(force: bool = False) -> dict:
    """Текущий выпуск: из памяти или собрать. {slot, when, next, items}."""
    key, n, when, nxt = slot()
    async with _lock:
        if not force:
            try:
                cached = json.loads(await db.kv_get("news_issue") or "{}")
            except ValueError:
                cached = {}
            if cached.get("slot") == key and cached.get("items"):
                return cached
        cats = FIXED + [rotating(n)]
        pool = await candidates(cats)
        items = await retell(cats, pool)
        data = {"slot": key, "when": when, "next": nxt, "items": items, "made": time.time()}
        if items:
            await db.kv_set("news_issue", json.dumps(data, ensure_ascii=False))
        return data


async def card(force: bool = False) -> str:
    from bot.services import texts
    from bot.textutil import esc
    data = await issue(force)
    if not data["items"]:
        return "📰 Новости сейчас не загрузились, попробуй чуть позже"
    parts = []
    for num, it in enumerate(data["items"], 1):
        link = f'<a href="{htmllib.escape(it["link"], quote=True)}">{esc(it["source"])}</a>'
        parts.append(await texts.render("news_item", номер=num, значок=it["emoji"], рубрика=esc(it["name"]),
                                        заголовок=esc(it["title"]), текст=esc(it["text"]), источник=link))
    return await texts.render("news_card", когда=data["when"], новости="\n\n".join(parts), следующие=data["next"])


def is_command(text: str, bot_name: str = "") -> bool:
    t = (text or "").strip()
    if not t or len(t) > 40:
        return False
    if re.match(r"^/news(?:@\w+)?$", t, re.I):
        return True
    m = re.match(r"^(?:(?P<name>[^\s,]+)[,\s]+)?(?:а\s+)?(?:какие\s+|покажи\s+|скажи\s+|что\s+по\s+|что\s+там\s+по\s+)?"
                 r"новост[иья](?:\s+(?:сегодня|дня|сейчас|мира|на\s+сегодня))?\s*[?!.]*$", t, re.I)
    if not m:
        return False
    name = (m.group("name") or "").lower()
    own = (bot_name or "").split()[0].lower() if bot_name else ""
    return not name or name in (own, "бакси", "бот", "какие", "покажи", "скажи", "а")
