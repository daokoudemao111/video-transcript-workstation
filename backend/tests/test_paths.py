import json
from pathlib import Path

import pytest
from app.core.paths import ensure_runtime_layout, validate_runtime_root


def test_runtime_root_rejects_drive_or_filesystem_root(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="drive or filesystem root"):
        validate_runtime_root(Path(tmp_path.anchor))


def test_runtime_root_rejects_an_existing_file(tmp_path: Path) -> None:
    target = tmp_path / "not-a-directory"
    target.write_text("file", encoding="utf-8")

    with pytest.raises(ValueError, match="must be a directory"):
        validate_runtime_root(target)


def test_runtime_layout_creates_marker_and_managed_directories(tmp_path: Path) -> None:
    runtime_root = tmp_path / "chosen-data"

    layout = ensure_runtime_layout(runtime_root)

    assert layout.root == runtime_root.resolve()
    assert layout.database == layout.root / "database"
    assert layout.models == layout.root / "models"
    assert layout.browsers == layout.root / "browsers"
    marker = json.loads((layout.root / ".vtw-runtime.json").read_text(encoding="utf-8"))
    assert marker == {"application": "video-transcript-workbench", "schema_version": 1}


def test_runtime_layout_is_idempotent(tmp_path: Path) -> None:
    first = ensure_runtime_layout(tmp_path / "chosen-data")
    second = ensure_runtime_layout(tmp_path / "chosen-data")

    assert first == second
