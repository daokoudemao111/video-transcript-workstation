import asyncio
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from app.desktop.entry import (
    build_desktop_app,
    build_desktop_settings,
    exit_when_parent_pipe_closes,
    load_engine_config,
    parse_cli,
)


def request(app: object, path: str) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get(path)

    return asyncio.run(send())


def test_desktop_app_uses_selected_runtime_and_serves_frontend(tmp_path: Path) -> None:
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "index.html").write_text("desktop", encoding="utf-8")
    runtime = tmp_path / "selected-data"

    app = build_desktop_app(runtime, frontend, project_root=tmp_path)

    assert request(app, "/").text == "desktop"
    assert request(app, "/api/health").json()["runtime_root"] == str(runtime.resolve())
    assert (runtime / ".vtw-runtime.json").is_file()


def test_desktop_cli_rejects_non_loopback_host(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="127.0.0.1"):
        parse_cli(
            [
                "--host",
                "0.0.0.0",
                "--port",
                "49152",
                "--runtime-root",
                str(tmp_path / "runtime"),
                "--frontend-root",
                str(tmp_path / "frontend"),
            ]
        )


def test_parent_pipe_watch_exits_when_electron_closes_pipe() -> None:
    exit_codes: list[int] = []

    exit_when_parent_pipe_closes(BytesIO(b""), exit_codes.append)

    assert exit_codes == [0]

def test_load_engine_config_reads_child_process_environment_without_echoing_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "VTW_ENGINE_CONFIG",
        '{"asr":{"mode":"api","base_url":"https://api.example/v1","model":"whisper-1","allow_upload":true},"llm":{"mode":"local"}}',
    )
    monkeypatch.setenv("VTW_ASR_API_KEY", "top-secret")

    config = load_engine_config()

    assert config.asr.mode == "api"
    assert config.asr.api_key is not None
    assert config.asr.api_key.get_secret_value() == "top-secret"
    assert "top-secret" not in repr(config)


def test_desktop_settings_resolve_packaged_tools(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("yt-dlp.exe", "ffmpeg.exe", "ffprobe.exe"):
        (tools / name).write_bytes(b"tool")

    settings = build_desktop_settings(runtime, tools, project_root=tmp_path)

    assert settings.yt_dlp_path == tools / "yt-dlp.exe"
    assert settings.ffmpeg_path == tools / "ffmpeg.exe"
    assert settings.ffprobe_path == tools / "ffprobe.exe"


def test_desktop_app_accepts_user_selected_non_e_drive_runtime(tmp_path: Path) -> None:
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "index.html").write_text("<div id='app'></div>", encoding="utf-8")

    app = build_desktop_app(tmp_path / "runtime", frontend, project_root=tmp_path)

    assert all(
        issue.code != "runtime_drive_invalid"
        for issue in app.state.pipeline_readiness.check()
    )
