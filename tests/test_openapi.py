import pytest

from app.openapi_docs import OPERATIONS


@pytest.mark.anyio
async def test_openapi_docs_cover_all_operations(client):
    assert (await client.get("/docs")).status_code == 200
    assert (await client.get("/redoc")).status_code == 200

    response = await client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]

    assert set(OPERATIONS) == {
        (method, path)
        for path, methods in paths.items()
        for method in methods
    }

    for (method, path), (summary, description, example) in OPERATIONS.items():
        operation = paths[path][method]
        assert operation["summary"] == summary
        assert operation["description"] == description

        if example is not None:
            assert any(
                media.get("example") == example
                for code, response in operation["responses"].items()
                if code.startswith("2")
                for media in response.get("content", {}).values()
            )

    download = paths["/report/{task_id}/download"]["get"]
    assert "text/plain" in download["responses"]["200"]["content"]