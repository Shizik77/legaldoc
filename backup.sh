#!/usr/bin/env bash
# Резервное копирование системы: дамп PostgreSQL + архив хранилища MinIO.
# Запуск на сервере, где поднят docker-compose:  ./backup.sh /backup
# Восстановление БД:  docker exec -i legaldoc-db pg_restore -U legaldoc -d legaldoc < backup/db.dump
set -euo pipefail

BACKUP_DIR="${1:-./backup}"
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT="${BACKUP_DIR}/${STAMP}"
mkdir -p "${OUT}"

echo "==> Дамп базы данных..."
docker exec legaldoc-db pg_dump -U "${POSTGRES_USER:-legaldoc}" -d "${POSTGRES_DB:-legaldoc}" -Fc > "${OUT}/db.dump"

echo "==> Архив тома с файлами MinIO..."
docker run --rm -v legaldoc_miniodata:/data -v "${OUT}:/backup" alpine \
  tar czf /backup/miniodata.tar.gz -C /data .

echo "Готово: ${OUT}"
ls -lh "${OUT}"
