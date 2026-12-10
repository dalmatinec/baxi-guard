#!/usr/bin/env bash
# Собрать код Карамельки (dalmatinec/userbot) из кода Бакси. Запускается разработчиком, не на сервере:
#   bash deploy/sync-karamelka.sh /путь/к/userbot
# Код общий: Карамелька это тот же бот с BOT_GENDER=f и LITE=1 в .env. Скрипт копирует код, меняет пути
# и имя сервиса (baxi-guard → karamelka), убирает лишнее (сайт, копии клиентов, Docker) и не трогает .env.example
# Карамельки и её README, если они уже есть.
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DST="${1:?Куда: путь к клону userbot}"
[ -d "$DST/.git" ] || { echo "$DST не git-репозиторий"; exit 1; }

keep=$(mktemp -d)
for f in .env.example README.md; do [ -f "$DST/$f" ] && cp "$DST/$f" "$keep/$f"; done

# чистим всё, кроме .git
find "$DST" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +

# копируем код без лишнего (tar есть везде, rsync не всегда)
(cd "$SRC" && tar -cf - \
  --exclude=./.git --exclude=./data --exclude=./.venv --exclude=./instances --exclude='__pycache__' \
  --exclude=./.pytest_cache --exclude=./.ruff_cache --exclude=./site --exclude=./Dockerfile \
  --exclude=./docker-compose.yml --exclude=./.dockerignore --exclude=./deploy/site.sh --exclude=./deploy/client.sh \
  --exclude=./deploy/sync-karamelka.sh --exclude=./CLAUDE.md --exclude=./.env .) | tar -xf - -C "$DST"

cd "$DST/deploy"
mv baxi-guard.service karamelka.service
mv baxi-guard-health.service karamelka-health.service
mv baxi-guard-health.timer karamelka-health.timer
mv baxi-guard@.service karamelka@.service
# сайта у Карамельки нет: убираем его обновление из update.sh
sed -i '/# если сайт уже настроен/,/^fi$/d' update.sh
# в скриптах и сервисах: имя сервиса, пользователь, папка, репозиторий
sed -i 's#dalmatinec/baxi-guard#dalmatinec/userbot#g; s/baxi-guard/karamelka/g' ./*.sh ./*.service ./*.timer
cd "$DST"
# подсказки в админке: пути и команды на сервере
grep -rl --include=*.py -e '/opt/baxi-guard' -e 'restart baxi-guard' -e 'journalctl -u baxi-guard' bot | while read -r f; do
  sed -i 's#/opt/baxi-guard#/opt/karamelka#g; s/restart baxi-guard/restart karamelka/g; s/journalctl -u baxi-guard/journalctl -u karamelka/g' "$f"
done

for f in .env.example README.md; do [ -f "$keep/$f" ] && cp "$keep/$f" "$DST/$f"; done
rm -rf "$keep"
echo "Готово: $DST. Проверь git status и закоммить."
