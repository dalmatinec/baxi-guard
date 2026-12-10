"""Навести порядок в .env: все настройки по разделам с короткими пояснениями. Значения не меняет и не печатает.
Старый файл сохраняет рядом (.env.bak-дата). Неизвестные настройки уходят в конец, в раздел «Прочее».
Запуск: cd /opt/baxi-guard && python3 deploy/env-tidy.py   (или путь к файлу: python3 deploy/env-tidy.py .env)"""

import shutil
import sys
from datetime import datetime
from pathlib import Path

SECTIONS = [
    ("🤖 Telegram", [
        ("BOT_TOKEN", "токен бота от @BotFather"),
        ("OWNER_IDS", "Telegram ID владельцев через запятую (@userinfobot)"),
        ("STORAGE_CHAT_ID", "закрытый канал для копий постов-триггеров, бот в нём админ, -100... Пусто: из чата"),
    ]),
    ("👑 Создатель", [
        ("CREATOR", "1: бот хвалит создателя и защищает его, 0: выключено"),
        ("CREATOR_IDS", "ID создателя, если не совпадает с OWNER_IDS"),
        ("CREATOR_NAME", "как бот называет создателя"),
        ("CREATOR_CONTACT", "контакт для заказа проектов, например @username"),
    ]),
    ("🧠 Нейросеть (DeepSeek)", [
        ("AI_API_KEY", "ключ нейросети. Пусто: бот отвечает только фразами из базы"),
        ("AI_BASE_URL", "адрес сервиса нейросети"),
        ("AI_MODEL", "модель"),
        ("AI_NO_THINKING", "1: без режима размышлений (быстрее и дешевле)"),
        ("DAILY_LIMIT_USD", "сколько $ в сутки можно потратить на все чаты"),
        ("PRICE_IN", "цена входа, $ за 1 млн токенов (для подсчёта расхода)"),
        ("PRICE_OUT", "цена ответа, $ за 1 млн токенов"),
        ("PRICE_CACHE", "цена кэша, $ за 1 млн токенов"),
        ("PRICE_PEAK_X", "во сколько раз дороже в часы пика"),
        ("PEAK_HOURS_UTC", "часы пика по UTC, пн-пт"),
        ("CONTEXT_MESSAGES", "сколько последних сообщений чата видит нейросеть"),
        ("MEMORY_EVERY", "через сколько сообщений человека обновлять заметки о нём"),
        ("MEMORY_FIRST", "первые заметки после стольких сообщений"),
        ("KZT_PER_USD", "курс тенге для подсчёта расхода"),
    ]),
    ("👁 Зрение, 🎨 рисование, 🌐 поиск", [
        ("OPENROUTER_API_KEY", "openrouter.ai: зрение и рисование. Включаются в /admin → ИИ и голос"),
        ("SERPER_API_KEY", "serper.dev: настоящая выдача Google, 2 500 бесплатных на старте"),
        ("TAVILY_API_KEY", "tavily.com: умный поиск, 1 000 бесплатных в месяц. Пусто: Google Новости"),
        ("SEARCH_PROVIDER", "google (Tavily и Google Новости) или yandex"),
        ("YANDEX_SEARCH_KEY", "поиск Яндекса (только облако Россия)"),
        ("YANDEX_FOLDER_ID", "каталог Яндекса для поиска"),
        ("YANDEX_SEARCH_URL", ""), ("YANDEX_IAM_URL", ""), ("YANDEX_SEARCH_KEY_FILE", ""), ("YANDEX_SEARCH_GRPC", ""),
    ]),
    ("🎙 Голос", [
        ("YANDEX_API_KEY", "Яндекс SpeechKit: распознавание голосовых и запасной голос"),
        ("ELEVENLABS_API_KEY", "ElevenLabs: основной голос"),
        ("VOICE_NAME", "голос Яндекса"),
        ("VOICE_ROLE", "манера голоса Яндекса"),
        ("VOICE_SPEED", "скорость речи"),
        ("VOICE_MAX_CHARS", "самый длинный ответ голосом, символов"),
        ("VOICE_DAY_REPLIES", "голосовых ответов в день на чат"),
        ("VOICE_DAY_HEARD", "распознанных голосовых в день на чат"),
        ("VOICE_MAX_SECONDS", "самое длинное голосовое для распознавания, секунд"),
    ]),
    ("💬 Бот в чатах", [
        ("DEFAULT_NAME", "имя бота в новых чатах. Пусто: имя из профиля Telegram"),
        ("DEFAULT_PERSONA", "характер в новых чатах"),
        ("DEFAULT_TOPIC", "тема в новых чатах"),
        ("DEFAULT_CHANCE", "как часто сам влезает в разговор"),
        ("DEFAULT_AI_SHARE", "доля ответов нейросетью"),
        ("DEFAULT_COOLDOWN", "пауза между его вставками, секунд"),
        ("BOT_GENDER", "f: женская версия"),
        ("LITE", "1: облегчённая версия без игр и денег"),
        ("SELF_NAMES", "своё имя в 6 падежах через запятую"),
        ("NAME_ALIASES", "как его ещё зовут"),
        ("NAME_NOTE", "что сказать, когда спрашивают имя"),
        ("RENAME_FROM", "прежнее имя по падежам (переименование)"),
        ("HELP_CMD", "команда «что я умею»"),
        ("WEATHER_CITY", "город погоды по умолчанию"),
        ("APPROVAL_HOURS", "сколько часов ждать одобрения нового чата"),
        ("TRIAL_DAYS", "пробный период, дней"),
    ]),
    ("💰 Оплата рекламы", [
        ("PAY_TON_ADDRESS", "кошелёк USDT в сети TON"),
        ("TONCENTER_API_KEY", "ключ toncenter (@tonapibot), можно пусто"),
        ("TONCENTER_URL", ""), ("USDT_MASTER", ""),
        ("PAY_TRON_ADDRESS", "кошелёк USDT TRC20 (на T)"),
        ("TRONGRID_API_KEY", "ключ trongrid.io, можно пусто"),
        ("TRONGRID_URL", ""), ("TRON_USDT_CONTRACT", ""),
        ("AD_CHANNEL_ID", "канал для закрепов рекламы, -100..."),
    ]),
    ("🖥 Сервер", [
        ("TZ_NAME", "часовой пояс"),
        ("DATA_DIR", "папка с базой"),
        ("LOG_LEVEL", "подробность логов"),
        ("BACKUP_CHANNEL", "закрытый канал для ежедневного бэкапа, -100..."),
        ("SITE_URL", "адрес сайта"),
        ("LINKHUB_ENV", ""), ("EDITION", ""), ("INSTANCES_DIR", ""), ("INSTANCE_NAME", ""),
    ]),
]


def parse(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#") or "=" not in raw:
            continue
        key, val = raw.removeprefix("export ").split("=", 1)
        values[key.strip()] = val
    return values


ALWAYS = {"STORAGE_CHAT_ID": ""}   # строки, которые появляются в .env, даже если их ещё нет


def build(values: dict[str, str]) -> str:
    values = {**ALWAYS, **values}
    out, used = [], set()
    for title, keys in SECTIONS:
        present = [(k, note) for k, note in keys if k in values]
        if not present:
            continue
        out.append(f"# ========== {title} ==========")
        for key, note in present:
            if note:
                out.append(f"# {note}")
            out.append(f"{key}={values[key]}")
            used.add(key)
        out.append("")
    rest = [k for k in values if k not in used]
    if rest:
        out.append("# ========== Прочее ==========")
        out += [f"{k}={values[k]}" for k in rest]
        out.append("")
    return "\n".join(out)


def main() -> None:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / ".env")
    values = parse(path.read_text())
    if path.name == ".env":
        backup = path.with_name(f".env.bak-{datetime.now():%Y%m%d-%H%M}")
        shutil.copy2(path, backup)
        print(f"Копия старого файла: {backup.name}")
    path.write_text(build(values))
    print(f"Готово: {len(values)} настроек по разделам в {path.name}. Значения не менялись.")


main()
