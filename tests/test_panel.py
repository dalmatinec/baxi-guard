"""Веб-панель: вход (initData, одноразовая ссылка -> сессия), права, настройки, тексты, фильтры, триггеры, долги."""

import asyncio
import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from urllib.parse import urlencode

from aiohttp.test_utils import TestClient, TestServer

from guard import api, config, db, panel, perms, texts
from guard.games import debts
from guard.modules import triggers

TOKEN = "123:ABC"


def init_data(user_id: int, token: str = TOKEN, age: int = 0) -> str:
    pairs = {"auth_date": str(int(time.time()) - age), "user": json.dumps({"id": user_id, "first_name": "A"})}
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    pairs["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(pairs)


def test_init_data():
    assert panel.check_init_data(init_data(5), TOKEN)["id"] == 5
    assert panel.check_init_data(init_data(5, "999:X"), TOKEN) is None          # чужой токен
    assert panel.check_init_data(init_data(5, age=2 * 86400), TOKEN) is None    # старый
    assert panel.check_init_data(init_data(5).replace("A", "B"), TOKEN) is None  # подделали имя
    assert panel.check_init_data("", TOKEN) is None


class FakeBot:
    id = 42

    async def me(self):
        return SimpleNamespace(username="guard_bot")

    async def get_chat_member(self, chat_id, user_id):
        raise RuntimeError("нет в тесте")


def test_panel_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OWNER_IDS", {1})
    monkeypatch.setattr(config, "BOT_TOKEN", TOKEN)
    panel.BOT = FakeBot()

    async def go():
        await db.connect(tmp_path / "t.db")
        await texts.init()
        await triggers.init()
        await debts.init()
        await panel.init()
        await db.ensure_chat(-100, "Чат", "")
        client = TestClient(TestServer(api.make_app()))
        await client.start_server()
        try:
            r = await client.get("/v1/panel/me")
            assert r.status == 401
            r = await client.get("/v1/ping")                       # API Бакси без ключа закрыт
            assert r.status == 401
            link = await panel.login_link(1, "Owner") if config.SITE_URL else None
            tok = await panel.new_token(1, "login", "Owner")
            r = await client.post("/v1/panel/login", json={"token": tok})
            session = (await r.json())["session"]
            r = await client.post("/v1/panel/login", json={"token": tok})
            assert r.status == 401                                  # ссылка одноразовая
            H = {"Authorization": f"Bearer {session}"}
            me = await (await client.get("/v1/panel/me", headers=H)).json()
            assert me["owner"] and me["chats"][0]["id"] == -100
            meta = await (await client.get("/v1/panel/meta", headers=H)).json()
            assert meta["settings"] and meta["design"]
            r = await client.put("/v1/panel/chat/-100", headers=H, json={"spam_on": True, "warn_limit": 5})
            assert (await r.json())["values"]["warn_limit"] == 5
            r = await client.put("/v1/panel/chat/-100", headers=H, json={"warn_limit": 99})
            assert r.status == 400
            r = await client.put("/v1/panel/chat/-100", headers=H, json={"owner_override": 5})
            assert r.status == 400                                  # служебные поля не трогаются
            r = await client.put("/v1/panel/texts/debt?chat=-100", headers=H,
                                 json={"text": "{emoji:5368324170671202286:🔥} <b>Долг</b> {user}",
                                       "buttons": "Сайт - https://example.com #зелёная"})
            item = (await r.json())["item"]
            assert "tg-emoji" in item["own"]["html"] and "#зелёная" in item["own"]["buttons"]
            r = await client.put("/v1/panel/texts/debt?chat=-100", headers=H, json={"text": "<b>не закрыт"})
            assert r.status == 400
            r = await client.post("/v1/panel/chat/-100/words", headers=H, json={"items": "плохо, ужас"})
            assert sorted((await r.json())["items"]) == ["плохо", "ужас"]
            r = await client.delete("/v1/panel/chat/-100/words/ужас", headers=H)
            assert (await r.json())["items"] == ["плохо"]
            r = await client.post("/v1/panel/chat/-100/triggers", headers=H, json={"word": "правила, rules",
                                                                                  "text": "Не спамить"})
            assert {t["word"] for t in (await r.json())["items"]} == {"правила", "rules"}
            await debts.add(-100, 7, "Вася", "приз", 1)
            d = await (await client.get("/v1/panel/chat/-100/debts", headers=H)).json()
            r = await client.delete(f"/v1/panel/chat/-100/debts/{d['items'][0]['id']}", headers=H)
            assert (await r.json())["items"] == []
            # не владелец без прав: чатов нет, чужой чат закрыт
            H2 = {"X-Init-Data": init_data(9)}
            me2 = await (await client.get("/v1/panel/me", headers=H2)).json()
            assert me2["chats"] == [] and not me2["owner"]
            assert (await client.get("/v1/panel/chat/-100", headers=H2)).status == 403
            assert (await client.get("/v1/panel/texts?chat=0", headers=H2)).status == 403
            # с ролью «настройки» видит чат, но не триггеры
            await db._exec("INSERT INTO rights (chat_id, user_id, flags, ts) VALUES (-100, 9, ?, 0)",
                           (perms.R_SETTINGS,))
            me2 = await (await client.get("/v1/panel/me", headers=H2)).json()
            assert me2["chats"][0]["settings"] and not me2["chats"][0]["triggers"]
            assert (await client.get("/v1/panel/chat/-100", headers=H2)).status == 200
            assert (await client.get("/v1/panel/chat/-100/triggers", headers=H2)).status == 403
            r = await client.put("/v1/panel/texts/debt?chat=-100", headers=H2,
                                 json={"buttons": "Сайт - https://example.com #зелёная"})
            assert "#" not in (await r.json())["item"]["own"]["buttons"]     # цвет только владельцу бота
            del link
        finally:
            await client.close()
            await db.close()
    asyncio.run(go())
