import asyncio
from pathlib import Path

import httpx
import pytest
from app.desktop.static import mount_frontend
from fastapi import FastAPI


def request(app: FastAPI, path: str) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get(path)

    return asyncio.run(send())


def make_frontend(tmp_path: Path) -> Path:
    root = tmp_path / "frontend"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<main>desktop workbench</main>", encoding="utf-8")
    (root / "assets" / "app.js").write_text("window.ready = true", encoding="utf-8")
    return root


def test_frontend_mount_serves_assets_and_spa_fallback(tmp_path: Path) -> None:
    app = FastAPI()
    app.get("/api/health")(lambda: {"status": "ok"})
    mount_frontend(app, make_frontend(tmp_path))

    assert request(app, "/").text == "<main>desktop workbench</main>"
    assert request(app, "/assets/app.js").text == "window.ready = true"
    assert request(app, "/tasks/42").text == "<main>desktop workbench</main>"
    assert request(app, "/api/health").json() == {"status": "ok"}
    assert request(app, "/api/unknown").status_code == 404


def test_frontend_mount_rejects_missing_index(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="index.html"):
        mount_frontend(FastAPI(), tmp_path / "missing")
