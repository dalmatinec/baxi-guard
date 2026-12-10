"""Что засчитывается в ФК."""

from bot.fc.logic import counts


def test_counts_only_real_words():
    assert counts("привет всем")
    assert counts("Hello")
    assert counts("ну ок давай") is True        # «давай» 5 букв
    assert not counts("ок")
    assert not counts("go")
    assert not counts("+")
    assert not counts("😂😂😂")
    assert not counts("1234 5678")
    assert not counts("да ну")
    assert not counts("")
    assert counts("а" * 500)                     # длинный текст это одно сообщение
