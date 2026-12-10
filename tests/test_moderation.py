"""Тесты логики модерации: слова и команды, срок, цель, причина, оформление. python -m pytest -q"""

from datetime import datetime, timedelta

from bot.moderation import logic


def test_words_and_slash():
    p = logic.parse_command("мут 2ч флуд")
    assert (p.action, p.rest, p.slash) == ("mute", "2ч флуд", False)
    p = logic.parse_command("/ban@baksi_robot 7d реклама")
    assert (p.action, p.rest, p.slash) == ("ban", "7d реклама", True)
    assert logic.parse_command("снять пред").action == "unwarn"
    assert logic.parse_command("Преды").action == "warns"
    assert logic.parse_command("пред").action == "warn"
    assert logic.parse_command("/unwarn").action == "unwarn"
    assert logic.parse_command("/ping").action == "ping"
    assert logic.parse_command("айди") is None   # у /id, /ping, /chat нет русских слов
    assert logic.parse_command("пинг") is None


def test_not_commands():
    assert logic.parse_command("бананы вкусные") is None
    assert logic.parse_command("предлагаю пойти") is None
    assert logic.parse_command("размутить бы его") is None
    assert logic.parse_command("/start") is None
    assert logic.parse_command("") is None


def test_duration():
    assert logic.parse_duration("30m") == 1800
    assert logic.parse_duration("2ч") == 7200
    assert logic.parse_duration("3д") == 3 * 86400
    assert logic.parse_duration("1w") == 604800
    assert logic.parse_duration("1н") == 604800
    assert logic.parse_duration("30") is None   # без единицы это не срок
    assert logic.parse_duration("флуд") is None


def test_split_args_any_order():
    a = logic.split_args("@vasya 2ч флуд в чате", "mute")
    assert (a.target, a.seconds, a.reason) == ("@vasya", 7200, "флуд в чате")
    a = logic.split_args("2ч @vasya флуд", "mute")
    assert (a.target, a.seconds, a.reason) == ("@vasya", 7200, "флуд")
    a = logic.split_args("123456789", "unban")
    assert a.target == "123456789"
    a = logic.split_args("реклама", "warn")
    assert (a.target, a.seconds, a.reason) == ("", None, "реклама")
    a = logic.split_args("100 раз просили", "warn")   # короткое число не ID
    assert a.target == "" and a.reason == "100 раз просили"


def test_extra_text_for_non_free_actions():
    assert logic.split_args("по горло", "del").extra == "по горло"
    assert logic.split_args("тихо", "pin").extra == "тихо"
    assert logic.split_args("", "kick").extra == ""


def test_span_and_term():
    assert logic.span(1800) == "30 мин"
    assert logic.span(3600) == "1 ч"
    assert logic.span(5400) == "1 ч 30 мин"
    assert logic.span(2 * 86400) == "2 дн"
    now = datetime(2026, 12, 10, 12, 30)
    assert logic.term(7200, now) == "2 ч, до 14:30"
    assert logic.term(7 * 86400, now) == "7 дн, до 17.12"
    assert logic.term(None, now) == "навсегда"
    assert logic.term(400 * 86400, now) == "навсегда"
    assert logic.until_text(now + timedelta(hours=23), now) == "до 11:30"


def test_fill_lines_drops_empty():
    tpl = "🔇 Мут: {кто}\nСрок: {срок}\nПричина: {причина}"
    assert logic.fill_lines(tpl, {"кто": "Иван", "срок": "1 ч", "причина": ""}) == "🔇 Мут: Иван\nСрок: 1 ч"
    assert logic.fill_lines(tpl, {"кто": "Иван", "срок": "1 ч", "причина": "флуд"}).endswith("Причина: флуд")


def test_texts_have_no_long_dash_or_guillemets():
    from bot.moderation import texts
    for key, (_, _, default, _) in texts.TEXTS.items():
        assert "—" not in default and "«" not in default and "»" not in default, key


def test_cooldown():
    c = logic.Cooldown(10)
    assert c.allow("a", now=100)
    assert not c.allow("a", now=105)
    assert c.allow("b", now=105)
    assert c.allow("a", now=111)
