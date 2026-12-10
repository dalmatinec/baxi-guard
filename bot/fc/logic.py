"""Что засчитывается в ФК."""

import re

_WORD = re.compile(r"[^\W\d_]{4,}", re.U)   # 4 буквы подряд и больше, цифры и знаки не в счёт

PERIODS = {"h": 3600, "d": 86400, "w": 7 * 86400, "a": 0}
PERIOD_TEXT = {"h": "за час", "d": "за день", "w": "за неделю", "a": "за всё время"}
PERIOD_BUTTON = {"h": "🕐 Час", "d": "📆 День", "w": "🗓 Неделя", "a": "♾ Всё время"}
MEDALS = ["🥇", "🥈", "🥉"]


def counts(text: str) -> bool:
    return bool(_WORD.search(text or ""))
