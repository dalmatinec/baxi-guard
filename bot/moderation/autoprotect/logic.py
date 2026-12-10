"""Чистая логика автозащиты, без Telegram: ссылки, приглашения, скам, нормализация текста для стоп-слов."""

import re
import time
from collections import deque

# латинские двойники кириллицы и цифры-подмены: «xyй», «п0рно», «cyкa»
_LOOKALIKE = str.maketrans({"a": "а", "o": "о", "e": "е", "p": "р", "c": "с", "x": "х", "y": "у", "k": "к",
                            "m": "м", "t": "т", "h": "н", "b": "в", "ё": "е", "0": "о", "3": "з", "@": "а"})
_NOT_LETTER = re.compile(r"[^\w\s]|_", re.U)
_REPEAT = re.compile(r"(\w)\1+", re.U)

_URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|ru|kz|net|org|io|me|xyz|top|info|online"
                  r"|site|app|link|ly|gg|cc|co|biz|pro|club|shop|store|su|ua|by|uz|tk|ml|ga|cf|pw|vip|bet|win|"
                  r"live|tv|to|ws|fun|space|website|click)\b(?:/\S*)?", re.I)
_INVITE = re.compile(r"(?:t(?:elegram)?\.me|telegram\.dog)/(?:\+|joinchat/)\S+", re.I)
_TG_LINK = re.compile(r"(?:t(?:elegram)?\.me|telegram\.dog)/\S+", re.I)
_CARD = re.compile(r"\b(?:\d[ -]?){15,18}\d\b")
_WALLETS = re.compile(r"\bT[1-9A-HJ-NP-Za-km-z]{33}\b|\b0x[a-fA-F0-9]{40}\b|\b(?:bc1|[13])[a-zA-HJ-NP-Z0-9]{25,39}\b")

DEFAULT_SCAM = [
    "заработок в день", "заработок от", "доход от", "пассивный доход", "пиши в лс", "пишите в лс", "пишите в личку",
    "пиши в личку", "за подробностями в лс", "бесплатно раздаю", "раздаю бесплатно", "без вложений",
    "удалённая работа", "удаленная работа", "набираю людей", "нужны люди на", "инвестиции под",
]


def normalize(text: str) -> str:
    """Для стоп-слов: нижний регистр, ё → е, латиница-двойники → кириллица, без знаков между буквами,
    одинаковые буквы подряд схлопнуты. «П.л.О.х.Оооой» и «плохой» дают одно и то же."""
    t = (text or "").lower().translate(_LOOKALIKE)
    t = _NOT_LETTER.sub("", t)
    t = _REPEAT.sub(r"\1", t)
    return " ".join(t.split())


def has_stopword(text: str, words: list[str]) -> bool:
    """Ищет стоп-слово и как отдельное слово, и внутри склеенного текста («п л о х о» не ловим)."""
    norm = normalize(text)
    if not norm:
        return False
    glued = norm.replace(" ", "")
    for w in words:
        nw = normalize(w)
        if nw and (nw in norm or nw.replace(" ", "") in glued):
            return True
    return False


def find_links(text: str) -> list[str]:
    return _URL.findall(text or "")


def has_invite(text: str) -> bool:
    return bool(_INVITE.search(text or ""))


def domain_of(url: str) -> str:
    u = re.sub(r"^(?:https?://)?(?:www\.)?", "", url.lower())
    return u.split("/")[0].split("?")[0]


def bad_links(links: list[str], allowed: list[str]) -> list[str]:
    """Ссылки, кроме разрешённых доменов чата (и их поддоменов)."""
    allowed = [a.lower().lstrip(".") for a in allowed if a]
    out = []
    for link in links:
        d = domain_of(link)
        if not any(d == a or d.endswith("." + a) for a in allowed):
            out.append(link)
    return out


def scam_reason(text: str, phrases: list[str]) -> str:
    """Типовые скам-признаки. Пусто, если чисто."""
    t = (text or "").lower().replace("ё", "е")
    if _CARD.search(t):
        return "номер карты"
    if _WALLETS.search(text or ""):
        return "крипто-кошелёк"
    for p in phrases:
        if p and p.lower().replace("ё", "е") in t:
            return "похоже на скам"
    return ""


class Flood:
    """Антифлуд: больше limit сообщений за window сек или same одинаковых подряд."""

    def __init__(self, limit: int = 5, window: int = 10, same: int = 3):
        self.limit, self.window, self.same = limit, window, same
        self._times: dict[tuple[int, int], deque] = {}
        self._last: dict[tuple[int, int], tuple[str, int]] = {}

    def hit(self, chat_id: int, user_id: int, text: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        key = (chat_id, user_id)
        q = self._times.setdefault(key, deque())
        q.append(now)
        while q and now - q[0] > self.window:
            q.popleft()
        t = (text or "").strip().lower()
        prev, n = self._last.get(key, ("", 0))
        n = n + 1 if t and t == prev else 1
        self._last[key] = (t, n)
        if len(q) > self.limit or (t and n >= self.same):
            self.reset(chat_id, user_id)
            return True
        return False

    def reset(self, chat_id: int, user_id: int) -> None:
        self._times.pop((chat_id, user_id), None)
        self._last.pop((chat_id, user_id), None)


class Joins:
    """Сколько людей вошло в чат за последнюю минуту: для автовключения режима атаки."""

    def __init__(self, window: int = 60):
        self.window = window
        self._q: dict[int, deque] = {}

    def add(self, chat_id: int, n: int = 1, now: float | None = None) -> int:
        now = time.time() if now is None else now
        q = self._q.setdefault(chat_id, deque())
        for _ in range(n):
            q.append(now)
        while q and now - q[0] > self.window:
            q.popleft()
        return len(q)
