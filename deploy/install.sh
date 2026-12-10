#!/usr/bin/env bash
# Установка или обновление бота на Ubuntu/Debian. Запускать от root:
#   bash /opt/baxi-guard/deploy/install.sh
# При первом запуске спросит токен, свой Telegram ID и ключ нейросети, запишет в /opt/baxi-guard/.env
set -euo pipefail

DIR=/opt/baxi-guard
cd "$DIR" || { echo "Сначала: git clone https://github.com/dalmatinec/baxi-guard $DIR"; exit 1; }

# swap 2 ГБ, если на сервере его ещё нет (уже есть: не трогаем, он общий для всех ботов)
bash "$DIR/deploy/swap.sh" 2 >/dev/null && echo "Swap: $(swapon --show=SIZE --noheadings | head -1)"

if ! python3 -c "import venv, ensurepip" 2>/dev/null; then
    apt-get update -qq && apt-get install -y -qq python3-venv
fi
id baxi-guard >/dev/null 2>&1 || useradd --system --home "$DIR" --shell /usr/sbin/nologin baxi-guard

[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

if [ ! -f .env ]; then
    cp .env.example .env
    read -rp "Токен бота от @BotFather: " TOKEN
    read -rp "Твой Telegram ID (несколько через запятую): " OWNERS
    read -rp "Ключ API нейросети, можно пусто: " AIKEY
    sed -i "s|^BOT_TOKEN=.*|BOT_TOKEN=$TOKEN|; s|^OWNER_IDS=.*|OWNER_IDS=$OWNERS|; s|^AI_API_KEY=.*|AI_API_KEY=$AIKEY|" .env
fi
mkdir -p data
chown -R baxi-guard:baxi-guard data
chown baxi-guard:baxi-guard .env && chmod 600 .env

cp deploy/baxi-guard.service /etc/systemd/system/baxi-guard.service
systemctl daemon-reload
systemctl enable baxi-guard >/dev/null
systemctl restart baxi-guard
bash "$DIR/deploy/harden.sh" --quiet || true
sleep 3
systemctl --no-pager --lines=8 status baxi-guard || true
echo
echo "Готово. Логи: journalctl -u baxi-guard -f   Настройки: nano $DIR/.env, потом systemctl restart baxi-guard"
