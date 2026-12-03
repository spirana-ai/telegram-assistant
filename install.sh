#!/usr/bin/env bash
# Установка помощника на чистый сервер Ubuntu/Debian. Запуск: sudo bash install.sh
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v docker >/dev/null 2>&1; then
  echo "==> Устанавливаю Docker…"
  curl -fsSL https://get.docker.com | sh
fi

if [ ! -f .env ]; then
  echo "==> Настройка (данные сохранятся только в файле .env на этом сервере)"
  read -rp "TG_API_ID (с my.telegram.org): " TG_API_ID
  read -rp "TG_API_HASH: " TG_API_HASH
  read -rp "ANTHROPIC_API_KEY (Enter — пропустить, ИИ будет выключен): " ANTHROPIC_API_KEY
  read -rp "Часовой пояс, например Europe/Moscow или America/New_York [Europe/Moscow]: " TZ_NAME
  read -rp "Пара фраз о себе для ИИ (можно пусто): " OWNER_ABOUT
  cp .env.example .env
  sed -i "s|^TG_API_ID=.*|TG_API_ID=${TG_API_ID}|" .env
  sed -i "s|^TG_API_HASH=.*|TG_API_HASH=${TG_API_HASH}|" .env
  sed -i "s|^ANTHROPIC_API_KEY=.*|ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY}|" .env
  sed -i "s|^TZ_NAME=.*|TZ_NAME=${TZ_NAME:-Europe/Moscow}|" .env
  sed -i "s|^OWNER_ABOUT=.*|OWNER_ABOUT=${OWNER_ABOUT//|/ }|" .env
  chmod 600 .env
fi

mkdir -p data && chmod 700 data
docker compose build

if [ ! -f data/account.session ]; then
  echo "==> Вход в Telegram: введите номер телефона, код из Telegram и облачный пароль"
  docker compose run --rm assistant python login.py
fi

docker compose up -d
echo
echo "✅ Готово! Помощник работает. Проверьте «Избранное» в Telegram и напишите там .help"
echo "   Журнал: docker compose logs -f     Перезапуск: docker compose restart"
