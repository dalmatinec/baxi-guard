"""Игры со списком: общее ядро (список, ФК, топы) и сами игры, одна игра = одна папка.

  core.py      список игры: запись, выписка, закрыть и открыть, ФК, рендер живого сообщения, рандом
  tops.py      топ-участники: постоянные в чате и временные (на игру или на срок), у них по 2 записи
  roulette/    рулетка: по хэштегу или обычная (кнопка, @ или свой юзернейм)
  _template/   заготовка новой игры (папки с «_» в начале не подключаются)

Новая игра: скопировать _template в папку с именем игры и поправить GAME. Подключится сама."""

import importlib
import pkgutil
from dataclasses import dataclass


@dataclass(frozen=True)
class Game:
    kind: str          # ключ в базе
    title: str         # как называется в меню и в списке
    icon: str
    modes: tuple[tuple[str, str], ...]   # (код режима, название кнопки)


GAMES: dict[str, Game] = {}


def register(game: Game) -> Game:
    GAMES[game.kind] = game
    return game


def _load_games() -> None:
    """Каждая папка с __init__.py, кроме _template и подобных, это игра: импорт её регистрирует."""
    for info in pkgutil.iter_modules(__path__):
        if info.ispkg and not info.name.startswith("_"):
            importlib.import_module(f"{__name__}.{info.name}")


_load_games()
