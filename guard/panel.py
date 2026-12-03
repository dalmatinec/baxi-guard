"""Веб-панель: мини-приложение в Telegram (кнопка «🌐 Веб-панель» в личке) и та же страница в браузере.

Страница: site/pages/panel/index.html, адрес {SITE_URL}/panel/. Её API: {SITE_URL}/panel/api/... Caddy
передаёт сюда как /v1/panel/... (deploy/site.sh), остальной внутренний API снаружи не виден.

Вход:
  • в Telegram: страница присылает initData, бот проверяет подпись своим токеном (кто открыл, подделать нельзя);
  • на компьютере: в личке кнопка «💻 Ссылка для компьютера» даёт ссылку на 15 минут, по ней панель получает
    ключ сессии на 30 дней (заголовок Authorization: Bearer ...).
Доступ как в боте: владелец бота видит всё и тексты для всех чатов, остальные только свои чаты и только то,
на что есть право (⚙️ настройки, 🧩 триггеры, 🎮 игры).

GET    me                                кто я, мои чаты и что в них можно
POST   login            {"token"}        ссылка с компьютера -> ключ сессии
GET    meta                              разделы текстов, цвета, формат кнопок и эмодзи, схема настроек
GET    emoji                             набор премиум-эмодзи (для вставки)
GET    chat/{id}                         настройки чата по схеме
PUT    chat/{id}        {"поле": знач}   поменять настройки
GET    texts?chat=ID                     тексты (chat=0: для всех чатов, только владелец бота)
PUT    texts/{key}?chat=ID               {"text", "buttons", "photo"}
DELETE texts/{key}?chat=ID               вернуть стандартный
POST   texts/{key}/test?chat=ID          прислать этот текст мне в личку, как его увидят в чате
GET    chat/{id}/words | domains          стоп-слова | разрешённые сайты
POST   chat/{id}/words | domains          {"items": ["..."]}
DELETE chat/{id}/words/{w} | domains/{d}
GET    chat/{id}/triggers                 триггеры
POST   chat/{id}/triggers {"word", "text"} новый текстовый триггер (фото и стикеры: в чате ответом «+тр»)
DELETE chat/{id}/triggers/{word}
GET    chat/{id}/debts                    открытые долги
DELETE chat/{id}/debts/{debt_id}          закрыть
GET    buttons, PUT buttons/{id}          цвета и значки кнопок бота (владелец бота)"""

import hashlib
import hmac
import json
import logging
import secrets
import time
from urllib.parse import parse_qsl

from aiohttp import web

from guard import config, db, out, perms, richtext, texts

log = logging.getLogger(__name__)
PREFIX = "/v1/panel/"
BOT = None              # aiogram Bot, ставит __main__
INIT_MAX_AGE = 86400    # initData старше суток не принимаем
LOGIN_TTL = 15 * 60
SESSION_TTL = 30 * 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS panel_tokens (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL,
    kind       TEXT    NOT NULL,    -- login (одноразовая ссылка) | session
    name       TEXT    NOT NULL DEFAULT '',
    exp        INTEGER NOT NULL
);
"""

# настройки чата в панели: (раздел, [(поле, название, тип, варианты или (мин, макс))])
_BOOL = "bool"
SETTINGS = [
    ("🛡 Антиспам", [
        ("spam_on", "Антиспам", _BOOL, None),
        ("spam_action", "Что делать со спамом", "choice",
         {"delete": "удалить", "delete_warn": "удалить и предупредить", "delete_mute": "удалить и мут на час",
          "ban": "удалить и бан"}),
        ("spam_links", "Ссылки от новичков", _BOOL, None), ("spam_forwards", "Пересылки из чужих чатов", _BOOL, None),
        ("spam_buttons", "Сообщения с кнопками", _BOOL, None), ("spam_scam", "Мошенничество", _BOOL, None),
        ("spam_newbie", "Строже к новичкам первые сутки", _BOOL, None),
        ("spam_ai", "Нейросеть для спорных случаев", _BOOL, None)]),
    ("🚫 Стоп-слова", [
        ("stop_on", "Стоп-слова", _BOOL, None),
        ("stop_action", "Что делать", "choice",
         {"delete": "удалить", "delete_warn": "удалить и предупредить", "delete_mute": "удалить и мут на час"})]),
    ("👋 Новички", [
        ("captcha", "Капча", "choice", {"": "выключена", "button": "кнопка «Я не бот»", "math": "пример",
                                        "emoji": "эмодзи"}),
        ("captcha_min", "Минут на капчу", "int", (1, 30)),
        ("captcha_fail", "Не прошёл капчу", "choice", {"kick": "удалить из чата", "mute": "запретить писать",
                                                        "ban": "заблокировать"}),
        ("welcome_on", "Приветствие", _BOOL, None),
        ("welcome_ttl", "Удалить приветствие через, минут (0 не удалять)", "int", (0, 1440)),
        ("welcome_clean", "Новое приветствие убирает прошлое", _BOOL, None),
        ("welcome_baxi", "После приветствия пара слов от Бакси", _BOOL, None)]),
    ("🧹 Чистота", [
        ("svc_join", "Удалять «вошёл в чат»", _BOOL, None), ("svc_leave", "Удалять «вышел из чата»", _BOOL, None),
        ("svc_pin", "Удалять «закрепил сообщение»", _BOOL, None), ("svc_photo", "Удалять смену фото", _BOOL, None),
        ("svc_title", "Удалять смену названия", _BOOL, None),
        ("cmd_delete", "Удалять команды админов через пару секунд", _BOOL, None),
        ("reply_ttl", "Ответы бота удалять через, секунд (0 не удалять)", "int", (0, 86400))]),
    ("⚖️ Наказания", [
        ("warn_limit", "Предупреждений до наказания", "int", (1, 20)),
        ("warn_action", "Наказание на лимите", "choice", {"mute": "мут", "ban": "бан"}),
        ("warn_mute_min", "Мут на лимите, минут", "int", (1, 525600)),
        ("warn_ttl_days", "Предупреждения сгорают через, дней (0 никогда)", "int", (0, 3650))]),
    ("🚨 Режим атаки", [
        ("attack_auto", "Включать сам при наплыве новичков", _BOOL, None),
        ("attack_minutes", "Сколько длится, минут", "int", (5, 1440))]),
]
FIELDS = {f[0]: f for _, items in SETTINGS for f in items}


# ---------- вход ----------

def check_init_data(init_data: str, token: str, now: float | None = None) -> dict | None:
    """Проверка подписи Telegram Mini App. Возвращает user (dict) или None."""
    try:
        pairs = dict(parse_qsl(init_data or "", keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    given = pairs.pop("hash", "")
    if not given or not token:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, given):
        return None
    if (now or time.time()) - int(pairs.get("auth_date", "0") or 0) > INIT_MAX_AGE:
        return None
    try:
        user = json.loads(pairs.get("user", "{}"))
    except ValueError:
        return None
    return user if isinstance(user, dict) and isinstance(user.get("id"), int) else None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def init() -> None:
    await db.conn().executescript(SCHEMA)
    await db.conn().commit()


async def new_token(user_id: int, kind: str, name: str = "") -> str:
    token = secrets.token_urlsafe(32)
    ttl = LOGIN_TTL if kind == "login" else SESSION_TTL
    await db._exec("DELETE FROM panel_tokens WHERE exp < ?", (db.now(),))
    await db._exec("INSERT INTO panel_tokens (token_hash, user_id, kind, name, exp) VALUES (?, ?, ?, ?, ?)",
                   (_hash(token), user_id, kind, name[:64], db.now() + ttl))
    return token


async def _token_user(token: str, kind: str) -> dict | None:
    row = await db._one("SELECT * FROM panel_tokens WHERE token_hash = ? AND kind = ? AND exp > ?",
                        (_hash(token), kind, db.now()))
    return row


def panel_url() -> str:
    return config.WEB_PANEL_URL or (f"{config.SITE_URL}/panel/" if config.SITE_URL else "")


async def login_link(user_id: int, name: str) -> str:
    base = panel_url()
    return f"{base}#login={await new_token(user_id, 'login', name)}" if base else ""


# ---------- помощники ----------

def _json(data: dict, status: int = 200) -> web.Response:
    from guard.api import _json as j
    return j(data, status)


def ok(**data) -> web.Response:
    return _json({"ok": True, **data})


def err(text: str, status: int = 400) -> web.Response:
    return _json({"ok": False, "error": text}, status)


async def body_of(request: web.Request) -> dict:
    try:
        data = await request.json()
    except ValueError:
        raise web.HTTPBadRequest(text='{"ok": false, "error": "нужен JSON"}', content_type="application/json") from None
    if not isinstance(data, dict):
        raise web.HTTPBadRequest(text='{"ok": false, "error": "нужен JSON-объект"}', content_type="application/json")
    return data


@web.middleware
async def auth(request: web.Request, handler):
    """Кто пришёл: initData из Telegram или ключ сессии. Кладёт request["uid"], request["owner"]."""
    if not request.path.startswith(PREFIX):
        return await handler(request)
    if request.path == PREFIX + "login":
        return await handler(request)
    uid = 0
    init_data = request.headers.get("X-Init-Data", "")
    if init_data:
        user = check_init_data(init_data, config.BOT_TOKEN)
        uid = user["id"] if user else 0
    else:
        bearer = request.headers.get("Authorization", "")
        if bearer.startswith("Bearer "):
            row = await _token_user(bearer[7:].strip(), "session")
            uid = row["user_id"] if row else 0
    if not uid:
        return err("войдите через бота: кнопка «🌐 Веб-панель» в личке", 401)
    request["uid"] = uid
    request["owner"] = perms.is_owner(uid)
    return await handler(request)


async def right_in(request: web.Request, chat_id: int, right: int) -> bool:
    if request["owner"]:
        return True
    if chat_id == texts.GLOBAL or BOT is None:
        return False
    return await perms.has(BOT, chat_id, request["uid"], right)


def chat_id_of(request: web.Request, name: str = "id") -> int:
    return int(request.match_info.get(name) or request.query.get("chat", "0"))


async def need(request: web.Request, right: int, name: str = "id") -> int:
    chat_id = chat_id_of(request, name)
    if chat_id != texts.GLOBAL and not await db.get_chat(chat_id):
        raise web.HTTPNotFound(text='{"ok": false, "error": "нет такого чата"}', content_type="application/json")
    if not await right_in(request, chat_id, right):
        raise web.HTTPForbidden(text='{"ok": false, "error": "нет права"}', content_type="application/json")
    return chat_id


# ---------- обработчики ----------

async def login(request: web.Request) -> web.Response:
    body = await body_of(request)
    row = await _token_user(str(body.get("token") or ""), "login")
    if row is None:
        return err("ссылка устарела, возьмите новую в боте", 401)
    await db._exec("DELETE FROM panel_tokens WHERE token_hash = ?", (row["token_hash"],))   # одноразовая
    return ok(session=await new_token(row["user_id"], "session", row["name"]), days=SESSION_TTL // 86400)


async def me(request: web.Request) -> web.Response:
    uid = request["uid"]
    result = []
    chats = await perms.chats_of(BOT, uid, 0) if BOT is not None else []
    for c in chats:
        f = perms.ALL_FLAGS | perms.R_ADMIN if request["owner"] else await perms.flags(BOT, c["chat_id"], uid)
        if not f:
            continue
        result.append({"id": c["chat_id"], "title": c["title"] or str(c["chat_id"]), "username": c["username"],
                       "settings": bool(f & perms.R_SETTINGS), "triggers": bool(f & perms.R_TRIGGERS),
                       "games": bool(f & perms.R_GAMES), "gone": bool(c.get("gone_at")),
                       "moved_to": c.get("moved_to") or 0})
    return ok(user=uid, owner=request["owner"], chats=result, bot=(await BOT.me()).username if BOT else "")


async def meta(request: web.Request) -> web.Response:
    return ok(groups=[{"name": g, "icon": texts.GROUP_ICONS.get(g, "📝"), "keys": texts.keys_of(g)}
                      for g in texts.groups() if request["owner"] or g not in texts.GLOBAL_ONLY_GROUPS],
              styles={"": "без цвета", "primary": "синяя", "success": "зелёная", "danger": "красная"},
              settings=[{"title": t, "fields": [{"key": k, "title": n, "type": ty,
                                                  "options": o if isinstance(o, dict) else None,
                                                  "range": list(o) if isinstance(o, tuple) else None}
                                                 for k, n, ty, o in items]} for t, items in SETTINGS],
              max_html=texts.MAX_HTML, design=request["owner"])


async def emoji(_request: web.Request) -> web.Response:
    return ok(emoji=[{"alt": a, "id": i} for a, i in out.PACK.items()])


async def chat_get(request: web.Request) -> web.Response:
    chat_id = await need(request, perms.R_SETTINGS)
    chat = await db.get_chat(chat_id)
    return ok(chat={"id": chat_id, "title": chat["title"], "values": {k: chat[k] for k in FIELDS}})


def clean_value(key: str, value):
    _, _, kind, opts = FIELDS[key]
    if kind == _BOOL:
        return 1 if value in (True, 1, "1", "true") else 0
    if kind == "int":
        v = int(value)
        lo, hi = opts
        if not lo <= v <= hi:
            raise ValueError(f"{FIELDS[key][1]}: от {lo} до {hi}")
        return v
    v = str(value or "")
    if v not in opts:
        raise ValueError(f"{FIELDS[key][1]}: нет такого варианта")
    return v


async def chat_put(request: web.Request) -> web.Response:
    chat_id = await need(request, perms.R_SETTINGS)
    body = await body_of(request)
    fields = {}
    for k, v in body.items():
        if k not in FIELDS:
            return err(f"нет настройки {k}")
        try:
            fields[k] = clean_value(k, v)
        except (ValueError, TypeError) as exc:
            return err(str(exc) or f"{k}: не то значение")
    if fields:
        await db.set_chat(chat_id, **fields)
    chat = await db.get_chat(chat_id)
    return ok(values={k: chat[k] for k in FIELDS})


async def texts_list(request: web.Request) -> web.Response:
    from guard.webapi import _item
    chat_id = await need(request, perms.R_SETTINGS)
    keys = [k for k in texts.TEXTS if request["owner"] or texts.TEXTS[k][0] not in texts.GLOBAL_ONLY_GROUPS]
    return ok(chat=chat_id, items=[await _item(chat_id, k) for k in keys])


def _key(request: web.Request) -> str:
    key = request.match_info["key"]
    if key not in texts.TEXTS:
        raise web.HTTPNotFound(text='{"ok": false, "error": "нет такого текста"}', content_type="application/json")
    return key


async def text_put(request: web.Request) -> web.Response:
    from guard.webapi import _item, text_fields
    chat_id, key = await need(request, perms.R_SETTINGS), _key(request)
    if texts.TEXTS[key][0] in texts.GLOBAL_ONLY_GROUPS and not request["owner"]:
        return err("этот текст меняет только владелец бота", 403)
    fields, error = text_fields(await body_of(request), design=request["owner"])
    if error:
        return err(error)
    await texts.set_text(chat_id, key, by=f"панель {request['uid']}", **fields)
    return ok(item=await _item(chat_id, key))


async def text_delete(request: web.Request) -> web.Response:
    from guard.webapi import _item
    chat_id, key = await need(request, perms.R_SETTINGS), _key(request)
    await texts.reset(chat_id, key)
    return ok(item=await _item(chat_id, key))


async def text_test(request: web.Request) -> web.Response:
    """Прислать текст в личку тому, кто нажал: с примерами подстановок, премиум-эмодзи и кнопками."""
    chat_id, key = await need(request, perms.R_SETTINGS), _key(request)
    t = await texts.template(chat_id, key)
    values = {k: e for k, (_, e) in texts.TEXTS[key][3].items()}
    try:
        html = texts.fill(t.html, values)
        markup = texts.markup(t, values)
        if t.photo:
            await texts.send_media(BOT, request["uid"], t.photo, caption=html[:texts.MAX_CAPTION], markup=markup)
        else:
            await BOT.send_message(request["uid"], html, reply_markup=markup, link_preview_options=out.NO_PREVIEW)
    except Exception as exc:
        return err(f"не отправилось: {exc}"[:200])
    return ok()


async def _list(request, getter):
    chat_id = await need(request, perms.R_SETTINGS)
    return ok(items=await getter(chat_id))


async def words_get(request):
    return await _list(request, db.stopwords)


async def domains_get(request):
    return await _list(request, db.domains)


def _items(body: dict) -> list[str]:
    items = body.get("items") or []
    if isinstance(items, str):
        items = items.replace(",", "\n").splitlines()
    return [str(x).strip().lower()[:64] for x in items if str(x).strip()][:500]


async def words_add(request):
    chat_id = await need(request, perms.R_SETTINGS)
    n = await db.add_stopwords(chat_id, _items(await body_of(request)))
    return ok(added=n, items=await db.stopwords(chat_id))


async def domains_add(request):
    chat_id = await need(request, perms.R_SETTINGS)
    n = await db.add_domains(chat_id, _items(await body_of(request)))
    return ok(added=n, items=await db.domains(chat_id))


async def words_del(request):
    chat_id = await need(request, perms.R_SETTINGS)
    await db.remove_stopword(chat_id, request.match_info["item"])
    return ok(items=await db.stopwords(chat_id))


async def domains_del(request):
    chat_id = await need(request, perms.R_SETTINGS)
    await db.remove_domain(chat_id, request.match_info["item"])
    return ok(items=await db.domains(chat_id))


async def triggers_get(request):
    from guard.modules import triggers
    chat_id = await need(request, perms.R_TRIGGERS)
    items = [{"word": t["word"], "kind": t["kind"], "text": richtext.to_web(t["html"])[:300]}
             for t in (await triggers.all_of(chat_id)).values()]
    return ok(items=items)


async def triggers_add(request):
    from guard.modules import triggers
    chat_id = await need(request, perms.R_TRIGGERS)
    body = await body_of(request)
    html = richtext.normalize_html(richtext.from_web(str(body.get("text") or "")))
    problem = richtext.check_html(html) if html else "напишите текст ответа"
    if problem:
        return err(problem)
    error = ""
    for w in str(body.get("word") or "").split(","):
        if triggers.norm(w):
            error = await triggers.save(chat_id, w, "text", "", html[:4000], request["uid"]) or error
    if error:
        return err(error)
    return await triggers_get(request)


async def triggers_del(request):
    from guard.modules import triggers
    chat_id = await need(request, perms.R_TRIGGERS)
    await triggers.delete(chat_id, request.match_info["item"])
    return await triggers_get(request)


async def debts_get(request):
    from guard.games import debts
    chat_id = await need(request, perms.R_GAMES)
    return ok(items=[{"id": d["id"], "n": i, "user_id": d["user_id"], "name": d["name"], "text": d["text"],
                      "date": debts.when(d["ts"])} for i, d in enumerate(await debts.open_of(chat_id), 1)])


async def debts_del(request):
    from guard.games import debts
    chat_id = await need(request, perms.R_GAMES)
    d = await debts.get(int(request.match_info["item"]))
    if d and d["chat_id"] == chat_id:
        await debts.close(d["id"], request["uid"], "панель")
    return await debts_get(request)


async def owner_only(request: web.Request) -> None:
    if not request["owner"]:
        raise web.HTTPForbidden(text='{"ok": false, "error": "только владелец бота"}', content_type="application/json")


async def buttons_get(request):
    from guard import webapi
    await owner_only(request)
    return await webapi.buttons_list(request)


async def button_put(request):
    from guard import webapi
    await owner_only(request)
    return await webapi.button_put(request)


def add_routes(app: web.Application) -> None:
    p, cid = PREFIX, r"{id:-?\d+}"
    r = app.router
    r.add_post(p + "login", login)
    r.add_get(p + "me", me)
    r.add_get(p + "meta", meta)
    r.add_get(p + "emoji", emoji)
    r.add_get(p + f"chat/{cid}", chat_get)
    r.add_put(p + f"chat/{cid}", chat_put)
    r.add_get(p + "texts", texts_list)
    r.add_put(p + "texts/{key}", text_put)
    r.add_delete(p + "texts/{key}", text_delete)
    r.add_post(p + "texts/{key}/test", text_test)
    r.add_get(p + f"chat/{cid}/words", words_get)
    r.add_post(p + f"chat/{cid}/words", words_add)
    r.add_delete(p + f"chat/{cid}/words/{{item}}", words_del)
    r.add_get(p + f"chat/{cid}/domains", domains_get)
    r.add_post(p + f"chat/{cid}/domains", domains_add)
    r.add_delete(p + f"chat/{cid}/domains/{{item}}", domains_del)
    r.add_get(p + f"chat/{cid}/triggers", triggers_get)
    r.add_post(p + f"chat/{cid}/triggers", triggers_add)
    r.add_delete(p + f"chat/{cid}/triggers/{{item}}", triggers_del)
    r.add_get(p + f"chat/{cid}/debts", debts_get)
    r.add_delete(p + f"chat/{cid}/debts/{{item:\\d+}}", debts_del)
    r.add_get(p + "buttons", buttons_get)
    r.add_put(p + r"buttons/{id:\d+}", button_put)
