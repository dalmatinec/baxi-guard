"""Голос Бакси через Yandex SpeechKit (регион Казахстан, API v3).

  слышит: голосовое человека → текст (асинхронное распознавание), дальше как обычное сообщение: память,
          характер, обращение по имени («бакси, ...» голосом тоже работает)
  говорит: готовый текст ответа нейросети → голосовое OGG Opus голосом config.VOICE_NAME (Захар)

Работает только в чатах, где владелец включил 🎙 Голос (карточка чата), и если в .env есть YANDEX_API_KEY.
Когда отвечать голосом: всегда, если человек сам прислал голосовое, и сам раз в N ответов (N выбирает админ
чата: 10, 15, 20, 30, своё число или выкл; по умолчанию 10).
Длинные ответы (больше 250 символов, то есть дороже одной единицы) и любые сбои: обычным текстом.
Расход в тенге пишется в voice_log и виден в админке: Расход → 🎙 Голос."""

import asyncio
import base64
import json
import logging
import math
import random
import re
import time

import httpx

from bot import config, db

log = logging.getLogger(__name__)

TTS_URL = "https://tts.api.ml.yandexcloud.kz/tts/v3/utteranceSynthesis"
STT_URL = "https://stt.api.ml.yandexcloud.kz/stt/v3/recognizeFileAsync"
STT_RESULT_URL = "https://stt.api.ml.yandexcloud.kz/stt/v3/getRecognition"
TTS_UNIT_CHARS, TTS_UNIT_KZT = 250, 1.0771      # синтез: за каждые 250 символов
STT_SEC_KZT, STT_MIN_SEC = 0.0673, 15           # распознавание файла: за секунду, минимум 15 секунд

HEARD: dict[tuple[int, int], str] = {}          # (чат, сообщение) → что сказали в голосовом
_client: httpx.AsyncClient | None = None
_ready = False


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))
    return _client


def _headers() -> dict:
    return {"Authorization": f"Api-Key {config.YANDEX_API_KEY}"}


def available() -> bool:
    """Есть чем говорить: ElevenLabs или Яндекс."""
    return bool(config.ELEVENLABS_API_KEY or config.YANDEX_API_KEY)


def can_hear() -> bool:
    """Распознавание голосовых только через Яндекс."""
    return bool(config.YANDEX_API_KEY)


def enabled(chat) -> bool:
    return available() and bool(chat and chat["voice"])


# ---------- учёт расхода ----------

async def _init() -> None:
    global _ready
    if _ready:
        return
    await db.conn().execute("CREATE TABLE IF NOT EXISTS voice_log (ts REAL NOT NULL, day TEXT NOT NULL, "
                            "chat_id INTEGER NOT NULL DEFAULT 0, kind TEXT NOT NULL, units REAL NOT NULL DEFAULT 0, "
                            "kzt REAL NOT NULL DEFAULT 0)")
    await db.conn().execute("CREATE INDEX IF NOT EXISTS voice_log_day ON voice_log (day)")
    await db.conn().commit()
    _ready = True


async def _log(chat_id: int, kind: str, units: float, kzt: float) -> None:
    await _init()
    await db.conn().execute("INSERT INTO voice_log (ts, day, chat_id, kind, units, kzt) VALUES (?, ?, ?, ?, ?, ?)",
                            (time.time(), db.today(), chat_id, kind, units, kzt))
    await db.conn().commit()


async def count_today(chat_id: int, kind: str) -> int:
    await _init()
    async with db.conn().execute("SELECT COUNT(*) FROM voice_log WHERE day = ? AND chat_id = ? AND kind = ?",
                                 (db.today(), chat_id, kind)) as cur:
        return (await cur.fetchone())[0]


async def spend(days: int = 1) -> dict:
    """Для админки: {'tts': (запросов, тенге), 'stt': (...), 'chats': [(chat_id, тенге, запросов)]}."""
    await _init()
    since = time.time() - days * 86400 if days > 1 else 0
    where, args = ("ts >= ?", (since,)) if days > 1 else ("day = ?", (db.today(),))
    out = {"tts": (0, 0.0), "stt": (0, 0.0), "chats": []}
    async with db.conn().execute(f"SELECT kind, COUNT(*), COALESCE(SUM(kzt), 0) FROM voice_log WHERE {where} "
                                 "GROUP BY kind", args) as cur:
        for kind, n, kzt in await cur.fetchall():
            out[kind] = (n, kzt)
    async with db.conn().execute(f"SELECT chat_id, COALESCE(SUM(kzt), 0) AS k, COUNT(*) FROM voice_log WHERE {where} "
                                 "GROUP BY chat_id ORDER BY k DESC LIMIT 10", args) as cur:
        out["chats"] = list(await cur.fetchall())
    return out


# ---------- говорит ----------

_EMOJI = re.compile(r"[^\w\s.,!?…:;()«»\"'%+-]", re.UNICODE)


def speakable(text: str) -> str:
    """Текст для озвучки: без эмодзи и разметки, ссылки не читаем."""
    text = re.sub(r"https?://\S+", "", text or "")
    text = re.sub(r"<[^>]+>", "", text)
    return " ".join(_EMOJI.sub(" ", text).split())


def smooth(text: str) -> str:
    """Чтобы звучало живо, а не по-роботски: Яндекс делает длинные паузы на многоточиях, двоеточиях,
    тире и точках с запятой. Меняем их на запятые, кавычки и скобки выкидываем, повторы знаков сжимаем."""
    text = re.sub(r"\){2,}|\({2,}", " ", text or "")
    text = speakable(text)
    # «ахаха», «хех», «лол» синтез читает по буквам и звучит как робот: в голосе их не произносим
    text = re.sub(r"(?i)\b(а?х[ах]{2,}|хе[хе]+|хи[хи]+|ха+|лол|кек|ржу)\b[,!.]?", " ", text)
    text = re.sub(r"\.{2,}|…", ",", text)
    text = re.sub(r"\s[-–—]\s|[:;]", ", ", text)
    text = re.sub(r"[\"'«»()]", "", text)
    text = re.sub(r"([!?])[!?.]+", r"\1", text)
    text = re.sub(r"\s*,\s*(,\s*)+", ", ", text)
    text = re.sub(r"\s+([,.!?])", r"\1", text)
    return " ".join(text.split()).strip(" ,")


# ---------- произношение: ударения и замены (Яндекс понимает «+» перед ударной гласной) ----------
# Словарь меняется в админке: 🧠 ИИ и голос → 🗣 Произношение. Пример: «бакси = б+акси», «тг = телеграм».
# Пауза: sil<[300]> (миллисекунды) можно вписать прямо в замену.

DEFAULT_SAY = {"бакси": "б+акси", "baksi": "б+акси", "нелли": "н+элли", "нэлли": "н+элли", "неля": "н+еля", "тг": "телеграм", "кз": "казахстан", "ок": "окей",
               "имхо": "по-моему", "спс": "спасибо", "пж": "пожалуйста", "норм": "нормально"}
_say: dict | None = None


async def say_dict() -> dict:
    global _say
    if _say is None:
        raw = await db.kv_get("voice_dict")
        try:
            _say = json.loads(raw) if raw else dict(DEFAULT_SAY)
        except ValueError:
            _say = dict(DEFAULT_SAY)
    return _say


async def save_say(d: dict) -> None:
    global _say
    await db.kv_set("voice_dict", json.dumps(d, ensure_ascii=False))
    _say = None


async def pronounce(text: str) -> str:
    """Слова из словаря меняем на то, как их надо произнести (целые слова, без учёта регистра)."""
    for word, spoken in sorted((await say_dict()).items(), key=lambda kv: -len(kv[0])):
        text = re.sub(rf"(?<![\w+]){re.escape(word)}(?!\w)", spoken, text, flags=re.I)
    return " ".join(text.split())


# голоса, которые можно выбрать в админке (русские мужские, API v3 Казахстан): голос → амплуа
VOICES = {"anton": ["neutral", "good"], "kirill": ["neutral", "good", "strict"], "alexander": ["neutral", "good"],
          "zahar": ["neutral", "good"], "ermil": ["neutral", "good"], "filipp": [], "madi_ru": []}
if config.FEMALE:   # женская версия бота: женские голоса Яндекса, проверены на казахстанском API (alena там нет)
    VOICES = {"dasha": ["neutral", "good", "friendly"], "jane": ["neutral", "good", "evil"],
              "masha": ["good", "strict", "friendly"], "lera": ["neutral", "friendly"],
              "marina": ["neutral", "whisper", "friendly"], "julia": ["neutral", "strict"], "omazh": ["neutral", "evil"],
              "saule_ru": ["neutral", "strict", "whisper"], "zhanar_ru": ["neutral", "friendly"], "zamira_ru": [],
              "yulduz_ru": []}
SPEEDS = ["1.0", "1.1", "1.2", "1.3"]
_settings: dict | None = None


async def settings() -> dict:
    """Голос Бакси: выбранный в админке (kv), иначе из .env."""
    global _settings
    if _settings is None:
        _settings = {"voice": await db.kv_get("voice_name") or config.VOICE_NAME,
                     "role": await db.kv_get("voice_role", config.VOICE_ROLE),
                     "speed": await db.kv_get("voice_speed") or config.VOICE_SPEED}
    return _settings


async def save_settings(voice: str, role: str, speed: str) -> None:
    global _settings
    await db.kv_set("voice_name", voice)
    await db.kv_set("voice_role", role)
    await db.kv_set("voice_speed", speed)
    _settings = None


_counter: dict[int, int] = {}    # чат → сколько ответов текстом с последнего голосового
_next: dict[int, int] = {}       # чат → на каком ответе по счёту следующий голос (случайно из диапазона)


ASK_VOICE = re.compile(r"(голосов(ое|ым|уху|ушку)|голосом|\bгс\b|\bгсом\b|\bвойс|\bвойсом|скажи вслух|"
                       r"запиши (мне |нам )?(гс|голос)|своим голосом|озвучь)", re.I)


def asks_voice(text: str) -> bool:
    """Человек просит ответить голосом: тогда отвечаем голосовым (если в чате включён голос)."""
    return bool(ASK_VOICE.search(text or ""))


def every_range(chat) -> tuple[int, int]:
    """Как часто сам отвечает голосом: (от, до) ответов, (0, 0): выключено. Одно число: ровно каждый N-й."""
    keys = chat.keys() if chat else ()
    lo = chat["voice_every"] if "voice_every" in keys else 10
    hi = chat["voice_every_max"] if "voice_every_max" in keys else 20
    if not lo:
        return 0, 0
    return lo, max(lo, hi or lo)


def _due(chat) -> bool:
    """Ещё один ответ в чате: пора ли голосом. Порог случайный между «от» и «до», после голоса новый."""
    lo, hi = every_range(chat)
    cid = chat["chat_id"]
    if cid not in _next or not lo <= _next[cid] <= hi:
        _next[cid] = random.randint(lo, hi)
    _counter[cid] = _counter.get(cid, 0) + 1
    return _counter[cid] >= _next[cid]


def _spoke(cid: int) -> None:
    _counter[cid] = 0
    _next.pop(cid, None)


def plan_voice(chat, incoming_voice: bool) -> bool:
    """Решаем ДО запроса к нейросети, будет ли ответ голосом: тогда нейросеть сразу пишет текст для речи
    (ударения, без сокращений и эмодзи). Включено владельцем, админ чата не выключил; на голосовое человека
    и когда просят, всегда голосом, сам в случайный момент между N-м и M-м ответом."""
    if not enabled(chat) or not every_range(chat)[0]:
        return False
    if _due(chat) or incoming_voice:
        _spoke(chat["chat_id"])
        return True
    return False


def fits(text: str) -> bool:
    """Ответ не длиннее одной единицы озвучки (иначе текстом)."""
    clean = speakable(strip_tags(text))
    return bool(clean) and len(clean) <= config.VOICE_MAX_CHARS


def unmark(text: str) -> str:
    """Текст без ударений «+» и тегов эмоций [laughs]: для чата и памяти бота."""
    text = re.sub(r"\+(?=[аеёиоуыэюяАЕЁИОУЫЭЮЯ])", "", text or "")
    return " ".join(re.sub(r"\[[a-zA-Z][a-zA-Z ]{1,24}\]", " ", text).split()) if "[" in text else text


def want_voice(chat, incoming_voice: bool, text: str) -> bool:
    """Совместимость: решение после ответа (в случайный момент из диапазона, ответ короткий)."""
    if not enabled(chat) or not every_range(chat)[0] or not fits(text):
        return False
    if _due(chat) or incoming_voice:
        _spoke(chat["chat_id"])
        return True
    return False


# ---------- ElevenLabs: основной голос (живой, с эмоциями через теги [laughs] и т.п.) ----------

ELEVEN_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=opus_48000_64"
TAG = re.compile(r"\[[a-zA-Z][a-zA-Z ]{1,24}\]")
ELEVEN_TAGS = "[sighs], [whispers], [excited], [curious], [sarcastic], [laughs]"
LAUGH = re.compile(r"\[(laughs?|laughing|chuckles?|giggles?|snickers?|smirks?|grins?)[a-z ]*\]", re.I)
# Голос спокойнее: стабильный режим, без самодеятельных смешков (для v3/v4 допустимы 0.0, 0.5 и 1.0)
ELEVEN_SETTINGS = {"stability": 0.5, "similarity_boost": 0.75}
_laughed: dict[int, bool] = {}   # чат → в прошлом голосовом уже был смех (два подряд вырезаем)


def strip_tags(text: str) -> str:
    return " ".join(TAG.sub(" ", text or "").split())


async def engine() -> str:
    """Чем говорит Бакси: eleven (если есть ключ и не выбран Яндекс) или yandex."""
    chosen = await db.kv_get("voice_engine")
    if chosen == "yandex" or not config.ELEVENLABS_API_KEY:
        return "yandex" if config.YANDEX_API_KEY else ("eleven" if config.ELEVENLABS_API_KEY else "")
    return "eleven"


async def eleven_voices() -> list[dict]:
    raw = await db.kv_get("eleven_voices")
    try:
        return json.loads(raw) if raw else []
    except ValueError:
        return []


async def eleven_current() -> tuple[str, str]:
    """(voice_id, модель) голоса ElevenLabs, выбранного в админке."""
    voices = await eleven_voices()
    vid = await db.kv_get("eleven_voice") or (voices[0]["id"] if voices else "")
    return vid, await db.kv_get("eleven_model") or "eleven_v4"


async def eleven_credits() -> dict | None:
    """Остаток кредитов ElevenLabs прямо из аккаунта: {'used', 'limit', 'reset', 'tier'} или None
    (нет ключа, у ключа нет права читать аккаунт, сеть). У ключа должно быть право User: read."""
    if not config.ELEVENLABS_API_KEY:
        return None
    try:
        resp = await _http().get("https://api.elevenlabs.io/v1/user/subscription",
                                 headers={"xi-api-key": config.ELEVENLABS_API_KEY})
        if resp.status_code != 200:
            log.info("ElevenLabs: остаток не отдал: %s %s", resp.status_code, resp.text[:200])
            return None
        d = resp.json()
        return {"used": int(d.get("character_count") or 0), "limit": int(d.get("character_limit") or 0),
                "reset": int(d.get("next_character_count_reset_unix") or 0), "tier": d.get("tier") or ""}
    except Exception as exc:
        log.info("ElevenLabs: остаток не получил: %s", exc)
        return None


def calm_tags(text: str, chat_id: int = 0) -> str:
    """Страховка к подсказке: не больше одного тега эмоции на ответ, смех не два голосовых подряд в чате,
    ухмылки вроде [chuckles] вырезаем, смех только настоящий [laughs]."""
    seen = 0
    laughed_before = _laughed.get(chat_id, False)
    laughed_now = False

    def keep(m: re.Match) -> str:
        nonlocal seen, laughed_now
        if seen:
            return " "
        if LAUGH.fullmatch(m.group(0)):
            if laughed_before or not m.group(0).lower().startswith("[laugh"):
                return " "
            laughed_now = True
        seen += 1
        return m.group(0)

    out = TAG.sub(keep, text or "")
    if chat_id:
        _laughed[chat_id] = laughed_now
    return " ".join(out.split())


# ---------- 🎭 подачи: как Бакси говорит (поверх характера чата). Хранятся в kv «manners» ----------
# {id: {"name", "text"}}; «ozv» (Озвучка) встроенная: текст можно менять и вернуть как было, удалить нельзя.

def default_ozv() -> dict:
    """Встроенная подача: у Бакси угарная озвучка пранков, у женской версии игривая и без грубости."""
    from bot import prompts
    if config.FEMALE:
        return {"name": "Озорница", "text": prompts.MANNER_OZV_F}
    return {"name": "Озвучка", "text": prompts.MANNER_OZV}


async def manners() -> dict[str, dict]:
    try:
        saved = json.loads(await db.kv_get("manners", "{}") or "{}")
    except ValueError:
        saved = {}
    out = {"ozv": default_ozv()}
    for mid, m in saved.items():
        if isinstance(m, dict) and m.get("text"):
            out[mid] = {"name": (m.get("name") or out.get(mid, {}).get("name") or "Подача")[:30], "text": m["text"]}
    return out


async def save_manner(mid: str, name: str | None = None, text: str | None = None) -> None:
    """Создать или поменять подачу. text='' у встроенной Озвучки: вернуть стандартный текст."""
    try:
        saved = json.loads(await db.kv_get("manners", "{}") or "{}")
    except ValueError:
        saved = {}
    cur = (await manners()).get(mid, {"name": "Подача", "text": ""})
    item = {"name": name if name is not None else cur["name"], "text": text if text is not None else cur["text"]}
    if mid == "ozv" and text == "":
        saved.pop("ozv", None)
        if name is not None:
            saved["ozv"] = {"name": name, "text": default_ozv()["text"]}
    else:
        saved[mid] = item
    await db.kv_set("manners", json.dumps(saved, ensure_ascii=False))


async def delete_manner(mid: str) -> None:
    """Удалить свою подачу (Озвучку нельзя). У голосов с этой подачей станет Обычная."""
    if mid == "ozv":
        return
    try:
        saved = json.loads(await db.kv_get("manners", "{}") or "{}")
    except ValueError:
        saved = {}
    saved.pop(mid, None)
    await db.kv_set("manners", json.dumps(saved, ensure_ascii=False))
    voices = await eleven_voices()
    for v in voices:
        if v.get("manner") == mid:
            v["manner"] = ""
    await db.kv_set("eleven_voices", json.dumps(voices, ensure_ascii=False))


async def manner_name(mid: str) -> str:
    return (await manners()).get(mid, {}).get("name", "Обычная") if mid else "Обычная"


async def manner_text(mid: str) -> str:
    return (await manners()).get(mid, {}).get("text", "")


async def manner() -> tuple[str, bool]:
    """Подача основного голоса ElevenLabs: (id подачи, и в тексте ли) или ('', False). Задаётся в карточке голоса.
    Действует только в чатах, где админ включил 🎭 Подача (по умолчанию выключено)."""
    if await engine() != "eleven":
        return "", False
    vid, _ = await eleven_current()
    v = next((x for x in await eleven_voices() if x["id"] == vid), None)
    if not v or not v.get("manner") or v["manner"] not in await manners():
        return "", False
    return v["manner"], bool(v.get("text"))


def eleven_text(text: str) -> str:
    """Для ElevenLabs: теги эмоций оставляем, остальное как для обычной озвучки, без значков ударения."""
    parts = re.split(f"({TAG.pattern})", text or "")
    out = [p if TAG.fullmatch(p) else smooth(unmark(p)) for p in parts]
    return " ".join(" ".join(out).split())


async def _eleven(text: str, chat_id: int, voice_id: str = "", model: str = "") -> bytes | None:
    vid, cur_model = await eleven_current()
    vid, model = voice_id or vid, model or cur_model
    text = eleven_text(calm_tags(text, chat_id))
    if not config.ELEVENLABS_API_KEY or not vid or not strip_tags(text):
        return None
    try:
        headers = {"xi-api-key": config.ELEVENLABS_API_KEY, "accept": "audio/ogg"}
        body = {"text": text, "model_id": model, "voice_settings": ELEVEN_SETTINGS}
        resp = await _http().post(ELEVEN_URL.format(voice=vid), json=body, headers=headers)
        if resp.status_code in (400, 422):   # модель не приняла настройки голоса: как раньше, без них
            log.info("ElevenLabs не принял настройки голоса: %s", resp.text[:200])
            body.pop("voice_settings")
            resp = await _http().post(ELEVEN_URL.format(voice=vid), json=body, headers=headers)
        if resp.status_code != 200:
            log.warning("ElevenLabs: %s %s", resp.status_code, resp.text[:300])
            return None
        audio = resp.content
    except Exception as exc:
        log.warning("ElevenLabs не ответил: %s", exc)
        return None
    if not audio.startswith(b"OggS"):   # Telegram нужен OGG Opus; если пришло другое, пробуем перегнать ffmpeg
        audio = await _to_ogg(audio)
        if not audio:
            return None
    usd = len(strip_tags(text)) / 1000 * config.ELEVEN_USD_PER_1K.get(model, 0.08)
    await _log(chat_id, "tts_el", len(text), usd * config.KZT_PER_USD)
    return audio


async def _to_ogg(audio: bytes) -> bytes | None:
    import shutil
    if not shutil.which("ffmpeg"):
        log.warning("ElevenLabs прислал не OGG, а ffmpeg на сервере нет: озвучу Яндексом")
        return None
    proc = await asyncio.create_subprocess_exec("ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-c:a", "libopus",
                                                "-b:a", "64k", "-f", "ogg", "pipe:1", stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE)
    out, _ = await proc.communicate(audio)
    return out if out.startswith(b"OggS") else None


async def synth(text: str, chat_id: int = 0, voice: str = "", role: str | None = None,
                speed: str = "", use: str = "") -> bytes | None:
    """Голосовое OGG Opus или None (ключа нет, лимит, сбой: тогда бот пишет текстом).
    Сначала ElevenLabs (если выбран), не вышло: Яндекс. use='yandex'/'eleven' и voice: проба голоса в админке."""
    if not available() or not text:
        return None
    if chat_id and await count_today(chat_id, "tts") + await count_today(chat_id, "tts_el") >= config.VOICE_DAY_REPLIES:
        return None
    eng = use or await engine()
    if eng == "eleven":
        audio = await _eleven(text, chat_id, voice_id=voice if use == "eleven" else "")
        if audio or use == "eleven":
            return audio
    return await _yandex(strip_tags(text), chat_id, voice if use == "yandex" else "", role, speed)


async def _yandex(text: str, chat_id: int = 0, voice: str = "", role: str | None = None,
                  speed: str = "") -> bytes | None:
    text = await pronounce(smooth(text))
    if not config.YANDEX_API_KEY or not text:
        return None
    cur = await settings()
    voice, speed = voice or cur["voice"], speed or cur["speed"]
    role = cur["role"] if role is None else role
    hints = [{"voice": voice}]
    if role and role in VOICES.get(voice, [role]):
        hints.append({"role": role})
    if speed and speed != "1.0":
        hints.append({"speed": speed})
    body = {"text": text, "hints": hints, "outputAudioSpec": {"containerAudio": {"containerAudioType": "OGG_OPUS"}},
            "loudnessNormalizationType": "LUFS"}
    try:
        resp = await _http().post(TTS_URL, headers=_headers(), json=body)
        if resp.status_code != 200:
            log.warning("Озвучка: %s %s", resp.status_code, resp.text[:300])
            return None
        audio = b"".join(base64.b64decode(chunk) for chunk in _audio_chunks(resp.text))
    except Exception as exc:
        log.warning("Озвучка не получилась: %s", exc)
        return None
    if not audio:
        return None
    units = math.ceil(len(text) / TTS_UNIT_CHARS)
    await _log(chat_id, "tts", units, units * TTS_UNIT_KZT)
    return audio


def _objects(raw: str) -> list[dict]:
    """Потоковый ответ: JSON-объекты подряд (по строке, слитно или массивом). Разбираем любой вариант."""
    dec, pos, out = json.JSONDecoder(), 0, []
    raw = raw.strip()
    while pos < len(raw):
        while pos < len(raw) and raw[pos] in " \r\n\t,[]":
            pos += 1
        if pos >= len(raw):
            break
        try:
            obj, pos = dec.raw_decode(raw, pos)
        except ValueError:
            break
        if isinstance(obj, dict):
            out.append(obj.get("result", obj))
    return out


def _audio_chunks(raw: str) -> list[str]:
    """Из каждого куска ответа достаём audioChunk.data (base64)."""
    out = []
    for obj in _objects(raw):
        data = (obj.get("audioChunk") or {}).get("data")
        if data:
            out.append(data)
    return out


# ---------- слышит ----------

async def recognize(audio: bytes, seconds: int, chat_id: int = 0, max_seconds: int = 0) -> str:
    """Текст голосового или '' (не вышло, слишком длинное, лимит на сегодня)."""
    if not can_hear() or not audio or seconds > (max_seconds or config.VOICE_MAX_SECONDS):
        return ""
    if chat_id and await count_today(chat_id, "stt") >= config.VOICE_DAY_HEARD:
        return ""
    body = {"content": base64.b64encode(audio).decode(),
            "recognitionModel": {"model": "general",
                                 "audioFormat": {"containerAudio": {"containerAudioType": "OGG_OPUS"}},
                                 "textNormalization": {"textNormalization": "TEXT_NORMALIZATION_ENABLED",
                                                       "literatureText": True},
                                 "languageRestriction": {"restrictionType": "WHITELIST",
                                                         "languageCode": ["ru-RU", "kk-KZ"]}}}
    try:
        resp = await _http().post(STT_URL, headers=_headers(), json=body)
        if resp.status_code != 200:
            log.warning("Распознавание: %s %s", resp.status_code, resp.text[:300])
            return ""
        op = resp.json().get("id")
        text = await _wait_result(op, timeout=max(25, seconds * 0.6)) if op else ""
    except Exception as exc:
        log.warning("Распознавание не получилось: %s", exc)
        return ""
    await _log(chat_id, "stt", seconds, max(STT_MIN_SEC, seconds) * STT_SEC_KZT)
    return text


async def _wait_result(op: str, timeout: float = 25) -> str:
    """Ждём результат: короткое голосовое обычно готово за 2-5 секунд."""
    start = time.time()
    await asyncio.sleep(1.5)
    while time.time() - start < timeout:
        resp = await _http().get(STT_RESULT_URL, headers=_headers(), params={"operationId": op})
        if resp.status_code == 200 and resp.text.strip():
            text = _final_text(resp.text)
            if text:
                return text
        await asyncio.sleep(1.5)
    return ""


def _final_text(raw: str) -> str:
    """Склеиваем финальные куски: берём нормализованный текст, если есть, иначе обычный."""
    final, norm = [], []
    for obj in _objects(raw):
        if obj.get("channelTag") not in (None, "0", 0):
            continue
        for key, bucket in (("final", final), ("finalRefinement", norm)):
            part = obj.get(key) or {}
            if key == "finalRefinement":
                part = part.get("normalizedText") or {}
            alts = part.get("alternatives") or []
            if alts and alts[0].get("text"):
                bucket.append(alts[0]["text"])
    return " ".join(norm or final).strip()


async def hear(bot, message) -> str:
    """Голосовое из чата → текст (запоминаем, чтобы обработчик чата взял его как обычный текст)."""
    v = message.voice
    if not v or v.duration > config.VOICE_MAX_SECONDS:
        return ""
    try:
        file = await bot.get_file(v.file_id)
        data = await bot.download_file(file.file_path)
        audio = data.read() if hasattr(data, "read") else bytes(data)
    except Exception as exc:
        log.warning("Голосовое не скачалось: %s", exc)
        return ""
    text = await recognize(audio, v.duration, message.chat.id)
    if text:
        if len(HEARD) > 500:
            HEARD.clear()
        HEARD[(message.chat.id, message.message_id)] = text
    return text


OWNER_MAX_SECONDS = 15 * 60   # владельцу в личке расшифровываем файлы до 15 минут


def media_of(message):
    """Что можно расшифровать в сообщении: (file_id, секунд или 0, это уже OGG Opus) или None.
    Голосовое, аудио (MP3 и т.п.), видео, кружок, файл со звуком или видео."""
    if not message:
        return None
    if message.voice:
        return message.voice.file_id, message.voice.duration, True
    for kind in ("audio", "video", "video_note"):
        obj = getattr(message, kind, None)
        if obj:
            return obj.file_id, getattr(obj, "duration", 0) or 0, False
    doc = message.document
    if doc and (doc.mime_type or "").split("/")[0] in ("audio", "video"):
        return doc.file_id, 0, False
    return None


async def to_opus(data: bytes) -> bytes | None:
    """Любой звук или видео → OGG Opus моно для распознавания (нужен ffmpeg на сервере)."""
    import shutil
    if not shutil.which("ffmpeg"):
        log.warning("Расшифровка файла: на сервере нет ffmpeg (apt install -y ffmpeg)")
        return None
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-vn", "-ac", "1", "-ar", "48000", "-c:a", "libopus",
        "-b:a", "32k", "-f", "ogg", "pipe:1", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    out, _ = await proc.communicate(data)
    return out if out.startswith(b"OggS") else None


async def hear_any(bot, message, max_seconds: int = 0) -> str:
    """Голосовое, MP3, видео или файл → текст. '' если нечего, не вышло или длиннее лимита."""
    found = media_of(message)
    if not found:
        return ""
    file_id, seconds, is_opus = found
    limit = max_seconds or config.VOICE_MAX_SECONDS
    if seconds and seconds > limit:
        return ""
    try:
        file = await bot.get_file(file_id)
        data = await bot.download_file(file.file_path)
        audio = data.read() if hasattr(data, "read") else bytes(data)
    except Exception as exc:
        log.warning("Файл для расшифровки не скачался: %s", exc)
        return ""
    if not is_opus:
        audio = await to_opus(audio)
        if not audio:
            return ""
        seconds = seconds or int(len(audio) * 8 / 32000) + 1   # 32 кбит/с: длительность по размеру
    text = await recognize(audio, seconds, message.chat.id, max_seconds=limit)
    if text:
        if len(HEARD) > 500:
            HEARD.clear()
        HEARD[(message.chat.id, message.message_id)] = text
    return text


def heard(chat_id: int, message_id: int) -> str:
    return HEARD.get((chat_id, message_id), "")
