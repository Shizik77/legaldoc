# Система управления документами юридической фирмы (Docker)

Курсовой проект: «Настройка и администрирование системы управления документами
и файлами в крупных юридических фирмах».

Код проекта: https://github.com/Shizik77/legaldoc

## Состав — 5 контейнеров

| Контейнер | Образ | Роль |
|---|---|---|
| `legaldoc-app` | собирается из `Dockerfile` (python:3.12-slim + Flask + gunicorn) | приложение DMS: вход, загрузка, поиск, скачивание, роли, журнал аудита |
| `legaldoc-db` | `postgres:16-alpine` | метаданные документов, пользователи, журнал аудита; порт наружу не публикуется |
| `legaldoc-storage` | `minio/minio` | объектное хранилище самих файлов (бакет `legal-documents`) |
| `legaldoc-registry` | `registry:2` | локальный реестр образов на порту 5000: сюда образ приложения пушится перед деплоем в Swarm |
| `legaldoc-adminer` | `adminer:4` | веб-админка PostgreSQL на http://localhost:8081 (только localhost хоста, сервер по умолчанию — `db`) |

Данные переживают перезапуск контейнеров: тома `pgdata`, `miniodata` и `registrydata`.

## Запуск

```bash
cp .env.example .env        # затем заменить все пароли на свои
docker compose up -d --build
docker compose ps           # все пять контейнеров должны быть Up / healthy
```

Открыть: http://localhost:8080

Демо-учётки: `admin/admin123`, `lawyer/lawyer123`, `assistant/assistant123`
(помощник не видит чужие документы со статусом «Строго конфиденциально»).

Консоль MinIO: http://localhost:9001 (логин/пароль — из `.env`).
Реестр образов: http://localhost:5000 (каталог репозиториев — `/v2/_catalog`).
Adminer: http://localhost:8081 (доступ только с localhost, сервер — `db`).

## Администрирование

```bash
docker compose ps                    # состояние контейнеров
docker compose logs -f app           # логи приложения
docker compose restart app           # перезапуск одного сервиса
docker compose exec db psql -U legaldoc -d legaldoc
docker compose pull && docker compose up -d   # обновление образов
./backup.sh /backup                  # резервная копия БД + файлов
docker compose down                  # остановить (данные в томах сохраняются)
docker compose down -v               # остановить и УДАЛИТЬ данные томов
```

## Кластер Docker Swarm и деплой стека

```bash
docker compose up -d registry    # тот же локальный реестр, сервисом из compose
docker build -t localhost:5000/legaldoc-app:latest .
docker push localhost:5000/legaldoc-app:latest
docker compose stop registry      # стек поднимет свой registry с тем же томом registrydata
docker swarm init --advertise-addr 127.0.0.1
docker stack deploy -c docker-stack.yml legaldoc
docker service ls
docker service scale legaldoc_app=2        # масштабирование приложения
docker stack services legaldoc
docker stack rm legaldoc                   # остановить стек (или: docker swarm leave --force)
```

> Сервисы `db`, `storage`, `registry` и `adminer` закреплены за manager-узлом (`node.role == manager`):
> у них есть постоянные тома, и две реплики на разных узлах им нельзя.
> Масштабируется только `app` — он stateless, файлы лежат в MinIO.

## CI/CD

- `.github/workflows/deploy.yml` — GitHub Actions: при push в `main` собирает образ,
  публикует его на Docker Hub (нужны секреты репозитория `DOCKER_USERNAME` и `DOCKER_PASSWORD`),
  затем в отдельной задаче поднимает систему через compose и проверяет `/health`.
- `./ci-local.sh` — тот же сценарий локально, без GitHub и Docker Hub.

## Проверка без Docker (только если нет Docker)

```bash
pip install -r requirements.txt
STORAGE_TYPE=local DATABASE_URL=sqlite:///local.db LOCAL_UPLOAD_DIR=./uploads python app.py
```

> В локальном режиме пакеты `psycopg2-binary` и `minio` не используются,
> но всё равно устанавливаются из `requirements.txt` — это нормально.
