"""Тесты игр с записью: запись, топы 2 раза, рандом только живых, выстрелы, победитель."""

import random

from bot.lobby.logic import Game


def make(n: int = 4, kind: str = "shoot") -> Game:
    g = Game(kind)
    for uid in range(1, n + 1):
        g.join(uid, f"u{uid}", is_top=False)
    return g


def test_join_once_unless_top():
    g = Game("roul")
    assert g.join(1, "a", False) == ("ok", [1])
    assert g.join(1, "a", False)[0] == "top_only"
    assert g.join(2, "b", True) == ("ok", [2])
    assert g.join(2, "b", True) == ("ok", [2, 3])
    assert g.join(2, "b", True)[0] == "max"
    assert g.players() == 2 and len(g.entries) == 3


def test_leave_renumbers():
    g = make(3)
    assert g.leave(2)
    assert [(e.num, e.user_id) for e in g.entries] == [(1, 1), (2, 3)]


def test_draw_only_alive_in_range():
    g = make(5)
    g.kill(1)
    g.kill(2)
    rng = random.Random(1)
    for _ in range(50):
        e = g.draw(3, rng)
        assert e.num == 3
    assert g.draw(2, rng) is None
    assert g.draw(None, rng).num in (3, 4, 5)


def test_targets_and_winner():
    g = make(3)
    g.join(3, "u3", is_top=True)        # у третьего номера 3 и 4
    assert g.check_target(3, 4) == "own"
    assert g.check_target(1, 9) == "none"
    g.kill(2)
    assert g.check_target(1, 2) == "dead"
    assert g.check_target(1, 3) == "ok"
    for _ in range(20):
        assert g.random_target(1).user_id != 1
    g.kill(3)
    assert g.winner() is None            # у третьего осталась запись 4
    g.kill(4)
    assert g.winner() == 1


def test_roundtrip():
    g = make(2)
    g.turn = 2
    g2 = Game.from_dict(g.to_dict())
    assert g2.turn == 2 and g2.entries[1].name == "u2"


def test_vtops_live_in_game_only():
    g = Game("roul", vtops=[7])
    g2 = Game.from_dict(g.to_dict())
    assert g2.vtops == [7]
    assert Game("roul").vtops == []          # новая игра: V-топов нет
