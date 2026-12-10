"""Чистая логика модерации: какие слова и команды что значат, разбор срока и причины, оформление времени.
Без Telegram и базы, всё проверяется тестами в tests/test_moderation.py."""

import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

# слово по-русски → действие. Двухсловные проверяются первыми
WORDS: dict[str, str] = {
    "снять пред": "unwarn", "стоп запись": "close", "стоп игра": "endgame", "открыть запись": "reopen",
    "мут": "mute", "размут": "unmute",
    "пред": "warn", "варн": "warn", "преды": "warns",
    "бан": "ban", "разбан": "unban",
    "кик": "kick", "дел": "del",
    "пин": "pin", "анпин": "unpin",
    "+тр": "tr", "-тр": "deltr", "тр": "trs", "триггеры": "trs",
    "+пересылка": "fwd", "-пересылка": "unfwd", "пересылки": "fwds",
    "+долг": "dolg", "-долг": "deldolg", "долги": "dolgs",
    "+топ": "addtop", "-топ": "deltop", "топы": "tops",
    "рулетка": "roul", "перестрелка": "shoot", "рандом": "rand", "+втоп": "vtop",
}
# короткая английская команда через слэш → действие
SLASH: dict[str, str] = {
    "mute": "mute", "unmute": "unmute",
    "warn": "warn", "unwarn": "unwarn", "warns": "warns",
    "ban": "ban", "unban": "unban", "kick": "kick", "del": "del",
    "pin": "pin", "unpin": "unpin",
    "id": "id", "chat": "chat", "ping": "ping",
    "wl": "wl", "unwl": "unwl", "wls": "wls", "attack": "attack",
    "fwd": "fwd", "unfwd": "unfwd", "fwds": "fwds",
    "tr": "tr", "deltr": "deltr", "trs": "trs",
    "dolg": "dolg", "deldolg": "deldolg", "dolgs": "dolgs",
    "addtop": "addtop", "deltop": "deltop", "tops": "tops",
    "roul": "roul", "shoot": "shoot", "close": "close", "rand": "rand", "fc": "fc",
    "games": "games", "stopgame": "endgame", "vtop": "vtop", "open": "reopen",
}
# где после команды пишется свой текст: причина, слово триггера, что за долг, число рандома, «тихо», «off».
# У остальных лишний текст после слова значит обычную болтовню: «дел по горло» ничего не удаляет
FREE_TEXT = {"mute", "warn", "ban", "dolg"}
TAKES_TEXT = FREE_TEXT | {"tr", "deltr", "rand", "attack", "pin"}
# какие действия принимают цель (ответ, @username или ID)
NEEDS_TARGET = {"mute", "unmute", "warn", "unwarn", "warns", "ban", "unban", "kick", "fwd", "unfwd", "wl", "unwl",
                "dolg", "deldolg", "addtop", "deltop", "vtop"}

_SLASH_RE = re.compile(r"^/([a-z]+)(?:@\w+)?(?:\s+(.*))?$", re.I | re.S)
_DUR_RE = re.compile(r"^(\d{1,4})(m|min|м|мин|h|ч|час|d|д|дн|w|н|нед)$", re.I)
_UNITS = {"m": 60, "min": 60, "м": 60, "мин": 60,
          "h": 3600, "ч": 3600, "час": 3600,
          "d": 86400, "д": 86400, "дн": 86400,
          "w": 604800, "н": 604800, "нед": 604800}
FOREVER_AFTER = 366 * 86400   # Telegram: срок больше года или меньше 30 сек считается навсегда
DEFAULT_MUTE = 3600


@dataclass
class Parsed:
    action: str
    rest: str
    slash: bool


def parse_command(text: str) -> Parsed | None:
    """«мут 2ч флуд» → mute, «2ч флуд». «/ban@baksi_robot 7d» → ban, «7d». Иначе None."""
    text = (text or "").strip()
    if not text:
        return None
    m = _SLASH_RE.match(text)
    if m:
        action = SLASH.get(m.group(1).lower())
        return Parsed(action, (m.group(2) or "").strip(), True) if action else None
    low = text.lower()
    for word in sorted(WORDS, key=len, reverse=True):
        if low == word or low.startswith(word + " ") or low.startswith(word + "\n"):
            action = WORDS[word]
            rest = text[len(word):].strip()
            return Parsed(action, rest, False)
    return None


def parse_duration(token: str) -> int | None:
    """«30m», «2ч», «3д», «1w» → секунды. Без единицы не считаем сроком: голое число это ID."""
    m = _DUR_RE.match((token or "").strip().lower())
    if not m:
        return None
    return int(m.group(1)) * _UNITS[m.group(2)]


def is_target_token(token: str) -> bool:
    """@username или числовой ID (от 5 цифр, чтобы «пред 100 раз» не стал ID)."""
    token = token or ""
    return (token.startswith("@") and len(token) > 1) or (token.isdigit() and len(token) >= 5)


@dataclass
class Args:
    target: str = ""     # «@vasya» или «123456789», пусто если цель ответом
    seconds: int | None = None
    reason: str = ""
    extra: str = ""      # всё остальное, если причина не положена (для «пин тихо»)


def split_args(rest: str, action: str) -> Args:
    """Цель, срок и причина в любом порядке первых двух слов: «@vasya 2ч флуд», «2ч @vasya флуд»."""
    words = (rest or "").split()
    out = Args()
    i = 0
    while i < len(words) and i < 2:
        w = words[i]
        if not out.target and action in NEEDS_TARGET and is_target_token(w):
            out.target = w
        elif out.seconds is None and action in ("mute", "ban") and parse_duration(w) is not None:
            out.seconds = parse_duration(w)
        else:
            break
        i += 1
    tail = " ".join(words[i:]).strip()
    if action in FREE_TEXT:
        out.reason = tail[:300]
    else:
        out.extra = tail
    return out


def is_forever(seconds: int | None) -> bool:
    return not seconds or seconds > FOREVER_AFTER


def span(seconds: int) -> str:
    """3600 → «1 ч», 5400 → «1 ч 30 мин», 172800 → «2 дн»."""
    if seconds < 3600:
        return f"{max(1, seconds // 60)} мин"
    if seconds < 86400:
        h, m = divmod(seconds // 60, 60)
        return f"{h} ч" + (f" {m} мин" if m else "")
    d, rest = divmod(seconds, 86400)
    h = rest // 3600
    return f"{d} дн" + (f" {h} ч" if h else "")


def until_text(until: datetime, now: datetime) -> str:
    """До конца в пределах суток: «до 14:30», дальше: «до 17.12»."""
    return f"до {until:%H:%M}" if until - now < timedelta(days=1) else f"до {until:%d.%m}"


def term(seconds: int | None, now: datetime) -> str:
    """Строка срока: «2 ч, до 14:30» или «навсегда»."""
    if is_forever(seconds):
        return "навсегда"
    return f"{span(seconds)}, {until_text(now + timedelta(seconds=seconds), now)}"


# что бывает на последнем предупреждении
WARN_ACTIONS = ["mute1h", "mute24h", "kick", "ban"]
WARN_ACTION_TEXT = {"mute1h": "мут на 1 ч", "mute24h": "мут на 24 ч", "kick": "исключение", "ban": "бан"}
WARN_ACTION_SECONDS = {"mute1h": 3600, "mute24h": 86400}


def fill_lines(template: str, values: dict[str, object]) -> str:
    """Подставляет значения. Строка, где хоть одна подстановка пустая, пропадает целиком:
    нет причины, нет строки «Причина:»."""
    out = []
    for line in template.split("\n"):
        keys = re.findall(r"\{([^{}]+)\}", line)
        if any(k in values and str(values[k]).strip() == "" for k in keys):
            continue
        for k in keys:
            if k in values:
                line = line.replace("{" + k + "}", str(values[k]))
        out.append(line)
    return "\n".join(out).strip("\n")   # пробелы в начале строки оставляем: отступы в карточках


def plural(n: int, forms: tuple[str, str, str]) -> str:
    """1 человек, 2 человека, 5 человек."""
    n10, n100 = n % 10, n % 100
    if n10 == 1 and n100 != 11:
        return forms[0]
    if 2 <= n10 <= 4 and not 12 <= n100 <= 14:
        return forms[1]
    return forms[2]


def days_ago(ts: float, now: float, today: str = "сегодня") -> str:
    """Сколько висит: «сегодня», «1 дн», «12 дн». today: что писать, если меньше суток."""
    days = int((now - ts) // 86400)
    return today if days <= 0 else f"{days} дн"


class Cooldown:
    """Не чаще раза в gap секунд на ключ. Ключи старше часа сами забываются."""

    def __init__(self, gap: float):
        self.gap = gap
        self._last: dict = {}

    def allow(self, key, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if now - self._last.get(key, -1e9) < self.gap:
            return False
        self._last[key] = now
        if len(self._last) > 5000:
            self._last = {k: v for k, v in self._last.items() if now - v < 3600}
        return True
