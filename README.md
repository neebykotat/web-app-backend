# FluffyHost API

Бэкенд учебной платформы для индивидуальной передержки домашних животных. Пользователи создают и публикуют анкеты питомцев, читают статьи об уходе и оставляют комментарии. API формирует отчёты о просмотрах статей в фоне.

Команда: Мария Борисова и Ярослав Миронов.

## Технологии и структура

Python 3.12, FastAPI, Pydantic, SQLAlchemy, PostgreSQL, Alembic, JWT, bcrypt, pytest, HTTPX и Docker Compose.

- `app/main.py` — HTTP-маршруты и зависимости FastAPI.
- `app/schemas.py` — схемы запросов и ответов.
- `app/services/pet_service.py` — бизнес-правила для анкет.
- `app/auth.py` — хеширование паролей и выпуск токенов.
- `app/background_tasks.py` — имитация уведомлений, генерация и очистка отчётов.
- `models.py`, `migrations/` — модели и миграции БД.
- `tests/` — тесты API на изолированной SQLite в памяти.

## Локальный запуск

Установите Python 3.12 и запустите PostgreSQL. Создайте базу `fluffyhost_db` или укажите имя своей базы в `.env`.

```powershell
git clone --branch develop https://github.com/neebykotat/web-app-backend.git
cd web-app-backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Укажите в `.env` параметры своей базы данных и случайный `SECRET_KEY`. Ключ можно сгенерировать командой `python -c "import secrets; print(secrets.token_hex(32))"`.

```powershell
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

- [Swagger UI](http://127.0.0.1:8000/docs)
- [ReDoc](http://127.0.0.1:8000/redoc)
- [OpenAPI JSON](http://127.0.0.1:8000/openapi.json)
- [Проверка API](http://127.0.0.1:8000/status)

## Запуск через Docker Compose

Создайте `.env` из `.env.example`, если файла ещё нет. Compose запускает отдельную PostgreSQL и применяет миграции при старте API. Перед запуском освободите порт `8000`, если его занимает локальный Uvicorn.

```powershell
docker compose config -q
docker compose up --build --wait
docker compose ps
Invoke-RestMethod http://127.0.0.1:8000/status
```

Чтобы остановить сервисы с сохранением данных, выполните `docker compose down`.

## Авторизация и примеры запросов

В Swagger нажмите **Authorize** и введите логин и пароль. При прямом запросе `POST /api/v1/auth/login` передайте `username` и `password` как form data. Для защищённых запросов используйте `Authorization: Bearer <access_token>`. Обновление токена принимает JSON `{"refresh_token": "..."}`.

`POST /pets/` создаёт черновик от имени текущего пользователя и возвращает `201 Created`.

```json
{
  "name": "Рекс",
  "type": "Собака",
  "age": 3,
  "tags": ["спокойный"]
}
```

- `PATCH /pets/{pet_id}/publish` публикует анкету.
- `GET /pets/?page=1&size=5&status=published` возвращает страницу с `items`, `total` и метаданными пагинации.
- `GET /pets/cursor?size=5` возвращает порцию анкет. Для следующего запроса передайте `next_cursor` в параметре `cursor`.
- `GET /articles/{article_id}` увеличивает счётчик просмотров.
- `POST /articles/{article_id}/report` возвращает `202 Accepted` и `task_id`.
- `GET /report/{task_id}/status` возвращает состояние задачи. Когда отчёт готов, ответ содержит `report_url`.

Статусы отчётов хранятся в памяти процесса. Для демонстрации используйте один воркер Uvicorn. Приветственные письма и уведомления о комментариях имитируются записями в журнале.

## Демо-данные и тесты

В локальной учебной базе подготовьте пользователей `demo_owner`, `demo_reader`, `demo_admin`, анкету и статью. Назначьте собственный демо-пароль в переменной `DEMO_PASSWORD`.

```powershell
$env:DEMO_PASSWORD = 'FluffyDemo16!'
python seed.py
python -m pytest --cov-fail-under=70
```

Для базы в Compose вместо локального `python seed.py` используйте `docker compose exec -e DEMO_PASSWORD api python seed.py`. Пароль передаётся из переменной текущего терминала. Демо-учётные записи предназначены для закрытой учебной базы.

## Облачный API

[![Доступность FluffyHost API](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fweb-app-backend-production-e44d829f.up.railway.app%2Fstatus&query=%24.status&label=Railway%20API&color=2ea44f)](https://web-app-backend-production-e44d829f.up.railway.app/docs)

- [Рабочий API](https://web-app-backend-production-e44d829f.up.railway.app/)
- [Swagger UI](https://web-app-backend-production-e44d829f.up.railway.app/docs)