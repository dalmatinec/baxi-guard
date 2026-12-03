#!/usr/bin/env bash
# Чистовой запуск на этом сервере: стереть базы Бакси и модератора и запустить с новыми токенами и владельцами.
#   bash /opt/baxi-guard/deploy/fresh-start.sh
# Что делает:
#   1. проверяет, что это НЕ сервер боевого Бакси (satpaev.ceo), и просит подтвердить словом;
#   2. останавливает ботов и складывает копию баз и .env в /root/backup-fresh-ДАТА (вернуть можно оттуда);
#   3. стирает базы (чаты, роли, тексты, триггеры, долги, ники, монеты, всё);
#   4. спрашивает новые токены (скрыто, Enter: оставить старый) и ID владельцев, меняет общий ключ между ботами;
#   5. запускает ботов, сбрасывает накопившиеся старые обновления, перенастраивает сайт под новый юзернейм.
# Токены видит только этот сервер: в чат их не присылать.
set -euo pipefail
trap 'echo "❌ Остановился на строке $LINENO. Копия баз (если успела) в $BK"; exit 1' ERR
[ "$(id -u)" = 0 ] || { echo "Запускать от root"; exit 1; }

G=/opt/baxi-guard
B=/opt/linkhub
BK=/root/backup-fresh-$(date +%Y%m%d-%H%M)
[ -f "$G/.env" ] || { echo "Нет $G/.env: модератор здесь не установлен"; exit 1; }
HAS_B=0; [ -f "$B/.env" ] && HAS_B=1

# ---------- защита от запуска на боевом сервере ----------
MYIP=$(curl -s -4 --max-time 5 https://api.ipify.org || hostname -I | awk '{print $1}')
PROD=$(getent ahostsv4 satpaev.ceo 2>/dev/null | awk 'NR==1{print $1}' || true)
if [ -n "$PROD" ] && [ "$PROD" = "$MYIP" ] && [ "${FORCE_PROD:-}" != 1 ]; then
    echo "Отказ: satpaev.ceo смотрит на этот сервер ($MYIP), здесь боевой Бакси. Его не трогаем."
    exit 1
fi

echo "Сервер: $MYIP ($(hostname))"
echo "Будет стёрто: база модератора ($G/data)$([ $HAS_B = 1 ] && echo " и база Бакси ($B/data)")."
echo "Копия всего ляжет в $BK."
read -r -p "Точно стереть и начать с нуля? Напишите СНЕСТИ: " OK
[ "$OK" = "СНЕСТИ" ] || { echo "Отменено, ничего не тронуто."; exit 0; }

WIPE_B=0
if [ $HAS_B = 1 ]; then
    read -r -p "Бакси на этом сервере тоже стереть? [Y/n]: " A
    case "${A:-y}" in [Nn]*) WIPE_B=0 ;; *) WIPE_B=1 ;; esac
fi

# ---------- помощники ----------
getenv() { grep -E "^$2=" "$1" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"'"'"' ' || true; }
setenv() {  # файл ключ значение
    if grep -qE "^$2=" "$1"; then sed -i "s|^$2=.*|$2=$3|" "$1"; else echo "$2=$3" >> "$1"; fi
}
tg() {  # токен метод -> JSON (токен не попадает в список процессов)
    curl -s --max-time 10 -K - <<< "url = \"https://api.telegram.org/bot$1/$2\""
}
field() { python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('result',{}).get('$1','') if d.get('ok') else '')"; }
ask_token() {  # подпись старый -> новый (проверенный)
    local label=$1 old=$2 t me
    while true; do
        read -r -s -p "Токен $label от @BotFather (Enter: оставить старый): " t; echo >&2
        t=${t:-$old}
        [ -n "$t" ] || { echo "  Токен пустой." >&2; continue; }
        me=$(tg "$t" getMe | field username)
        if [ -n "$me" ]; then echo "  ✅ @$me" >&2; echo "$t"; return; fi
        echo "  ❌ Telegram не принял токен, проверьте и вставьте снова." >&2
    done
}

# ---------- 1. стоп и копия ----------
systemctl stop baxi-guard-health.timer baxi-guard 2>/dev/null || true
[ $WIPE_B = 1 ] && { systemctl stop linkhub-health.timer linkhub 2>/dev/null || true; }
mkdir -p "$BK"; chmod 700 "$BK"
tar -C "$G" -czf "$BK/guard.tgz" data .env
[ $WIPE_B = 1 ] && tar -C "$B" -czf "$BK/baxi.tgz" data .env $( [ -d "$B/instances" ] && echo instances )
echo "✅ копия: $BK"

# ---------- 2. стереть базы ----------
rm -rf "$G/data"; install -d -o baxi-guard -g baxi-guard "$G/data"
if [ $WIPE_B = 1 ]; then
    rm -rf "$B/data"; install -d -o linkhub -g linkhub "$B/data"
    if [ -d "$B/instances" ] && [ -n "$(ls -A "$B/instances" 2>/dev/null)" ]; then
        echo "⚠️  В $B/instances есть копии клиентов, их не трогал (они в копии тоже)."
    fi
fi
echo "✅ базы стёрты"

# ---------- 3. токены, владельцы, ключи ----------
GT=$(ask_token "модератора (Бакси Гард)" "$(getenv "$G/.env" BOT_TOKEN)")
setenv "$G/.env" BOT_TOKEN "$GT"
if [ $WIPE_B = 1 ]; then
    while true; do
        BT=$(ask_token "Бакси" "$(getenv "$B/.env" BOT_TOKEN)")
        [ "$BT" != "$GT" ] && break
        echo "  ❌ Это токен модератора. У Бакси должен быть свой бот." >&2
    done
    setenv "$B/.env" BOT_TOKEN "$BT"
    BID=$(tg "$BT" getMe | field id)
    [ -n "$BID" ] && setenv "$G/.env" BAXI_BOT_ID "$BID"
fi

OLD_OWN=$(getenv "$G/.env" OWNER_IDS)
while true; do
    read -r -p "ID владельцев через запятую (узнать: @userinfobot) [$OLD_OWN]: " OWN
    OWN=$(echo "${OWN:-$OLD_OWN}" | tr -d ' ')
    [[ "$OWN" =~ ^[0-9]+(,[0-9]+)*$ ]] && break
    echo "  Только цифры через запятую, например 123456789,987654321"
done
setenv "$G/.env" OWNER_IDS "$OWN"
if [ $WIPE_B = 1 ]; then
    setenv "$B/.env" OWNER_IDS "$OWN"
    grep -qE "^CREATOR_IDS=" "$B/.env" && setenv "$B/.env" CREATOR_IDS "$OWN"
fi

read -r -p "ID группы поддержки (Enter: обращения в личку владельцам): " SUP
[[ "${SUP:-}" =~ ^-?[0-9]+$ ]] || SUP=""
setenv "$G/.env" SUPPORT_CHAT_ID "$SUP"

# новые ключи: общий между ботами и веб-админки (старые больше не подходят)
KEY=$(openssl rand -hex 24)
setenv "$G/.env" WEB_API_KEY "$(openssl rand -hex 24)"
if [ $WIPE_B = 1 ] || [ -n "$(getenv "$G/.env" BAXI_API_KEY)" ]; then
    if [ $WIPE_B = 1 ]; then
        setenv "$G/.env" BAXI_API_KEY "$KEY"
        setenv "$B/.env" BAXI_API_KEY "$KEY"
        grep -qE "^GUARD_API_URL=" "$B/.env" || setenv "$B/.env" GUARD_API_URL "http://127.0.0.1:$(getenv "$G/.env" GUARD_API_PORT | grep . || echo 8711)"
    fi
fi
setenv "$G/.env" NICK_PRICE 1000
setenv "$G/.env" STICKER_PRICE 10000
chown baxi-guard:baxi-guard "$G/.env"; chmod 600 "$G/.env"
[ $WIPE_B = 1 ] && { chown linkhub:linkhub "$B/.env"; chmod 600 "$B/.env"; }
echo "✅ .env обновлены"

# ---------- 4. запуск ----------
tg "$GT" "deleteWebhook?drop_pending_updates=true" >/dev/null || true     # старые сообщения не разбирать
if [ $WIPE_B = 1 ]; then
    tg "$BT" "deleteWebhook?drop_pending_updates=true" >/dev/null || true
    systemctl start linkhub linkhub-health.timer 2>/dev/null || systemctl start linkhub
fi
systemctl start baxi-guard baxi-guard-health.timer 2>/dev/null || systemctl start baxi-guard

# сайт: короткие ссылки /bot и /add ведут на юзернейм бота, а он мог смениться
SITE=$(getenv "$G/.env" SITE_URL | sed -E 's|^https?://||; s|/.*||')
if [ -n "$SITE" ] && [ -f /etc/caddy/sites/guard.caddy ]; then
    bash "$G/deploy/site.sh" "$SITE" >/dev/null 2>&1 && echo "✅ сайт $SITE перенастроен" || echo "⚠️  сайт не перенастроился: bash $G/deploy/site.sh $SITE"
fi

sleep 4
echo
echo "Модератор: $(systemctl is-active baxi-guard) · @$(tg "$GT" getMe | field username)"
[ $WIPE_B = 1 ] && echo "Бакси:     $(systemctl is-active linkhub) · @$(tg "$BT" getMe | field username)"
echo "Владельцы: $OWN"
echo "Копия старого: $BK (удалить, когда всё проверите: rm -rf $BK)"
echo
echo "Дальше: добавьте ботов в чат администраторами. Если бот не отвечает: journalctl -u baxi-guard -n 50"
