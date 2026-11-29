"""Долги: запись, номера, закрытие, поиск по тексту, перенос открытых."""

import asyncio

from guard import db
from guard.games import debts


def test_debts(tmp_path):
    async def go():
        await db.connect(tmp_path / "t.db")
        await debts.init()
        try:
            a = await debts.add(-1, 10, "Вася", "100 звёзд", 1)
            await debts.add(-1, 11, "Петя", "кружка", 1)
            await debts.add(-1, 10, "Вася", "футболка", 1)
            assert [d["text"] for d in await debts.open_of(-1)] == ["100 звёзд", "кружка", "футболка"]
            assert (await debts.by_number(-1, 2))["name"] == "Петя"
            assert [d["text"] for d in await debts.by_text(-1, "КРУЖ")] == ["кружка"]
            assert (await debts.summary(-1, 10)).startswith("2, последний")
            await debts.close(a["id"], 1, "выдал")
            assert len(await debts.open_of(-1, 10)) == 1
            assert await debts.move(-1, -2) == 2           # закрытый остаётся в старом чате
            assert await debts.open_of(-1) == [] and len(await debts.open_of(-2)) == 2
        finally:
            await db.close()
    asyncio.run(go())
