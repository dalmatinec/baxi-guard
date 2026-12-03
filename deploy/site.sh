#!/usr/bin/env bash
# Сайт-справка модератора на своём поддомене с HTTPS (сертификат выпускается и продлевается сам).
#   bash /opt/baxi-guard/deploy/site.sh baksi-guard.pro
# Перед запуском в DNS домена должны быть A-записи @ и www на IP этого сервера (для поддомена: его запись).
# Для домена без поддомена www.домен перекидывает на домен.
# Делает: ставит Caddy (если нет), собирает страницу из guard/guide.py, короткие ссылки /bot, /add, /support
# ведут к боту, прописывает SITE_URL в .env модератора (кнопки «На сайте» в справке) и перезапускает его.
# Сайт Бакси (deploy/site.sh Бакси) не трогает: у модератора свой файл /etc/caddy/sites/guard.caddy.
set -euo pipefail
trap 'echo "❌ Остановился на строке $LINENO: $BASH_COMMAND"' ERR
[ "$(id -u)" = 0 ] || { echo "Запускать от root"; exit 1; }
DOMAIN="${1:-}"
[ -n "$DOMAIN" ] || { echo "Укажи домен: bash $0 baksi-guard.pro"; exit 1; }
DOMAIN="${DOMAIN#https://}"; DOMAIN="${DOMAIN%%/*}"; DOMAIN="${DOMAIN#www.}"
WWW=""
[ "$(echo "$DOMAIN" | tr -cd '.' | wc -c)" = 1 ] && WWW="www.$DOMAIN"   # корневой домен: ещё и www
DIR=/opt/baxi-guard
WEB=/var/www/guard

# DNS: поддомен должен смотреть на этот сервер, иначе сертификат не выпустится
MYIP=$(curl -fsS4 --max-time 5 https://api.ipify.org || true)
DNSIP=$(getent ahostsv4 "$DOMAIN" | awk 'NR==1 {print $1}' || true)
if [ -n "$MYIP" ] && [ "$DNSIP" != "$MYIP" ]; then
    echo "⚠️ $DOMAIN указывает на ${DNSIP:-ничего}, а этот сервер $MYIP."
    if [ -n "$WWW" ]; then
        echo "   В DNS домена добавь A-записи: @ → $MYIP и www → $MYIP, подожди 5-30 минут и запусти снова."
    else
        echo "   В DNS домена добавь A-запись: ${DOMAIN%%.*} → $MYIP, подожди 5-30 минут и запусти снова."
    fi
    exit 1
fi

# порт 80/443 занят другим веб-сервером: Caddy не запустится, а домен покажет «Welcome to nginx»
for web in nginx apache2; do
    if systemctl is-active --quiet "$web" 2>/dev/null; then
        own=$(find /etc/nginx/sites-enabled /etc/nginx/conf.d /etc/apache2/sites-enabled -type f -o -type l 2>/dev/null \
              | grep -vE '/(default|000-default\.conf)$' | head -1 || true)
        if [ -z "$own" ]; then
            echo "Отключаю $web: стоит только его заглушка, а сайтом занимается Caddy"
            systemctl disable --now "$web" >/dev/null 2>&1
        else
            echo "❌ На сервере работает $web со своими сайтами ($own). Он занимает порт 80/443."
            echo "   Если он не нужен: systemctl disable --now $web и запусти скрипт снова."
            exit 1
        fi
    fi
done

if ! command -v caddy >/dev/null; then
    echo "Ставлю Caddy (веб-сервер с автоматическим HTTPS)..."
    apt-get update -q
    apt-get install -y -q debian-keyring debian-archive-keyring apt-transport-https curl gnupg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
        | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
        > /etc/apt/sources.list.d/caddy-stable.list
    apt-get update -q
    apt-get install -y -q caddy
fi

# страница из guard/guide.py
"$DIR/.venv/bin/python" "$DIR/tools/build_site.py"
mkdir -p "$WEB"
cp -r "$DIR/site/public/." "$WEB/"

TOKEN=$(grep -E '^BOT_TOKEN=' "$DIR/.env" | head -1 | cut -d= -f2- | tr -d ' "'"'"'')
BOT=$(curl -fsS "https://api.telegram.org/bot${TOKEN}/getMe" \
      | python3 -c 'import sys,json; print(json.load(sys.stdin)["result"]["username"])' || true)
[ -n "$BOT" ] || { echo "Не узнал юзернейм модератора, проверь BOT_TOKEN в $DIR/.env"; exit 1; }
PORT=$(grep -E '^GUARD_API_PORT=' "$DIR/.env" | head -1 | cut -d= -f2- | tr -d ' "'"'"'')
PORT=${PORT:-8711}

mkdir -p /etc/caddy/sites
WWW_BLOCK=""
[ -n "$WWW" ] && WWW_BLOCK="$WWW {
    redir https://$DOMAIN{uri} permanent
}"
cat > /etc/caddy/sites/guard.caddy <<CADDY
# Сгенерировано /opt/baxi-guard/deploy/site.sh: сайт модератора (главная и справка /help). guard-caddy v2
$WWW_BLOCK
$DOMAIN {
    encode zstd gzip
    redir /bot     https://t.me/$BOT 302
    redir /add     https://t.me/$BOT?startgroup=guard&admin=delete_messages+restrict_members+pin_messages+invite_users 302
    redir /support https://t.me/$BOT?start=support 302
    # веб-панель: страница /panel/, её API идёт в модератора на 127.0.0.1 (только /v1/panel/, остальное закрыто)
    handle_path /panel/api/* {
        rewrite * /v1/panel{path}
        reverse_proxy 127.0.0.1:$PORT
    }
    handle {
        root * $WEB
        try_files {path} {path}.html {path}/index.html /index.html
        file_server
    }
    # страницы браузер всегда сверяет с сервером (новая версия видна сразу, чистить кеш не нужно),
    # картинки с ?v= в адресе: при замене адрес меняется сам
    @img path /img/*
    header @img Cache-Control "public, max-age=604800"
    @pages not path /img/*
    header @pages Cache-Control "no-cache"
    header {
        Strict-Transport-Security "max-age=31536000"
        X-Content-Type-Options nosniff
        Referrer-Policy strict-origin-when-cross-origin
    }
}
CADDY

# главный Caddyfile подключает файлы из sites/. Стандартный (заглушка Caddy на :80) заменяем
CF=/etc/caddy/Caddyfile
if [ ! -s "$CF" ] || grep -q "/usr/share/caddy" "$CF"; then
    printf '# сайты по отдельным файлам\nimport /etc/caddy/sites/*.caddy\n' > "$CF"
elif ! grep -q "import /etc/caddy/sites/\*.caddy" "$CF"; then
    printf '\n# сайты по отдельным файлам (справка модератора и другие)\nimport /etc/caddy/sites/*.caddy\n' >> "$CF"
fi
caddy validate --config "$CF" --adapter caddyfile >/dev/null
systemctl enable caddy >/dev/null 2>&1 || true
systemctl reload caddy 2>/dev/null || systemctl restart caddy

# SITE_URL в настройки модератора: кнопки «На сайте» в справке
if grep -q '^SITE_URL=' "$DIR/.env"; then
    sed -i "s|^SITE_URL=.*|SITE_URL=https://$DOMAIN|" "$DIR/.env"
else
    printf '\nSITE_URL=https://%s\n' "$DOMAIN" >> "$DIR/.env"
fi
systemctl restart baxi-guard

sleep 3
if curl -fsS --max-time 15 -o /dev/null "https://$DOMAIN/"; then
    echo "✅ Справка: https://$DOMAIN (бот @$BOT)"
else
    echo "⏳ Caddy выпускает сертификат, через минуту открой https://$DOMAIN"
fi
