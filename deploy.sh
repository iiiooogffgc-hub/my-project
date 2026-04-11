#!/usr/bin/env bash
# Deploy-скрипт для ton_bot.
# Устанавливает/обновляет файлы, настраивает systemd, перезапускает боты.
# Запускается на сервере из папки my-project:   bash deploy.sh

set -e

TON_DIR=/root/ton_bot
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=============================================="
echo "  TON BOT DEPLOY"
echo "=============================================="
echo

# --- 1. Убиваем старые ton_bot процессы (kattavn_bot не трогаем!) -----------
echo "[1/6] Останавливаю старые ton_bot процессы..."
systemctl stop ton_main 2>/dev/null || true
systemctl stop ton_user 2>/dev/null || true
# Страховка: точечно убиваем python-ы из venv именно ton_bot
pkill -9 -f "/root/ton_bot/venv/bin/python" 2>/dev/null || true
pkill -9 -f "python.*ton_bot/main_bot.py" 2>/dev/null || true
pkill -9 -f "python.*ton_bot/userbot.py" 2>/dev/null || true
sleep 3
echo "    ok"

# --- 2. Папка ton_bot --------------------------------------------------------
echo "[2/6] Проверяю /root/ton_bot ..."
mkdir -p "$TON_DIR"
echo "    ok"

# --- 3. Бэкап текущих файлов -------------------------------------------------
echo "[3/6] Бэкап текущих файлов..."
BACKUP="$TON_DIR/backup_$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BACKUP"
for f in db.py main_bot.py userbot.py auth.py; do
    if [ -f "$TON_DIR/$f" ]; then
        cp "$TON_DIR/$f" "$BACKUP/$f"
    fi
done
echo "    ok -> $BACKUP"

# --- 4. Копируем новые файлы -------------------------------------------------
echo "[4/6] Копирую новые файлы..."
cp "$REPO_DIR/ton_bot/db.py"       "$TON_DIR/db.py"
cp "$REPO_DIR/ton_bot/main_bot.py" "$TON_DIR/main_bot.py"
cp "$REPO_DIR/ton_bot/userbot.py"  "$TON_DIR/userbot.py"
cp "$REPO_DIR/ton_bot/auth.py"     "$TON_DIR/auth.py"
echo "    ok"

# --- 5. Venv и зависимости ---------------------------------------------------
echo "[5/6] Проверяю venv и зависимости..."
if [ ! -d "$TON_DIR/venv" ]; then
    echo "    создаю venv..."
    python3 -m venv "$TON_DIR/venv"
fi
"$TON_DIR/venv/bin/pip" install --quiet --upgrade pip
"$TON_DIR/venv/bin/pip" install --quiet "python-telegram-bot>=20" telethon
echo "    ok"

# --- 6. Systemd --------------------------------------------------------------
echo "[6/6] Настраиваю systemd..."
cp "$REPO_DIR/systemd/ton_main.service" /etc/systemd/system/ton_main.service
cp "$REPO_DIR/systemd/ton_user.service" /etc/systemd/system/ton_user.service
systemctl daemon-reload
systemctl enable ton_main ton_user >/dev/null 2>&1
systemctl start ton_main
sleep 5
systemctl start ton_user
sleep 3
echo "    ok"

echo
echo "=============================================="
echo "  СТАТУС"
echo "=============================================="
systemctl status ton_main --no-pager | head -6
echo "----------------------------------------------"
systemctl status ton_user --no-pager | head -6
echo
echo "Готово. Если хочешь посмотреть логи:"
echo "  journalctl -u ton_main -f"
echo "  journalctl -u ton_user -f"
echo
