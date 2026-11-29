# deploy: сервер

| Скрипт | Когда |
|---|---|
| `new-server.sh` | новый сервер с нуля: защита, Бакси и модератор |
| `server.sh` | только защита сервера: firewall, fail2ban, обновления, swap, лимиты |
| `install.sh` | поставить модератора (токен спросит скрыто) |
| `update.sh` | обновить модератора и сайт: `bash /opt/baxi-guard/deploy/update.sh` |
| `site.sh` | сайт на домене: `bash /opt/baxi-guard/deploy/site.sh домен` |
| `guard-health.sh` | проверка здоровья по таймеру |
| `move-baxi.sh` | перенос Бакси между серверами (check, move, rollback) |
| `wipe-server.sh` | очистить тестовый сервер, на рабочем откажется |
| `test-stand.sh` | тестовый стенд |

Токены и ключи только в `.env` на сервере.
