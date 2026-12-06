import pytest
from httpx import AsyncClient


async def _register_and_login(client: AsyncClient, username: str, email: str) -> dict:
    await client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "email": email,
            "password": "StrongPassword1!",
            "password_confirm": "StrongPassword1!",
            "full_name": "Тестовый Пользователь",
            "is_sitter": False,
        },
    )
    login_resp = await client.post(
        "/api/v1/auth/login",
        data={"username": username, "password": "StrongPassword1!"},
    )
    token = login_resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.anyio
async def test_profanity_filter_in_pet_name(client: AsyncClient):
    headers = await _register_and_login(client, "profanity_user", "profanity@example.com")

    response = await client.post(
        "/pets/",
        json={"name": "Пёс дурак", "type": "Собака", "age": 2},
        headers=headers,
    )
    assert response.status_code == 422


@pytest.mark.anyio
async def test_publish_workflow_and_edit_restriction(client: AsyncClient):
    headers = await _register_and_login(client, "publisher_user", "publisher@example.com")

    #должен автоматически проставляться статус draft и published_at=None
    create_resp = await client.post(
        "/pets/",
        json={"name": "Арчи", "type": "Собака", "breed": "Корги", "age": 3},
        headers=headers,
    )
    assert create_resp.status_code == 201
    pet = create_resp.json()
    pet_id = pet["id"]
    assert pet["status"] == "draft"
    assert pet["published_at"] is None

    #черновик можно редактировать
    edit_draft_resp = await client.patch(
        f"/pets/{pet_id}",
        json={"age": 4},
        headers=headers,
    )
    assert edit_draft_resp.status_code == 200
    assert edit_draft_resp.json()["age"] == 4

    #публикуем анкету
    publish_resp = await client.patch(f"/pets/{pet_id}/publish", headers=headers)
    assert publish_resp.status_code == 200
    published_pet = publish_resp.json()
    assert published_pet["status"] == "published"
    assert published_pet["published_at"] is not None

    #проверяем эндпоинт получения только опубликованных анкет
    list_pub_resp = await client.get("/pets/published")
    assert list_pub_resp.status_code == 200
    published_ids = [item["id"] for item in list_pub_resp.json()]
    assert pet_id in published_ids

    #попытка редактировать опубликованную анкету возвращает 403 (и для PUT, и для PATCH)
    put_pub_resp = await client.put(
        f"/pets/{pet_id}",
        json={"name": "Арчи 2", "type": "Собака", "age": 5},
        headers=headers,
    )
    assert put_pub_resp.status_code == 403

    patch_pub_resp = await client.patch(
        f"/pets/{pet_id}",
        json={"name": "Арчи 2"},
        headers=headers,
    )
    assert patch_pub_resp.status_code == 403


@pytest.mark.anyio
async def test_draft_limit_10_per_user(client: AsyncClient):
    headers = await _register_and_login(client, "draft_limit_user", "draftlimit@example.com")

    #все должны пройти (201)
    for i in range(10):
        resp = await client.post(
            "/pets/",
            json={"name": f"Черновик {i+1}", "type": "Кот", "age": 1},
            headers=headers,
        )
        assert resp.status_code == 201

    #11-й черновик должен вернуть ошибку 400
    resp_11 = await client.post(
        "/pets/",
        json={"name": "Лишний черновик", "type": "Кот", "age": 1},
        headers=headers,
    )
    assert resp_11.status_code == 400
