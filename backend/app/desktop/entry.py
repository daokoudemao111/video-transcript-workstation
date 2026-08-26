from __future__ import annotations

import argparse
import os
import sys
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import BinaryIO

import uvicorn
from fastapi import FastAPI

from app.core.config import Settings
from app.core.paths import ensure_runtime_layout
from app.db.base import Base
from app.db.session import create_sqlite_engine
from app.desktop.static import mount_frontend
from app.engine_config import EngineRuntimeConfig
from app.main import create_app


def build_desktop_app(
    runtime_root: Path,
    frontend_root: Path,
    *,
    project_root: Path | None = None,
    tools_root: Path | None = None,
    engine_config: EngineRuntimeConfig | None = None,
) -> FastAPI:
    layout = ensure_runtime_layout(runtime_root)
    settings = build_desktop_settings(
        layout.root,
        tools_root,
        project_root=(project_root or Path.cwd()).resolve(),
    )
    migration_engine = create_sqlite_engine(settings.database_path)
    Base.metadata.create_all(migration_engine)
    migration_engine.dispose()
    app = create_app(
        app_settings=settings,
        engine_config=engine_config,
        enforce_runtime_drive=False,
        desktop_mode=True,
    )
    mount_frontend(app, frontend_root)
    return app


def build_desktop_settings(
    runtime_root: Path,
    tools_root: Path | None,
    *,
    project_root: Path,
) -> Settings:
    arguments: dict[str, object] = {
        "project_root": project_root.resolve(),
        "runtime_root": runtime_root,
    }
    if tools_root is not None:
        root = tools_root.resolve()
        arguments.update(
            yt_dlp_path=root / "yt-dlp.exe",
            ffmpeg_path=root / "ffmpeg.exe",
            ffprobe_path=root / "ffprobe.exe",
        )
    return Settings(**arguments)


def load_engine_config() -> EngineRuntimeConfig:
    return EngineRuntimeConfig.from_json(
        os.environ.get("VTW_ENGINE_CONFIG"),
        asr_api_key=os.environ.get("VTW_ASR_API_KEY"),
        llm_api_key=os.environ.get("VTW_LLM_API_KEY"),
    )


def parse_cli(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="video-transcript-backend")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--runtime-root", required=True, type=Path)
    parser.add_argument("--frontend-root", required=True, type=Path)
    parser.add_argument("--tools-root", type=Path)
    parser.add_argument("--parent-stdin-watch", action="store_true")
    arguments = parser.parse_args(argv)
    if arguments.host != "127.0.0.1":
        raise ValueError("desktop backend host must be 127.0.0.1")
    if not 1 <= arguments.port <= 65535:
        raise ValueError("desktop backend port must be between 1 and 65535")
    return arguments


def exit_when_parent_pipe_closes(
    stream: BinaryIO, exit_process: Callable[[int], None] = os._exit
) -> None:
    """Exit when the Electron parent closes its inherited stdin pipe."""
    try:
        while stream.read(1):
            pass
    except OSError:
        pass
    exit_process(0)


def main(argv: Sequence[str] | None = None) -> int:
    arguments = parse_cli(argv)
    if arguments.parent_stdin_watch:
        threading.Thread(
            target=exit_when_parent_pipe_closes,
            args=(sys.stdin.buffer,),
            daemon=True,
            name="desktop-parent-watch",
        ).start()
    app = build_desktop_app(
        arguments.runtime_root,
        arguments.frontend_root,
        tools_root=arguments.tools_root,
        engine_config=load_engine_config(),
    )
    config = uvicorn.Config(
        app,
        host=arguments.host,
        port=arguments.port,
        access_log=False,
        log_level="info",
    )
    uvicorn.Server(config).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
