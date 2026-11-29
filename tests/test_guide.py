"""Справка: поиск находит нужный раздел, у всех разделов есть всё нужное, русские команды модерации."""

from guard.texts import guide
from guard.parse import RU_COMMAND_RE, strip_command


def test_search_finds_sections():
    assert guide.search("капча")[0].key == "newcomers"
    assert guide.search("Спам")[0].key == "protect"
    assert guide.search("/ban")[0].key == "moderation"
    assert guide.search("мут")[0].key == "moderation"
    assert guide.search("ник")[0].key == "profile"
    assert guide.search("перенос")[0].key == "move"
    assert guide.search("ёжик") == []


def test_sections_complete():
    keys = {s.key for s in guide.SECTIONS}
    assert len(keys) == len(guide.SECTIONS)
    for s in guide.SECTIONS:
        assert s.who in guide.WHO and s.points and s.words and s.lead
        assert all(k in keys for k in s.see), s.key


def test_ru_commands():
    assert strip_command("мут 2h флуд") == "2h флуд"
    assert strip_command("снять варн") == ""
    assert RU_COMMAND_RE.match("мутный") is None
    assert RU_COMMAND_RE.match("Бан @vasya").group(1) == "Бан"
