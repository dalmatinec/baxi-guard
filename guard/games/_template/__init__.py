"""Заготовка новой игры. Скопируйте папку: cp -r guard/games/_template guard/games/quiz
и поправьте GAME ниже. Папка без «_» в начале подключится сама при запуске бота.

Что уже умеет любая игра (guard/games/core.py): список, запись по хэштегу или кнопке, закрыть и открыть,
ФК, рандом, топ, «победитель» и монеты Бакси за участие. Режимы (modes) показываются кнопками при «игра»."""

from guard.games import Game, register

GAME = register(Game(kind="template", title="Новая игра", icon="🎲",
                     modes=(("button", "🔘 Обычная"),)))
