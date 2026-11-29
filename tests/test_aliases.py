"""Русские слова вместо команд и несколько команд строками."""

from guard import aliases


def test_rewrite():
    assert aliases.rewrite("удалить", False)[0] == "/del"
    assert aliases.rewrite("Закреп", False)[0] == "/pin"
    assert aliases.rewrite("+доверие", False)[0] == "/allow"
    assert aliases.rewrite("/chat@bot", False)[0] == "/info"
    assert aliases.rewrite("отмена", True)[0] == "/cancel"
    assert aliases.rewrite("удалить", True) is None        # в личке удалять нечего
    assert aliases.rewrite("удалите спам", False) is None   # только слово целиком
    assert aliases.rewrite("ссылка на канал", False)[0] == "/link на канал"


def test_lines():
    parts = aliases.lines_of("/delt админы\n-тр hi\n\n/delt /welcom")
    assert [p[0] for p in parts] == ["/delt админы", "-тр hi", "/delt /welcom"]
    assert parts[1][1] == len("/delt админы\n")
    assert aliases.lines_of("/delt a\nпросто текст") is None
    assert aliases.lines_of("/setwelcome Привет\n/rules") is None
    assert aliases.lines_of("/del") is None
    assert aliases.lines_of("\n".join(["/delt x"] * 21)) is None
