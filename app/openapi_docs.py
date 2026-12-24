PET = {"id": 1, "owner_id": 1, "name": "Рекс", "type": "Собака", "age": 3, "status": "draft", "tags": []}
PUBLISHED = {**PET, "status": "published", "published_at": "2026-12-24T10:00:00Z"}
USER = {"id": 1, "username": "demo_owner", "email": "demo_owner@example.com", "full_name": "Демо-владелец", "is_sitter": False, "role": "user"}
TOKENS = {"access_token": "access-token", "refresh_token": "refresh-token", "token_type": "bearer"}
ARTICLE = {"id": 1, "author_id": 1, "title": "Подготовка к передержке", "content": "Подготовьте корм и документы.", "views": 0}
TASK = {"task_id": "550e8400-e29b-41d4-a716-446655440000", "status": "pending", "report_url": None}
TAG = {"id": 1, "name": "спокойный"}

OPERATIONS = {
    ("get", "/"): ("Главная страница API", "Возвращает приветствие сервера.", {"message": "Hello World"}),
    ("get", "/about"): ("О проекте", "Возвращает название, описание и команду проекта.", {"project": "FluffyHost", "description": "Сервис передержки животных", "team": {"name": "FluffyTeam", "members": ["Борисова Мария (Backend Developer)", "Миронов Ярослав (Backend Developer)"]}}),
    ("get", "/status"): ("Статус приложения", "Показывает, что API отвечает на HTTP-запросы.", {"status": "working", "application_name": "FluffyHost API"}),
    ("get", "/items/{item_id}"): ("Учебный пример path-параметра", "Возвращает переданный идентификатор.", {"item_id": 1, "status": "found"}),
    ("get", "/users"): ("Учебный пример query-параметров", "Возвращает фильтры без поиска в БД.", {"message": "Фильтрация пользователей", "filters": {"name": "Анна", "age": 20}}),
    ("post", "/items/"): ("Учебный расчёт цены", "Прибавляет налог к переданной цене.", {"item": {"name": "Миска", "price": 100, "tax": 10}, "total_price": 110}),
    ("get", "/pets/"): ("Список анкет по страницам", "Поддерживает page, size, поиск, фильтры и сортировку.", {"items": [PET], "total": 1, "page": 1, "size": 10, "pages": 1, "has_next": False, "has_prev": False}),
    ("get", "/pets/cursor"): ("Список анкет по курсору", "Используйте next_cursor для следующей порции анкет.", {"items": [PET], "size": 10, "next_cursor": None, "has_more": False}),
    ("get", "/pets/published"): ("Опубликованные анкеты", "Возвращает опубликованные анкеты с параметрами skip и limit.", [PUBLISHED]),
    ("get", "/pets/{pet_id}"): ("Получить анкету", "Возвращает активную анкету по ID.", PET),
    ("post", "/pets/"): ("Создать черновик анкеты", "Привязывает черновик к текущему пользователю. Лимит активных черновиков 10.", PET),
    ("patch", "/pets/{pet_id}/publish"): ("Опубликовать анкету", "Меняет статус на published и устанавливает дату публикации.", PUBLISHED),
    ("put", "/pets/{pet_id}"): ("Заменить поля анкеты", "Обновляет основные поля черновика целиком.", PET),
    ("patch", "/pets/{pet_id}"): ("Изменить часть полей анкеты", "Обновляет переданные поля черновика и теги.", PET),
    ("delete", "/pets/{pet_id}"): ("Мягко удалить анкету", "Отмечает анкету неактивной. Опубликованные анкеты удаляет модератор или администратор.", None),
    ("post", "/pets/{pet_id}/restore"): ("Восстановить анкету", "Администратор возвращает мягко удалённую анкету.", PET),
    ("get", "/users/{user_id}/pets"): ("Анкеты владельца", "Возвращает активные анкеты владельца.", [PET]),
    ("get", "/pets/{pet_id}/tags"): ("Теги анкеты", "Возвращает теги активной анкеты.", [TAG]),
    ("get", "/tags/{tag_id}/pets"): ("Анкеты с тегом", "Возвращает активные анкеты с указанным тегом.", [{**PET, "tags": [TAG]}]),
    ("post", "/api/v1/auth/register"): ("Регистрация", "Создаёт учётную запись и ставит приветственное уведомление в фон.", USER),
    ("post", "/api/v1/auth/login"): ("Вход", "Принимает username и password как form data и выдаёт пару токенов.", TOKENS),
    ("post", "/api/v1/auth/refresh"): ("Обновить access-токен", "Принимает refresh_token и выдаёт новый access_token.", TOKENS),
    ("get", "/api/v1/users/me"): ("Мой профиль", "Возвращает профиль текущего пользователя.", USER),
    ("get", "/users/"): ("Список пользователей", "Доступен администратору.", [USER]),
    ("patch", "/users/{user_id}/role"): ("Изменить роль", "Администратор назначает роль user, moderator или admin.", {**USER, "role": "moderator"}),
    ("get", "/admin/stats"): ("Статистика проекта", "Администратор получает счётчики пользователей, активных анкет и тегов.", {"total_users": 2, "users_by_role": {"admin": 1, "user": 1}, "total_pets": 1, "draft_pets": 1, "published_pets": 0, "total_tags": 0}),
    ("post", "/articles/"): ("Создать статью", "Записывает статью от имени текущего пользователя.", ARTICLE),
    ("get", "/articles/{article_id}"): ("Прочитать статью", "Возвращает статью и увеличивает счётчик просмотров.", {**ARTICLE, "views": 1}),
    ("post", "/articles/{article_id}/comments"): ("Добавить комментарий", "Сохраняет комментарий и ставит уведомление автору статьи в фон.", {"id": 1, "article_id": 1, "author_id": 2, "text": "Спасибо!"}),
    ("post", "/articles/{article_id}/report"): ("Запустить генерацию отчёта", "Возвращает 202 и идентификатор фоновой задачи.", TASK),
    ("get", "/report/{task_id}/status"): ("Статус отчёта", "Возвращает ссылку на скачивание после завершения задачи.", {**TASK, "status": "completed", "report_url": "/report/550e8400-e29b-41d4-a716-446655440000/download"}),
    ("get", "/report/{task_id}/download"): ("Скачать отчёт", "Возвращает готовый текстовый файл.", "ID статьи: 1\nКоличество просмотров: 1"),
}


def install_openapi_docs(app):
    original_openapi = app.openapi

    def openapi():
        schema = original_openapi()

        for (method, path), (summary, description, example) in OPERATIONS.items():
            operation = schema["paths"].get(path, {}).get(method)
            if operation is None:
                continue

            operation.update(summary=summary, description=description)
            operation.setdefault("tags", ["Служебные и учебные"])

            for code, response in operation["responses"].items():
                if code.startswith("2") and example is not None:
                    for media in response.get("content", {}).values():
                        media["example"] = example

        return schema

    app.openapi = openapi