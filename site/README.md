# site: сайт модератора

* `pages/` страницы. `index.html` главная, написана руками, `panel/` веб-панель (мини-приложение, API: guard/panel.py).
* `img/` картинки для галереи (снимки из Telegram).
* `public/` сборка, в git не лежит.

Сборка: `python tools/build_site.py` (главная + `/help` и `/commands` из `guard/texts/guide.py`).
На сервере сайт собирают и выкладывают `deploy/site.sh домен` (первый раз) и `deploy/update.sh`.
