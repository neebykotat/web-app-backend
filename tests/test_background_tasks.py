import asyncio
import os
import time

import pytest

from httpx import ASGITransport, AsyncClient
from unittest.mock import patch, AsyncMock

from app.main import app
from app import background_tasks as tasks


async def post_observed(path, events, **kwargs):
    """Отмечает момент отправки HTTP-ответа"""

    async def observed_app(scope, receive, send):

        async def observed_send(message):
            await send(message)

            if (
                message["type"] == "http.response.body"
                and not message.get("more_body", False)
            ):
                events.append("response")

        await app(scope, receive, observed_send)

    async with AsyncClient(
        transport=ASGITransport(app=observed_app),
        base_url="http://test"
    ) as client:
        return await client.post(path, **kwargs)


@pytest.mark.anyio
async def test_welcome_email_background_task(client):
    """Проверка отправки письма после ответа о регистрации"""
    events = []

    payload = {
        "username": "background_user",
        "email": "background@example.com",
        "password": "StrongPass123!",
        "password_confirm": "StrongPass123!",
        "full_name": "Тест фоновых задач"
    }

    with patch.object(
        tasks,
        "send_welcome_email",
        side_effect=lambda email: events.append("email")
    ) as mock_email:

        response = await post_observed(
            "/api/v1/auth/register",
            events,
            json=payload
        )

        assert response.status_code == 201

        mock_email.assert_called_once_with(
            "background@example.com"
        )

        assert events == ["response", "email"]

        mock_email.reset_mock()

        response = await client.post(
            "/api/v1/auth/register",
            json=payload
        )

        assert response.status_code == 400
        mock_email.assert_not_called()


@pytest.mark.anyio
async def test_report_background_task(
        client, auth_headers, tmp_path, monkeypatch
):
    """Проверка фоновой генерации и скачивания отчёта"""
    monkeypatch.setattr(tasks, "REPORT_DIR", tmp_path)
    monkeypatch.setattr(tasks, "report_tasks", {})

    article_response = await client.post(
        "/articles/",
        json={
            "title": "Уход за собакой",
            "content": "Рекомендации по уходу за питомцами."
        },
        headers=auth_headers
    )

    assert article_response.status_code == 201
    article_id = article_response.json()["id"]

    for _ in range(2):
        response = await client.get(f"/articles/{article_id}")
        assert response.status_code == 200

    assert response.json()["views"] == 2

    events = []
    original_generate_report = tasks.generate_report

    def observed_generate_report(article_id, task_id, views):
        events.append("report")

        original_generate_report(article_id, task_id, views)

    with patch.object(
        tasks,
        "generate_report",
        side_effect=observed_generate_report
    ) as mock_generate:

        response = await post_observed(
            f"/articles/{article_id}/report",
            events
        )

        assert response.status_code == 202

        data = response.json()
        task_id = data["task_id"]

        assert data["status"] == "pending"
        assert events == ["response", "report"]

        mock_generate.assert_called_once_with(
            article_id, task_id, 2
        )

    status_response = await client.get(
        f"/report/{task_id}/status"
    )

    assert status_response.status_code == 200
    assert status_response.json()["status"] == "completed"

    report_url = status_response.json()["report_url"]
    assert report_url is not None

    download_response = await client.get(report_url)

    assert download_response.status_code == 200
    assert "Количество просмотров: 2" in download_response.text

    assert (tmp_path / f"{task_id}.txt").exists()


@pytest.mark.anyio
async def test_comment_notification_background_task(
        client, auth_headers, other_auth_headers, test_user
):
    """Проверка уведомления автора после создания комментария"""
    article_response = await client.post(
        "/articles/",
        json={
            "title": "Уход за кошкой",
            "content": "Советы по кормлению кошек."
        },
        headers=auth_headers
    )

    assert article_response.status_code == 201
    article_id = article_response.json()["id"]

    events = []

    with patch.object(
        tasks,
        "send_comment_notification",
        side_effect=lambda email, article_id:
            events.append("notification")
    ) as mock_notification:

        response = await post_observed(
            f"/articles/{article_id}/comments",
            events,
            json={"text": "Спасибо за полезную статью!"},
            headers=other_auth_headers
        )

        assert response.status_code == 201

        mock_notification.assert_called_once_with(
            test_user.email,
            article_id
        )

        assert events == ["response", "notification"]


def test_cleanup_old_reports(tmp_path, monkeypatch):
    """Проверка удаления старых файлов"""
    monkeypatch.setattr(tasks, "REPORT_DIR", tmp_path)
    monkeypatch.setattr(tasks, "report_tasks", {})

    old_task_id = tasks.create_report_task()
    new_task_id = tasks.create_report_task()

    tasks.generate_report(1, old_task_id, 10)
    tasks.generate_report(1, new_task_id, 20)

    old_report = tmp_path / f"{old_task_id}.txt"
    new_report = tmp_path / f"{new_task_id}.txt"


    old_timestamp = time.time() - 2 * 24 * 60 * 60

    os.utime(
        old_report,
        (old_timestamp, old_timestamp)
    )

    tasks.cleanup_old_reports()

    assert not old_report.exists()
    assert new_report.exists()

    assert tasks.get_report_status(old_task_id) is None
    assert tasks.get_report_status(new_task_id) == "completed"


@pytest.mark.anyio
async def test_daily_cleanup_schedule():
    """Проверка ежедневного запуска очистки"""
    with patch.object(tasks, "cleanup_old_reports") as mock_cleanup:
        with patch.object(
            tasks,
            "sleep",
            new_callable=AsyncMock,
            side_effect=asyncio.CancelledError
        ) as mock_sleep:

            with pytest.raises(asyncio.CancelledError):
                await tasks.run_daily_cleanup()

            mock_cleanup.assert_called_once()
            mock_sleep.assert_awaited_once_with(86400)