#!/bin/sh
set -e

echo "Ожидание запуска PostgreSQL ($DB_HOST:$DB_PORT)..."
python -c "
import socket, time, os
host = os.getenv('DB_HOST', 'db')
port = int(os.getenv('DB_PORT', '5432'))
while True:
    try:
        with socket.create_connection((host, port), timeout=1):
            break
    except OSError:
        time.sleep(1)
"
echo "PostgreSQL доступен!"

echo "Применение миграций Alembic..."
alembic upgrade head

echo "Запуск приложения FastAPI..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
