"""Русские слова вместо латинских команд и несколько команд в одном сообщении.

1. Русское слово в начале сообщения превращается в латинскую команду до всех обработчиков:
   «удалить» = /del, «закреп» = /pin, «+доверие» = /allow, «отмена» = /cancel и так далее (таблица RU).
   Слова, у которых свой обработчик (мут, бан, профиль, игра, триггеры...), здесь не нужны.
2. Несколько команд по одной в строке (например, сохранены в «Избранном» и пересланы в чат):
   каждая строка выполняется как отдельная команда. Только если каждая строка похожа на команду,
   не больше MAX_LINES строк. Права проверяет каждая команда сама, как обычно.
Пересланные команды работают так же, как написанные: выполняет тот, кто переслал."""

import re

from aiogram import BaseMiddleware
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.types import Message

from guard import parse

# русское слово -> латинская команда (без «/»)
RU_GROUP = {"удалить": "del", "удали": "del", "закрепить": "pin", "закреп": "pin", "открепить": "unpin",
            "откреп": "unpin", "ссылка": "link", "атака": "attack", "+доверие": "allow", "-доверие": "unallow",
            "отмена": "cancel", "долг": "dolg", "+долг": "dolg", "-долг": "undolg", "долги": "dolgi",
            "должники": "dolgi"}
RU_PRIVATE = {"меню": "start", "старт": "start", "настройки": "settings", "мои чаты": "settings",
              "отмена": "cancel", "админка": "admin"}
# латинские синонимы: старые команды, которые слились с другими
LATIN = {"chat": "info"}

MAX_LINES = 20


def _rx(words) -> re.Pattern:
    alts = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    return re.compile(r"^\s*(" + alts + r")(?=\s|$)", re.I)


_RU_GROUP = _rx(RU_GROUP)
_RU_PRIVATE = _rx(RU_PRIVATE)
_LATIN = re.compile(r"^\s*/(" + "|".join(LATIN) + r")(@\w+)?(?=\s|$)", re.I)
# строка-команда для разбора по строкам: /что-то, русские команды модерации, триггеры, игры, роли...
_LINE = re.compile(r"^\s*(?:/[A-Za-z]|[+-]\s*(?:тр|trigger|топ|top|доверие|приветствие|в список|долг)\b|"
                   r"(?:тр|триггеры|роль|инфо|профиль|стата|игра|список|закрыть|открыть|фк|рандом|убрать|"
                   r"конец игры|капча|приветствие|долг|долги)\b)", re.I)
_NO_SPLIT = re.compile(r"^\s*(?:/setwelcome|\+приветствие)", re.I)   # многострочный текст приветствия


def u16(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def rewrite(text: str, private: bool) -> tuple[str, int, int] | None:
    """(новый текст, где кончалось слово, на сколько сдвинулся текст в UTF-16) или None."""
    m = (_RU_PRIVATE if private else _RU_GROUP).match(text)
    if m:
        cmd = (RU_PRIVATE if private else RU_GROUP)[m.group(1).lower()]
    else:
        m = _LATIN.match(text)
        if not m:
            return None
        cmd = LATIN[m.group(1).lower()]
    new = "/" + cmd
    return new + text[m.end():], m.end(), u16(new) - u16(text[:m.end()])


def _with_text(message: Message, text: str, start16: int = 0, end16: int | None = None,
               cut16: int = 0, delta: int = 0) -> Message:
    """Копия сообщения с другим текстом. Оформление (премиум-эмодзи, упоминания) сдвигается следом:
    берём сущности из [start16, end16), выкидываем попавшие в заменённое слово (до cut16), сдвигаем на delta."""
    ents = []
    for e in message.entities or []:
        if e.offset < start16 or (end16 is not None and e.offset + e.length > end16):
            continue
        off = e.offset - start16
        if off < cut16:
            continue
        ents.append(e.model_copy(update={"offset": off + delta}))
    return message.model_copy(update={"text": text, "entities": ents or None})


def normalized(message: Message, line: str | None = None, start16: int = 0) -> Message:
    text = message.text if line is None else line
    end16 = None if line is None else start16 + u16(line)
    r = rewrite(text, message.chat.type == "private")
    if r is None:
        return message if line is None else _with_text(message, text, start16, end16)
    new, end, delta = r
    return _with_text(message, new, start16, end16, cut16=u16(text[:end]), delta=delta)


def lines_of(text: str) -> list[tuple[str, int]] | None:
    """Строки-команды с их началом в UTF-16, если сообщение из нескольких команд; иначе None."""
    if "\n" not in text or _NO_SPLIT.match(text):
        return None
    result, pos = [], 0
    for raw in text.split("\n"):
        line = raw.strip()
        if line:
            if not (_LINE.match(line) or parse.RU_COMMAND_RE.match(line) or _RU_GROUP.match(line)):
                return None
            lead = len(raw) - len(raw.lstrip())
            result.append((line, u16(text[:pos + lead])))
        pos += len(raw) + 1
    return result if 2 <= len(result) <= MAX_LINES else None


class Commands(BaseMiddleware):
    """Вешается на message после учёта сообщений и антифлуда: одно сообщение считается один раз."""

    async def __call__(self, handler, event: Message, data: dict):
        text = event.text
        if not text or event.chat.type not in ("private", "group", "supergroup"):
            return await handler(event, data)
        parts = lines_of(text) if event.chat.type != "private" else None
        if not parts:
            return await handler(normalized(event), data)
        result = UNHANDLED
        for line, start16 in parts:
            r = await handler(normalized(event, line, start16), dict(data))
            if r is not UNHANDLED:
                result = r
        return result
