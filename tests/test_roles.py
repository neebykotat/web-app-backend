import pytest
from jose import jwt
from httpx import AsyncClient
from app.auth import SECRET_KEY, ALGORITHM, hash_password
from tests.conftest import TestingSessionLocal
from models import User


async def _create_user_with_role(username: str, email: str, role: str) -> User:
    async with TestingSessionLocal() as session:
        user = User(
            username=username,
            email=email,
            hashed_password=hash_password("StrongPassword1!"),
            full_name=f"User {role}",
            is_sitter=False,
            role=role,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user


async def _login(client: AsyncClient, username: str) -> dict:
    resp = await client.post(
        "/api/v1/auth/login",
        data={"username": username, "password": "StrongPassword1!"},
    )
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}", "raw_token": token}


@pytest.mark.anyio
async def test_jwt_contains_role_and_default_role_is_user(client: AsyncClient):
    reg_resp = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "role_default_user",
            "email": "role_default@example.com",
            "password": "StrongPassword1!",
            "password_confirm": "StrongPassword1!",
            "full_name": "Обычный Юзер",
        },
    )
    assert reg_resp.status_code == 201
    assert reg_resp.json()["role"] == "user"

    auth = await _login(client, "role_default_user")
    payload = jwt.decode(auth["raw_token"], SECRET_KEY, algorithms=[ALGORITHM])
    assert payload["sub"] == "role_default_user"
    assert payload["role"] == "user"


@pytest.mark.anyio
async def test_admin_endpoints_access_and_role_management(client: AsyncClient):
    admin = await _create_user_with_role("super_admin", "super_admin@example.com", "admin")
    moderator = await _create_user_with_role("site_mod", "site_mod@example.com", "moderator")
    regular = await _create_user_with_role("just_user", "just_user@example.com", "user")

    admin_headers = {"Authorization": (await _login(client, admin.username))["Authorization"]}
    mod_headers = {"Authorization": (await _login(client, moderator.username))["Authorization"]}
    user_headers = {"Authorization": (await _login(client, regular.username))["Authorization"]}

    # Обычный пользователь и модератор получают 403 на GET /users/ и GET /admin/stats
    assert (await client.get("/users/", headers=user_headers)).status_code == 403
    assert (await client.get("/users/", headers=mod_headers)).status_code == 403
    assert (await client.get("/admin/stats", headers=user_headers)).status_code == 403

    # Админ получает 200 на список пользователей и статистику
    users_resp = await client.get("/users/", headers=admin_headers)
    assert users_resp.status_code == 200
    assert any(u["username"] == "just_user" for u in users_resp.json())

    stats_resp = await client.get("/admin/stats", headers=admin_headers)
    assert stats_resp.status_code == 200
    assert stats_resp.json()["total_users"] >= 3

    # Обычный пользователь не может менять роли (403)
    forbidden_role_change = await client.patch(
        f"/users/{regular.id}/role",
        json={"role": "admin"},
        headers=user_headers,
    )
    assert forbidden_role_change.status_code == 403

    # Админ меняет роль (200)
    change_role_resp = await client.patch(
        f"/users/{regular.id}/role",
        json={"role": "moderator"},
        headers=admin_headers,
    )
    assert change_role_resp.status_code == 200
    assert change_role_resp.json()["role"] == "moderator"


@pytest.mark.anyio
async def test_published_deletion_rules_for_user_and_moderator(client: AsyncClient):
    author = await _create_user_with_role("pet_author", "pet_author@example.com", "user")
    moderator = await _create_user_with_role("pet_mod", "pet_mod@example.com", "moderator")

    author_headers = {"Authorization": (await _login(client, author.username))["Authorization"]}
    mod_headers = {"Authorization": (await _login(client, moderator.username))["Authorization"]}

    create_resp = await client.post(
        "/pets/",
        json={"name": "Тайсон", "type": "Собака", "age": 4},
        headers=author_headers,
    )
    pet_id = create_resp.json()["id"]
    await client.patch(f"/pets/{pet_id}/publish", headers=author_headers)

    # Обычный пользователь НЕ может удалить свою опубликованную анкету 403
    user_del_resp = await client.delete(f"/pets/{pet_id}", headers=author_headers)
    assert user_del_resp.status_code == 403

    # Модератор МОЖЕТ удалить чужую опубликованную анкету 204
    mod_del_resp = await client.delete(f"/pets/{pet_id}", headers=mod_headers)
    assert mod_del_resp.status_code == 204

@pytest.mark.anyio
async def test_admin_delete_and_restore_pet_flow(client: AsyncClient):
    author = await _create_user_with_role("owner_for_restore", "owner_restore@example.com", "user")
    admin = await _create_user_with_role("admin_restorer", "admin_restorer@example.com", "admin")

    author_headers = {"Authorization": (await _login(client, author.username))["Authorization"]}
    admin_headers = {"Authorization": (await _login(client, admin.username))["Authorization"]}

    create_resp = await client.post(
        "/pets/",
        json={"name": "Рекс", "type": "Собака", "age": 3},
        headers=author_headers,
    )
    assert create_resp.status_code == 201
    pet_id = create_resp.json()["id"]
    await client.patch(f"/pets/{pet_id}/publish", headers=author_headers)

    # Обычный пользователь не может восстанавливать удалённую запись (403)
    user_restore_resp = await client.post(f"/pets/{pet_id}/restore", headers=author_headers)
    assert user_restore_resp.status_code == 403

    # Админ удаляет чужую опубликованную анкету (204)
    admin_del_resp = await client.delete(f"/pets/{pet_id}", headers=admin_headers)
    assert admin_del_resp.status_code == 204

    # Админ восстанавливает удалённую анкету (200)
    admin_restore_resp = await client.post(f"/pets/{pet_id}/restore", headers=admin_headers)
    assert admin_restore_resp.status_code == 200
    assert admin_restore_resp.json()["id"] == pet_id

    # Повторное восстановление уже активной анкеты возвращает 404
    restore_again_resp = await client.post(f"/pets/{pet_id}/restore", headers=admin_headers)
    assert restore_again_resp.status_code == 404


@pytest.mark.anyio
async def test_role_and_access_edge_cases(client: AsyncClient):
    user_a = await _create_user_with_role("draft_owner", "draft_owner@example.com", "user")
    user_b = await _create_user_with_role("stranger_user", "stranger@example.com", "user")
    admin = await _create_user_with_role("edge_admin", "edge_admin@example.com", "admin")

    headers_a = {"Authorization": (await _login(client, user_a.username))["Authorization"]}
    headers_b = {"Authorization": (await _login(client, user_b.username))["Authorization"]}
    admin_headers = {"Authorization": (await _login(client, admin.username))["Authorization"]}

    # Смена роли несуществующему пользователю возвращает 404
    not_found_role = await client.patch(
        "/users/999999/role",
        json={"role": "moderator"},
        headers=admin_headers,
    )
    assert not_found_role.status_code == 404

    # Создаём черновик от user_a
    create_resp = await client.post(
        "/pets/",
        json={"name": "Мурзик", "type": "Кот", "age": 2},
        headers=headers_a,
    )
    pet_id = create_resp.json()["id"]

    # Чужой пользователь (user_b) не может опубликовать или удалить чужой черновик (403)
    assert (await client.patch(f"/pets/{pet_id}/publish", headers=headers_b)).status_code == 403
    assert (await client.delete(f"/pets/{pet_id}", headers=headers_b)).status_code == 403

    # Владелец (user_a) может удалить свой черновик (204)
    assert (await client.delete(f"/pets/{pet_id}", headers=headers_a)).status_code == 204
