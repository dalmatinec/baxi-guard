"""Монеты за игры: участие от 3 игроков, победа, топ раз на игру, очередь, когда Бакси молчит."""

import asyncio
from types import SimpleNamespace

from guard import db
from guard.modules import baxi, rewards


def run(tmp_path, fn):
    async def go():
        await db.connect(tmp_path / "t.db")
        await rewards.init()
        try:
            return await fn()
        finally:
            await db.close()
    return asyncio.run(go())


def test_rewards(tmp_path, monkeypatch):
    sent, down = [], {"v": False}

    async def fake_award(user_id, amount, ref, reason, name=""):
        if down["v"]:
            return None
        sent.append((user_id, amount, ref))
        return {"ok": True, "given": amount}
    monkeypatch.setattr(baxi, "configured", lambda: True)
    monkeypatch.setattr(baxi, "award", fake_award)

    async def go():
        e = lambda uid: SimpleNamespace(user_id=uid, name=f"u{uid}")  # noqa: E731
        assert await rewards.game_finished({"id": 1}, [e(1), e(2)]) == 0          # двое: не считается
        assert await rewards.game_finished({"id": 2}, [e(1), e(2), e(3)]) == 3
        assert {s[1] for s in sent} == {rewards.PLAY}
        assert await rewards.winner(2, 1, "u1") == rewards.WIN
        assert await rewards.top(-100, 2, 1, "u1") == rewards.TOP
        assert sent[-1][2] == "top:-100:2:1"                                      # раз на игру
        down["v"] = True
        assert await rewards.winner(3, 5, "u5") == 0                              # Бакси молчит: в очередь
        down["v"] = False
        await rewards.flush()
        assert sent[-1] == (5, rewards.WIN, "win:3:5")
        assert await db._all("SELECT * FROM award_queue") == []
    run(tmp_path, go)
