"""Гороскоп Бакси: «гороскоп» или /horo в чате. Только по команде, сам не шлёт.

Знак берём из дня рождения (тот же, что «мой др 12.05»): из этого чата, иначе из любого, где человек его писал.
Нет даты: бот просит написать 12.05 или 12.05.1998 и 5 минут ждёт ответ этого человека, потом сразу гороскоп.
Один гороскоп в сутки на человека во всех чатах (таблица horoscopes): повторно в тот же день бот только
напоминает, что новый будет завтра, ИИ не тратится.

Откуда текст: раз в день бот берёт настоящий гороскоп на сегодня (по очереди: ignio.com XML со всеми знаками,
horo.mail.ru, mirkosmosa.ru; что ответило первым), хранит в kv «horo_src_<дата>», и нейросеть пересказывает его
своими словами, в характере и под тему чата, 3-5 предложений, до 550 символов, ничего сверх смысла не выдумывая.
Все источники молчат: нейросеть пишет сама. Нейросеть недоступна: заготовка, и в лимит дня она не идёт."""

import html as _html
import json
import logging
import random
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime

import httpx

from bot import ai, config, db, prompts

log = logging.getLogger(__name__)

ASK_TTL = 5 * 60
_asked: dict[tuple[int, int], float] = {}   # (чат, человек) → когда попросили дату

# (до какого дня включительно 'MM-DD', знак, эмодзи); Козерог в начале и в конце года
SIGNS = [("01-19", "Козерог", "♑"), ("02-18", "Водолей", "♒"), ("03-20", "Рыбы", "♓"), ("04-19", "Овен", "♈"),
         ("05-20", "Телец", "♉"), ("06-20", "Близнецы", "♊"), ("07-22", "Рак", "♋"), ("08-22", "Лев", "♌"),
         ("09-22", "Дева", "♍"), ("10-22", "Весы", "♎"), ("11-21", "Скорпион", "♏"), ("12-21", "Стрелец", "♐"),
         ("12-31", "Козерог", "♑")]
SLUG = {"Овен": "aries", "Телец": "taurus", "Близнецы": "gemini", "Рак": "cancer", "Лев": "leo", "Дева": "virgo",
        "Весы": "libra", "Скорпион": "scorpio", "Стрелец": "sagittarius", "Козерог": "capricorn",
        "Водолей": "aquarius", "Рыбы": "pisces"}
IGNIO = "https://ignio.com/r/export/utf/xml/daily/com.xml"
PAGES = ["https://horo.mail.ru/prediction/{slug}/today/", "https://mirkosmosa.ru/horoscope/{slug}/today"]
_client: httpx.AsyncClient | None = None
FALLBACK = ["Сегодня звёзды за тебя, но не перегибай: удача любит тех, кто не выпендривается.",
            "День для тихих побед. Меньше споров в чате, больше дела, и вечер порадует.",
            "Кто-то сегодня проверит тебя на прочность. Не ведись, ответь спокойно и выиграешь.",
            "Деньги любят счёт: не трать на ерунду, к вечеру может прилететь приятный бонус.",
            "Хороший день написать тому, кому давно собирался. Звёзды говорят, ответят тепло."]
_DATE = re.compile(r"^\s*(\d{1,2})[./\-\s](\d{1,2})(?:[./\-\s](\d{2}|\d{4}))?\s*$")
# слова, которые могут стоять рядом с «гороскоп»: «бакси, дай мой гороскоп на сегодня плиз»
FILLER = {"бакси", "baksi", "бот", "дай", "давай", "скинь", "кинь", "покажи", "напиши", "сделай", "расскажи", "мой",
          "мне", "на", "сегодня", "сегодняшний", "пожалуйста", "пж", "плиз", "плз", "please", "а", "ну", "ка", "-ка",
          "какой", "что", "там", "по", "for", "today", "my"}


def _like_horo(word: str) -> bool:
    """«гороскоп» с опечатками: гороцкоп, гараскоп, гороском, horoscope, гороскопчик."""
    from difflib import SequenceMatcher
    w = word.lower().replace("ё", "е")
    if w in ("/horo", "/horoscope", "horo", "horoscope", "гороскопчик"):
        return True
    return 4 <= len(w) <= 12 and SequenceMatcher(None, w, "гороскоп").ratio() >= 0.75


def is_command(text: str, bot_name: str = "") -> bool:
    """Просят гороскоп: одно слово, похожее на «гороскоп», плюс разве что обращение и слова вроде дай, мой, сегодня."""
    words = re.findall(r"[/\w-]+", re.sub(r"@\w+", " ", (text or "").lower()))
    if not words or len(words) > 7:
        return False
    name = (bot_name or "").lower()
    rest = [w for w in words if w not in FILLER and w != name]
    return len(rest) == 1 and _like_horo(rest[0])


def sign_of(mmdd: str) -> tuple[str, str]:
    for edge, name, icon in SIGNS:
        if mmdd <= edge:
            return name, icon
    return "Козерог", "♑"


def parse_date(text: str) -> str | None:
    """«12.05», «12.05.1998», «3/7/01» → 'MM-DD'. Год можно, но знаку он не нужен."""
    m = _DATE.match(text or "")
    if not m:
        return None
    day, month = int(m.group(1)), int(m.group(2))
    days_in = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    if not 1 <= month <= 12 or not 1 <= day <= days_in[month - 1]:
        return None
    if m.group(3) and len(m.group(3)) == 4 and not 1900 <= int(m.group(3)) <= datetime.now().year:
        return None
    return f"{month:02d}-{day:02d}"


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=10, follow_redirects=True,
                                    headers={"User-Agent": "Mozilla/5.0 (compatible; baxi-bot)"})
    return _client


def _clean(text: str) -> str:
    text = _html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return " ".join(text.split())


async def _from_ignio() -> dict[str, str]:
    """Все 12 знаков одним файлом: <taurus><today>текст</today></taurus>."""
    r = await _http().get(IGNIO)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    out = {}
    for slug in SLUG.values():
        node = root.find(f"{slug}/today")
        text = _clean(node.text if node is not None else "")
        if len(text) > 60:
            out[slug] = text
    return out


def _paragraphs(page: str) -> str:
    """Из страницы сайта: первые содержательные абзацы (сам прогноз), без меню и рекламы."""
    page = re.sub(r"(?is)<(script|style|nav|header|footer|aside)\b.*?</\1>", " ", page)
    parts = [_clean(p) for p in re.findall(r"(?is)<p\b[^>]*>(.*?)</p>", page)]
    good = [p for p in parts if len(p) >= 80 and not re.search(r"cookie|подпис|реклам|©|загрузить", p, re.I)]
    return " ".join(good[:3])[:1500]


async def _from_page(url: str) -> str:
    r = await _http().get(url)
    r.raise_for_status()
    return _paragraphs(r.text)


async def source(sign: str) -> str:
    """Настоящий гороскоп на сегодня для знака: из кэша дня или из источников по очереди. '' если никто."""
    key = f"horo_src_{today()}"
    try:
        cache = json.loads(await db.kv_get(key, "{}") or "{}")
    except ValueError:
        cache = {}
    slug = SLUG[sign]
    if cache.get(slug):
        return cache[slug]
    if not cache.get("_ignio_tried"):
        cache["_ignio_tried"] = 1
        try:
            cache.update(await _from_ignio())
        except Exception as exc:
            log.info("Гороскоп: ignio не ответил: %s", exc)
    if not cache.get(slug):
        for url in PAGES:
            try:
                text = await _from_page(url.format(slug=slug))
            except Exception as exc:
                log.info("Гороскоп: %s не ответил: %s", url, exc)
                continue
            if len(text) > 80:
                cache[slug] = text
                break
    await db.kv_set(key, json.dumps(cache, ensure_ascii=False))
    return cache.get(slug, "")


def today() -> str:
    return datetime.now(config.TZ).strftime("%Y-%m-%d")


def ask(chat_id: int, user_id: int) -> None:
    _asked[(chat_id, user_id)] = time.time()


def waiting(chat_id: int, user_id: int) -> bool:
    ts = _asked.get((chat_id, user_id))
    return bool(ts and time.time() - ts < ASK_TTL)


def done_asking(chat_id: int, user_id: int) -> None:
    _asked.pop((chat_id, user_id), None)


def task(name: str, sign: str, src: str, topic: str) -> str:
    about = (f"Тема чата: {topic}. Где к месту, свяжи прогноз с темой чата, но смысл не меняй. " if topic else "")
    if src:
        base = (f"Вот настоящий гороскоп на сегодня для знака {sign}:\n{src[:1500]}\n\n"
                f"Перескажи его для {name} своими словами и в своём характере, по-дружески, с лёгким подколом. "
                "Бери только то, что сказано в гороскопе, ничего от себя не предсказывай. ")
    else:
        base = (f"Составь гороскоп на сегодня для {name}, знак {sign}, своими словами и в своём характере, "
                "по-дружески и с лёгким подколом: что ждёт сегодня, чего избегать, один совет. ")
    return (base + about + "3-5 предложений, всего до 550 символов, без эмодзи и списков, не пиши название знака "
            "и дату, не говори, что пересказываешь, и не называй источник.")


async def make(chat, user_id: int, name: str, mention_html: str, mmdd: str) -> str:
    """Карточка гороскопа (HTML). Сохраняется на сегодня, повторно не генерируется."""
    from bot.services import talk
    from bot.textutil import esc
    sign, icon = sign_of(mmdd)
    line = ""
    src = ""
    try:
        src = await source(sign)
    except Exception:
        log.exception("Гороскоп: источник")
    try:
        system, _ = await talk.context(chat)
        topic = chat["topic"] if "topic" in chat.keys() else ""
        answer = await ai.chat([{"role": "system", "content": system},
                                {"role": "user", "content": task(name, sign, src, topic)}],
                               max_tokens=400, kind="horo")
        line = prompts.clean_reply(answer or "", chat["bot_name"], limit=650)
    except Exception:
        line = ""
    ok = bool(line)
    line = line or random.choice(FALLBACK)   # чужой текст как есть не публикуем, только пересказ
    lucky = random.Random(f"{user_id}{today()}").randint(1, 99)
    html = (f"🔮 <b>Гороскоп на сегодня</b> · {mention_html}\n{icon} {sign}\n\n{esc(line)}\n\n"
            f"🍀 Счастливое число: <b>{lucky}</b>")
    if ok:   # нейросеть не ответила: заготовку в лимит дня не записываем, можно спросить позже
        await db.horoscope_put(user_id, today(), html)
    return html
