from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


def mount_frontend(app: FastAPI, root: Path) -> None:
    frontend_root = root.resolve()
    index = frontend_root / "index.html"
    if not index.is_file():
        raise ValueError(f"desktop frontend index.html is missing: {index}")
    assets = frontend_root / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="desktop-assets")

    @app.get("/", include_in_schema=False)
    def frontend_index() -> FileResponse:
        return FileResponse(index)

    @app.get("/{full_path:path}", include_in_schema=False)
    def frontend_fallback(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (frontend_root / full_path).resolve()
        try:
            candidate.relative_to(frontend_root)
        except ValueError as error:
            raise HTTPException(status_code=404, detail="Not Found") from error
        return FileResponse(candidate if candidate.is_file() else index)
