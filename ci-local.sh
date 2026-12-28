#!/usr/bin/env bash
# Локальный аналог CI/CD без GitHub и Docker Hub:
# те же этапы, что в deploy.yml, но на одной машине и без публикации образа.
# Запуск:  ./ci-local.sh
# На выходе: код 0 — система собралась и ответила на /health.
set -euo pipefail

command -v docker >/dev/null 2>&1 || { echo "Docker не установлен"; exit 1; }

echo "== Этап 1. Проверка синтаксиса docker-compose.yml"
docker compose config -q

echo "== Этап 2. Сборка образа приложения"
docker compose build app

echo "== Этап 3. Запуск всех трёх сервисов"
[ -f .env ] || cp .env.example .env
docker compose up -d

echo "== Этап 4. Проверка доступности (ждём до 90 секунд)"
ok=""
for i in $(seq 1 30); do
  if curl -fs http://localhost:${APP_PORT:-8080}/health >/dev/null 2>&1; then
    ok=1; break
  fi
  sleep 3
done
if [ -z "${ok}" ]; then
  echo "Приложение не ответило на /health"
  docker compose logs app
  exit 1
fi

echo "== Этап 5. Остановка тестовых контейнеров"
docker compose down -v
echo "CI: OK"
