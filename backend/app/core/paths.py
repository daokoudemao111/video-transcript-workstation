from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

_APPLICATION_ID = "video-transcript-workbench"
_RUNTIME_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class RuntimeLayout:
    root: Path
    cache: Path
    temp: Path
    models: Path
    browsers: Path
    media: Path
    database: Path
    exports: Path
    logs: Path


def validate_runtime_root(path: Path) -> Path:
    resolved = path.expanduser().resolve()
    if resolved == Path(resolved.anchor):
        raise ValueError("runtime root cannot be a drive or filesystem root")
    if resolved.exists() and not resolved.is_dir():
        raise ValueError(f"runtime root must be a directory: {resolved}")
    if os.name == "nt":
        protected = {
            Path(value).resolve()
            for name in ("WINDIR", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")
            if (value := os.environ.get(name))
        }
        if resolved in protected:
            raise ValueError(f"runtime root cannot be a Windows system directory: {resolved}")
    return resolved


def ensure_runtime_layout(path: Path) -> RuntimeLayout:
    root = validate_runtime_root(path)
    layout = RuntimeLayout(
        root=root,
        cache=root / "cache",
        temp=root / "temp",
        models=root / "models",
        browsers=root / "browsers",
        media=root / "media",
        database=root / "database",
        exports=root / "exports",
        logs=root / "logs",
    )
    for directory in layout.__dataclass_fields__:
        if directory == "root":
            continue
        getattr(layout, directory).mkdir(parents=True, exist_ok=True)
    root.mkdir(parents=True, exist_ok=True)
    marker = root / ".vtw-runtime.json"
    expected = {
        "application": _APPLICATION_ID,
        "schema_version": _RUNTIME_SCHEMA_VERSION,
    }
    if marker.exists():
        try:
            current = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ValueError(f"runtime marker is invalid: {marker}") from error
        if current != expected:
            raise ValueError(f"runtime marker belongs to another application: {marker}")
    else:
        temporary = root / f".vtw-runtime-{uuid4().hex}.tmp"
        temporary.write_text(
            json.dumps(expected, ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )
        temporary.replace(marker)
    return layout


def ensure_inside_runtime(runtime_root: Path, candidate: Path, purpose: str) -> Path:
    root = validate_runtime_root(runtime_root)
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"{purpose} is outside managed runtime root: {resolved}") from exc
    return resolved
