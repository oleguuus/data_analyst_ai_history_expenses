# ExpenseStory AI - Backend MVP Setup

## Что уже настроено
- FastAPI backend с health-check эндпоинтом.
- Подключение к PostgreSQL через async SQLAlchemy.
- Alembic миграция для таблиц:
  - `users`
  - `reports`
  - `llm_usage_logs`
- `docker-compose.yml` для PostgreSQL и pgAdmin.

## Структура
- `backend/app/main.py` - точка входа FastAPI.
- `backend/app/core/config.py` - настройки приложения и БД.
- `backend/app/core/database.py` - async engine и сессии.
- `backend/app/models/` - SQLAlchemy модели.
- `backend/alembic/` - конфигурация и версии миграций.

## Как запустить локально

1. Поднять PostgreSQL и pgAdmin:

```bash
docker compose up -d
```

2. Перейти в backend и создать `.env`:

```bash
cd backend
copy .env.example .env
```

3. Создать виртуальное окружение и установить зависимости:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

4. Применить миграцию:

```bash
alembic upgrade head
```

5. Запустить FastAPI:

```bash
uvicorn app.main:app --reload --port 8000
```

6. Проверить, что сервис жив:

```bash
curl http://127.0.0.1:8000/health
```

Ожидаемый ответ:

```json
{"status":"ok"}
```

## Доступ к pgAdmin
- URL: `http://localhost:5050`
- Email: `admin@local.dev`
- Password: `admin`

Для подключения к Postgres из pgAdmin:
- Host: `postgres` (если pgAdmin в docker) или `localhost` (если с хоста)
- Port: `5432`
- DB: `expensestory`
- User: `expensestory`
- Password: `expensestory`

## Важно по модели данных
- Используется таблица `reports` (вместо `analyses`) как основной источник истории отчетов.
- Поле `plan_text` заполняется позже, когда пользователь запрашивает персональный план.
- Логи LLM (`llm_usage_logs`) связаны с конкретным отчетом через `report_id`.
