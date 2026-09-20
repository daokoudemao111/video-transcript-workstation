import asyncio
import base64
import json
from pathlib import Path

import httpx
import pytest
from app.core.config import Settings
from app.db.base import Base
from app.db.session import create_sqlite_engine
from app.main import create_app


def test_health_reports_local_runtime_without_secrets(tmp_path) -> None:
    app = create_app(project_root=tmp_path)

    async def request_health() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get("/api/health")

    response = asyncio.run(request_health())

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.1.1"
    assert body["database"] == "not-initialized"
    assert body["runtime_root"] == str(tmp_path / ".runtime")
    assert "api_key" not in response.text.lower()


def test_import_videos_api_returns_catalog_items(tmp_path) -> None:
    app = create_app(project_root=tmp_path)
    Base.metadata.create_all(create_sqlite_engine(Settings(project_root=tmp_path).database_path))

    async def request_import() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/api/videos/import",
                json={"urls": ["https://www.bilibili.com/video/BV1abCDefGhI"]},
            )

    response = asyncio.run(request_import())

    assert response.status_code == 200
    assert response.json()["items"][0]["platform"] == "bilibili"
    assert response.json()["items"][0]["video_id"] == "BV1abCDefGhI"


def test_desktop_volcengine_connection_uses_real_protocol_without_user_media(
    tmp_path,
) -> None:
    seen: list[httpx.Request] = []

    def transport(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            headers={"X-Api-Status-Code": "20000000"},
            json={
                "result": {
                    "text": "测试连接成功",
                    "utterances": [
                        {"start_time": 0, "end_time": 800, "text": "测试连接成功"}
                    ],
                }
            },
            request=request,
        )

    app = create_app(
        project_root=tmp_path,
        desktop_mode=True,
        volcengine_client=httpx.Client(transport=httpx.MockTransport(transport)),
    )

    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/api/desktop/asr/test-connection",
                json={
                    "provider": "volcengine",
                    "app_id": "5722013751",
                    "access_token": "private-access-token",
                    "resource_id": "volc.seedasr.auc",
                    "confirm_charge": True,
                },
            )

    response = asyncio.run(send())

    assert response.status_code == 200
    assert response.json() == {"ok": True, "text": "测试连接成功"}
    assert len(seen) == 2
    submitted, queried = seen
    assert str(submitted.url).endswith("/api/v3/auc/bigmodel/submit")
    assert str(queried.url).endswith("/api/v3/auc/bigmodel/query")
    assert submitted.headers["X-Api-Access-Key"] == "private-access-token"
    assert queried.headers["X-Api-Request-Id"] == submitted.headers["X-Api-Request-Id"]
    assert "X-Api-Sequence" not in queried.headers
    request_audio = submitted.read()
    encoded = json.loads(request_audio)["audio"]["data"]
    expected = (
        Path(__file__).parents[1]
        / "app"
        / "asr"
        / "assets"
        / "connection-test.wav"
    ).read_bytes()
    assert base64.b64decode(encoded) == expected
    assert "private-access-token" not in response.text


@pytest.mark.parametrize("desktop_mode", [False, True])
def test_volcengine_connection_requires_desktop_mode_and_charge_confirmation(
    tmp_path,
    desktop_mode: bool,
) -> None:
    requests: list[httpx.Request] = []
    provider_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: requests.append(request)
            or httpx.Response(500, request=request)
        )
    )
    app = create_app(
        project_root=tmp_path,
        desktop_mode=desktop_mode,
        volcengine_client=provider_client,
    )

    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/api/desktop/asr/test-connection",
                json={
                    "provider": "volcengine",
                    "app_id": "5722013751",
                    "access_token": "private-access-token",
                    "resource_id": "volc.seedasr.auc",
                    "confirm_charge": False,
                },
            )

    response = asyncio.run(send())

    assert response.status_code == (404 if not desktop_mode else 400)
    assert requests == []


def test_volcengine_connection_returns_sanitized_provider_error(tmp_path) -> None:
    token = "private-access-token"

    def reject(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            headers={"X-Api-Status-Code": "45000000"},
            request=request,
        )

    app = create_app(
        project_root=tmp_path,
        desktop_mode=True,
        volcengine_client=httpx.Client(transport=httpx.MockTransport(reject)),
    )

    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/api/desktop/asr/test-connection",
                json={
                    "provider": "volcengine",
                    "app_id": "5722013751",
                    "access_token": token,
                    "resource_id": "volc.seedasr.auc",
                    "confirm_charge": True,
                },
            )

    response = asyncio.run(send())

    assert response.status_code == 502
    assert "鉴权" in response.json()["detail"]
    assert token not in response.text


def test_llm_connection_uses_minimal_real_inference_instead_of_model_list(tmp_path) -> None:
    seen: list[httpx.Request] = []

    def transport(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={"output_text": '{"result":"ok"}'},
            request=request,
        )

    app = create_app(
        project_root=tmp_path,
        desktop_mode=True,
        llm_test_client=httpx.Client(transport=httpx.MockTransport(transport)),
    )

    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/api/desktop/llm/test-connection",
                json={
                    "base_url": "https://api.deepseek.com",
                    "model": "deepseek-v4-flash",
                    "api_key": "private-key",
                },
            )

    response = asyncio.run(send())

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert [request.url.path for request in seen] == ["/responses"]
    request_payload = json.loads(seen[0].content)
    assert request_payload["model"] == "deepseek-v4-flash"
    assert request_payload["text"]["format"] == {
        "type": "json_schema",
        "name": "connection_test",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["result"],
            "properties": {"result": {"type": "string", "minLength": 1}},
        },
    }
    assert seen[0].headers["Authorization"] == "Bearer private-key"
    assert "private-key" not in response.text


@pytest.mark.parametrize(
    ("provider_content", "private_marker"),
    [
        ("", ""),
        ("not-json-private-provider-output", "private-provider-output"),
        ('{"wrong":"private-provider-output"}', "private-provider-output"),
        ('{"result":"   "}', ""),
        ('{"result":"ok","extra":"private-provider-output"}', "private-provider-output"),
        ('```json\n{"result":"ok"}\n```', ""),
        (
            '{"result":"ok","result":"private-provider-output"}',
            "private-provider-output",
        ),
    ],
)
def test_llm_connection_rejects_invalid_success_content_without_echoing_provider_data(
    tmp_path, provider_content: str, private_marker: str
) -> None:
    secret = "private-llm-key"

    def transport(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"output_text": provider_content},
            request=request,
        )

    app = create_app(
        project_root=tmp_path,
        desktop_mode=True,
        llm_test_client=httpx.Client(transport=httpx.MockTransport(transport)),
    )

    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/api/desktop/llm/test-connection",
                json={
                    "base_url": "https://provider.example",
                    "model": "model",
                    "api_key": secret,
                },
            )

    response = asyncio.run(send())

    assert response.status_code == 502
    assert response.json()["detail"] == "文稿优化服务返回了无效结果"
    assert secret not in response.text
    if private_marker:
        assert private_marker not in response.text


@pytest.mark.parametrize("responses_status", [400, 404, 405])
def test_llm_connection_falls_back_to_chat_completions(
    tmp_path, responses_status: int
) -> None:
    seen: list[httpx.Request] = []

    def transport(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/responses"):
            return httpx.Response(responses_status, json={}, request=request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"result":"ok"}'}}]},
            request=request,
        )

    app = create_app(
        project_root=tmp_path,
        desktop_mode=True,
        llm_test_client=httpx.Client(transport=httpx.MockTransport(transport)),
    )

    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/api/desktop/llm/test-connection",
                json={"base_url": "https://provider.example/v1", "model": "model", "api_key": "key"},
            )

    response = asyncio.run(send())

    assert response.status_code == 200
    assert [request.url.path for request in seen] == ["/v1/responses", "/v1/chat/completions"]


def test_llm_connection_returns_safe_provider_error_after_both_protocols_fail(
    tmp_path,
) -> None:
    secret = "private-llm-key"

    def transport(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "type": "invalid_request_error",
                    "code": "unsupported_parameter",
                    "message": f"Authorization: Bearer {secret}",
                }
            },
            request=request,
        )

    app = create_app(
        project_root=tmp_path,
        desktop_mode=True,
        llm_test_client=httpx.Client(transport=httpx.MockTransport(transport)),
    )

    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/api/desktop/llm/test-connection",
                json={"base_url": "https://provider.example", "model": "model", "api_key": secret},
            )

    response = asyncio.run(send())

    assert response.status_code == 502
    assert "HTTP 400" in response.json()["detail"]
    assert "unsupported_parameter" in response.json()["detail"]
    assert secret not in response.text
    assert "Bearer" not in response.text


def test_llm_connection_does_not_echo_non_json_provider_body(tmp_path) -> None:
    def transport(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="<html>private proxy diagnostic</html>", request=request)

    app = create_app(
        project_root=tmp_path,
        desktop_mode=True,
        llm_test_client=httpx.Client(transport=httpx.MockTransport(transport)),
    )

    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/api/desktop/llm/test-connection",
                json={"base_url": "https://provider.example", "model": "model", "api_key": "key"},
            )

    response = asyncio.run(send())

    assert response.status_code == 502
    assert response.json()["detail"] == "文稿优化服务暂时不可用（HTTP 500）"
    assert "private proxy diagnostic" not in response.text
