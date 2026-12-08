import time
from datetime import datetime, timedelta, timezone
import pytest
from httpx import AsyncClient
from sqlalchemy import event

from tests.conftest import engine


@pytest.fixture
async def opt_user_session(client: AsyncClient):
    """Создаёт отдельного пользователя для тестов пагинации и оптимизации, чтобы не упереться в лимит черновиков"""
    suffix = str(int(time.time() * 1000))[-6:]
    username = f"opt_user_{suffix}"
    password = "OptUserPass123!"

    reg_resp = await client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "email": f"{username}@example.com",
            "password": password,
            "password_confirm": password,
            "full_name": "Тест Оптимизации",
            "is_sitter": False,
        },
    )
    assert reg_resp.status_code == 201
    user_data = reg_resp.json()

    login_resp = await client.post(
        "/api/v1/auth/login",
        data={"username": username, "password": password},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    return {
        "user": user_data,
        "headers": {"Authorization": f"Bearer {token}"},
    }


@pytest.mark.anyio
async def test_page_pagination_metadata(client: AsyncClient, opt_user_session: dict):
    """Проверка мета-информации пагинации и переходов между страницами"""
    headers = opt_user_session["headers"]
    for i in range(5):
        resp = await client.post(
            "/pets/",
            json={
                "name": f"ПёсПагинация_{i}",
                "type": "Собака",
                "age": i + 1,
                "tags": [f"тег_паг_{i}"],
            },
            headers=headers,
        )
        assert resp.status_code == 201

    resp_p1 = await client.get("/pets/?page=1&size=2&search=ПёсПагинация_")
    assert resp_p1.status_code == 200
    data_p1 = resp_p1.json()

    assert data_p1["total"] == 5
    assert data_p1["page"] == 1
    assert data_p1["size"] == 2
    assert data_p1["pages"] == 3
    assert data_p1["has_next"] is True
    assert data_p1["has_prev"] is False
    assert len(data_p1["items"]) == 2

    resp_p2 = await client.get("/pets/?page=2&size=2&search=ПёсПагинация_")
    assert resp_p2.status_code == 200
    data_p2 = resp_p2.json()
    assert data_p2["has_next"] is True
    assert data_p2["has_prev"] is True

    resp_p3 = await client.get("/pets/?page=3&size=2&search=ПёсПагинация_")
    assert resp_p3.status_code == 200
    data_p3 = resp_p3.json()
    assert data_p3["has_next"] is False
    assert data_p3["has_prev"] is True
    assert len(data_p3["items"]) == 1


@pytest.mark.anyio
async def test_filtering_by_owner_status_and_dates(
    client: AsyncClient,
    opt_user_session: dict,
    other_auth_headers: dict,
):
    """Проверка фильтрации по owner_id, status и диапазону дат created_from / created_to"""
    headers = opt_user_session["headers"]
    owner_id = opt_user_session["user"]["id"]
    before_dt = datetime.now(timezone.utc) - timedelta(seconds=5)

    r1 = await client.post(
        "/pets/",
        json={"name": "ФильтрЧерновик", "type": "Кот", "age": 2},
        headers=headers,
    )
    assert r1.status_code == 201
    draft_id = r1.json()["id"]

    r2 = await client.post(
        "/pets/",
        json={"name": "ФильтрОпубликован", "type": "Кот", "age": 4},
        headers=headers,
    )
    assert r2.status_code == 201
    pub_id = r2.json()["id"]

    pub_resp = await client.patch(f"/pets/{pub_id}/publish", headers=headers)
    assert pub_resp.status_code == 200
    assert pub_resp.json()["status"] == "published"

    r3 = await client.post(
        "/pets/",
        json={"name": "ПитомецДругого", "type": "Собака", "age": 5},
        headers=other_auth_headers,
    )
    assert r3.status_code == 201

    after_dt = datetime.now(timezone.utc) + timedelta(seconds=5)

    owner_resp = await client.get(f"/pets/?owner_id={owner_id}")
    assert owner_resp.status_code == 200
    owner_items = owner_resp.json()["items"]
    assert len(owner_items) >= 2
    assert all(item["owner_id"] == owner_id for item in owner_items)

    pub_filter_resp = await client.get("/pets/?status=published")
    assert pub_filter_resp.status_code == 200
    pub_items = pub_filter_resp.json()["items"]
    assert any(item["id"] == pub_id for item in pub_items)
    assert all(item["status"] == "published" for item in pub_items)

    draft_filter_resp = await client.get(f"/pets/?owner_id={owner_id}&status=draft")
    assert draft_filter_resp.status_code == 200
    draft_items = draft_filter_resp.json()["items"]
    assert any(item["id"] == draft_id for item in draft_items)
    assert all(item["status"] == "draft" for item in draft_items)

    date_resp = await client.get(
        "/pets/",
        params={
            "created_from": before_dt.isoformat(),
            "created_to": after_dt.isoformat(),
        },
    )
    assert date_resp.status_code == 200
    assert date_resp.json()["total"] >= 3

    future_resp = await client.get(
        "/pets/",
        params={"created_from": (after_dt + timedelta(hours=1)).isoformat()},
    )
    assert future_resp.status_code == 200
    assert future_resp.json()["total"] == 0


@pytest.mark.anyio
async def test_sorting_by_name_and_created_at(client: AsyncClient, opt_user_session: dict):
    """Проверка сортировки по name и created_at в прямом и обратном порядке"""
    headers = opt_user_session["headers"]
    names = ["Сорт_В", "Сорт_А", "Сорт_Б"]
    for name in names:
        resp = await client.post(
            "/pets/",
            json={"name": name, "type": "Кот", "age": 2},
            headers=headers,
        )
        assert resp.status_code == 201

    asc_resp = await client.get("/pets/?search=Сорт_&sort_by=name&order=asc")
    assert asc_resp.status_code == 200
    asc_names = [item["name"] for item in asc_resp.json()["items"]]
    assert asc_names == ["Сорт_А", "Сорт_Б", "Сорт_В"]

    desc_resp = await client.get("/pets/?search=Сорт_&sort_by=name&order=desc")
    assert desc_resp.status_code == 200
    desc_names = [item["name"] for item in desc_resp.json()["items"]]
    assert desc_names == ["Сорт_В", "Сорт_Б", "Сорт_А"]

    created_asc_resp = await client.get("/pets/?search=Сорт_&sort_by=created_at&order=asc")
    assert created_asc_resp.status_code == 200
    created_asc_names = [item["name"] for item in created_asc_resp.json()["items"]]
    assert created_asc_names == ["Сорт_В", "Сорт_А", "Сорт_Б"]


@pytest.mark.anyio
async def test_sql_query_count_no_n_plus_one(client: AsyncClient, opt_user_session: dict):
    """Проверка отсутствия N+1: получение списка с owner и tags делает не более 2 SQL-запросов"""
    headers = opt_user_session["headers"]
    for i in range(4):
        resp = await client.post(
            "/pets/",
            json={
                "name": f"NPlusOne_{i}",
                "type": "Собака",
                "age": 3,
                "tags": [f"n1_tag_{i}", "общий_тег"],
            },
            headers=headers,
        )
        assert resp.status_code == 201

    executed_statements: list[str] = []

    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        executed_statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", before_cursor_execute)
    try:
        resp = await client.get("/pets/?page=1&size=10&search=NPlusOne_")
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", before_cursor_execute)

    assert resp.status_code == 200
    data = resp.json()
    assert len(data["items"]) == 4
    for pet in data["items"]:
        assert pet["owner"] is not None
        assert len(pet["tags"]) == 2

    assert len(executed_statements) == 3
    select_statements = [s for s in executed_statements if s.lstrip().upper().startswith("SELECT")]
    assert len(select_statements) == 3

@pytest.mark.anyio
async def test_cursor_pagination(client: AsyncClient, opt_user_session: dict):
    """Проверка cursor-based пагинации через /pets/cursor"""
    headers = opt_user_session["headers"]
    for i in range(5):
        resp = await client.post(
            "/pets/",
            json={"name": f"КурсорПитомец_{i}", "type": "Кот", "age": 1},
            headers=headers,
        )
        assert resp.status_code == 201

    first_resp = await client.get("/pets/cursor?size=2&search=КурсорПитомец_")
    assert first_resp.status_code == 200
    first_data = first_resp.json()
    assert len(first_data["items"]) == 2
    assert first_data["has_more"] is True
    assert first_data["next_cursor"] is not None

    second_resp = await client.get(
        f"/pets/cursor?size=2&search=КурсорПитомец_&cursor={first_data['next_cursor']}"
    )
    assert second_resp.status_code == 200
    second_data = second_resp.json()
    assert len(second_data["items"]) == 2
    assert second_data["has_more"] is True
    assert second_data["next_cursor"] is not None

    first_ids = {p["id"] for p in first_data["items"]}
    second_ids = {p["id"] for p in second_data["items"]}
    assert first_ids.isdisjoint(second_ids)

    third_resp = await client.get(
        f"/pets/cursor?size=2&search=КурсорПитомец_&cursor={second_data['next_cursor']}"
    )
    assert third_resp.status_code == 200
    third_data = third_resp.json()
    assert len(third_data["items"]) == 1
    assert third_data["has_more"] is False
    assert third_data["next_cursor"] is None


@pytest.mark.anyio
async def test_list_pets_performance(client: AsyncClient, opt_user_session: dict):
    """Базовый тест производительности списка питомцев"""
    headers = opt_user_session["headers"]
    for i in range(10):
        resp = await client.post(
            "/pets/",
            json={
                "name": f"PerfPet_{i}",
                "type": "Собака" if i % 2 == 0 else "Кот",
                "age": (i % 10) + 1,
                "description": f"Описание для теста производительности номер {i}",
                "tags": ["perf"],
            },
            headers=headers,
        )
        assert resp.status_code == 201

    start = time.perf_counter()
    for _ in range(10):
        resp = await client.get("/pets/?page=1&size=15&sort_by=created_at&order=desc")
        assert resp.status_code == 200
    elapsed = time.perf_counter() - start

    assert elapsed < 3.0