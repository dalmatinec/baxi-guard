#!/usr/bin/env bash
# Обновить бота (и все копии white label) до свежей версии из GitHub:
#   bash /opt/baxi-guard/deploy/update.sh
set -euo pipefail
cd /opt/baxi-guard
# бэкап базы до обновления: на сервере и владельцу в личку бота (если не вышло, обновление всё равно идёт)
.venv/bin/python -m bot.services.backup || echo "бэкап перед обновлением не получился, проверь вручную"
git pull --ff-only
.venv/bin/pip install -q -r requirements.txt
cp deploy/baxi-guard.service /etc/systemd/system/baxi-guard.service
cp deploy/baxi-guard@.service /etc/systemd/system/baxi-guard@.service
systemctl daemon-reload
systemctl restart baxi-guard
# копии клиентов работают на том же коде, перезапускаем и их
for unit in $(systemctl list-units --type=service --state=running --no-legend 'baxi-guard@*' | awk '{print $1}'); do
    systemctl restart "$unit"
done
# сайт НЕ обновляем: /var/www/site это живой сайт Бакси (/opt/linkhub). Файлы сайта из baxi-guard попадут туда,
# только когда код модерации перенесут в основной Бакси
# защита: сторож, лимиты логов, автозапуск (повторный запуск безопасен)
bash /opt/baxi-guard/deploy/harden.sh --quiet || echo "harden.sh: не всё получилось, запусти его отдельно"
sleep 2
systemctl --no-pager --lines=5 status baxi-guard || true
