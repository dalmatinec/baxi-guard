"""Проверка поиска Яндекса с сервера: какие адреса отвечают. Ключи не печатает.
Запуск: cd /opt/baxi-guard && .venv/bin/python deploy/search-check.py"""

import asyncio
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


async def main() -> None:
    import logging
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    import httpx

    from bot import config
    from bot.services import websearch as ws
    folder = config.YANDEX_FOLDER_ID
    if not folder:
        row = sqlite3.connect(config.DB_PATH).execute("SELECT value FROM kv WHERE key = 'search_folder'").fetchone()
        folder = row[0] if row else ""
    key = ws.load_key()
    print("Ключ:", f"есть, сервисный аккаунт {key['service_account_id'][:6]}..." if key else "нет")
    print("Каталог:", folder or "нет", f"({len(folder)} символов)")
    token = await ws._iam_token()
    print("IAM-токен:", "получен" if token else "НЕ получен")
    if not token:
        return
    try:
        from yandex.cloud.searchapi.v2 import search_service_pb2  # noqa: F401
        print("Библиотека yandexcloud: есть")
        body0 = {"query": {"searchType": "SEARCH_TYPE_RU", "queryText": "лига чемпионов"},
                 "groupSpec": {"groupsOnPage": "3"}, "folderId": folder, "responseFormat": "FORMAT_XML"}
        raw = await ws._grpc_search(body0, f"Bearer {token}")
        found = ws.parse_xml(raw) if raw else None
        print("KZ gRPC:", f"OK, найдено {len(found)}: " + "; ".join(r["title"][:50] for r in found) if found
              else "не ответил, причина выше в логе" if raw is None else "ответил, но пусто")
        import grpc
        from google.protobuf import json_format
        from yandex.cloud.searchapi.v2 import search_service_pb2 as svc
        from yandex.cloud.searchapi.v2 import search_service_pb2_grpc as svc_grpc
        ch = grpc.aio.secure_channel(config.YANDEX_SEARCH_GRPC, grpc.ssl_channel_credentials())
        md = (("authorization", f"Bearer {token}"),)
        try:
            op = await svc_grpc.WebSearchAsyncServiceStub(ch).Search(
                json_format.ParseDict(body0, svc.WebSearchRequest()), metadata=md, timeout=20)
            print("KZ gRPC отложенный: OK, операция", op.id)
        except grpc.aio.AioRpcError as exc:
            print("KZ gRPC отложенный:", exc.code().name, (exc.details() or "")[:150])
        try:
            from yandex.cloud.searchapi.v2 import gen_search_service_pb2 as gen
            from yandex.cloud.searchapi.v2 import gen_search_service_pb2_grpc as gen_grpc
            await gen_grpc.GenSearchServiceStub(ch).Search(gen.GenSearchRequest(folder_id=folder), metadata=md,
                                                            timeout=20).read()
            print("KZ gRPC генеративный: адрес есть")
        except grpc.aio.AioRpcError as exc:
            print("KZ gRPC генеративный:", exc.code().name, (exc.details() or "")[:150])
        except Exception as exc:
            print("KZ gRPC генеративный: не проверить:", type(exc).__name__, str(exc)[:100])
    except ImportError as exc:
        print("Библиотека yandexcloud: НЕТ, запусти bash deploy/update.sh:", exc)
    auth = {"Authorization": f"Bearer {token}"}
    body = {"query": {"searchType": "SEARCH_TYPE_RU", "queryText": "лига чемпионов"},
            "folderId": folder, "responseFormat": "FORMAT_XML"}
    tries = [
        ("KZ обычный", "https://searchapi.api.yandexcloud.kz/v2/web/search"),
        ("KZ отложенный", "https://searchapi.api.yandexcloud.kz/v2/web/searchAsync"),
        ("KZ несуществующий адрес", "https://searchapi.api.yandexcloud.kz/v2/web/nothing"),
        ("KZ генеративный", "https://searchapi.api.yandexcloud.kz/v2/gen/search"),
        ("RU обычный", "https://searchapi.api.cloud.yandex.net/v2/web/search"),
    ]
    async with httpx.AsyncClient(timeout=20) as client:
        for name, url in tries:
            data = body
            if "/gen/" in url:   # генеративный: только проверить, что адрес есть, без самого поиска
                data = {"folderId": folder, "messages": []}
            try:
                r = await client.post(url, json=data, headers=auth)
                text = r.text[:160].replace("\n", " ")
                if r.status_code == 200 and "rawData" in r.text:
                    text = "OK, результаты пришли"
                elif r.status_code == 200:
                    text = json.dumps({k: r.json().get(k) for k in ("id", "done")})
                print(f"{name}: {r.status_code} {text}")
            except Exception as exc:
                print(f"{name}: ошибка {type(exc).__name__}: {str(exc)[:120]}")


asyncio.run(main())
