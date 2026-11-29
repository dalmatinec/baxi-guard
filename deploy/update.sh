#!/usr/bin/env bash
# Обновить модератора до свежей версии из GitHub:
#   bash /opt/baxi-guard/deploy/update.sh
set -euo pipefail
trap 'echo "❌ Остановился на строке $LINENO: $BASH_COMMAND"' ERR
cd /opt/baxi-guard
# собранный сайт и другие сгенерированные файлы не должны мешать обновлению
git checkout -- site 2>/dev/null || true
git clean -fdq site 2>/dev/null || true
git pull --ff-only
.venv/bin/pip install -q -r requirements.txt
cp deploy/baxi-guard.service /etc/systemd/system/baxi-guard.service
cp deploy/baxi-guard-health.service deploy/baxi-guard-health.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now baxi-guard-health.timer >/dev/null
# справка на сайте собирается из того же текста, что и /faq в боте
if [ -d /var/www/guard ]; then
    .venv/bin/python tools/build_site.py >/dev/null && cp -r site/public/. /var/www/guard/
fi
# сайт уже есть, а настройка Caddy старая (без панели или без правил кеша): перенастроить один раз
if [ -f /etc/caddy/sites/guard.caddy ] && ! grep -q "guard-caddy v2" /etc/caddy/sites/guard.caddy; then
    DOMAIN=$(grep -E '^SITE_URL=' .env | head -1 | sed -E 's|^SITE_URL=https?://||; s|/.*||; s|["'"'"' ]||g')
    [ -n "$DOMAIN" ] && bash deploy/site.sh "$DOMAIN" || true
fi
systemctl restart baxi-guard
sleep 2
systemctl --no-pager --lines=5 status baxi-guard || true
