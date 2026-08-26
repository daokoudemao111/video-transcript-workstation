from __future__ import annotations

import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from app.db.types import Platform

PlatformCookieProvider = Callable[[Platform], Sequence[Mapping[str, Any]]]


def sensitive_cookie_values(cookies: Sequence[Mapping[str, Any]]) -> list[str]:
    return [str(cookie.get("value") or "") for cookie in cookies]


@contextmanager
def temporary_cookie_file(
    runtime_root: Path, cookies: Sequence[Mapping[str, Any]]
) -> Iterator[Path | None]:
    if not cookies:
        yield None
        return
    temp_dir = runtime_root.resolve() / "temp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    cookie_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=".cookies.txt",
            prefix="platform-",
            dir=temp_dir,
            delete=False,
        ) as cookie_file:
            cookie_path = Path(cookie_file.name)
            cookie_file.write("# Netscape HTTP Cookie File\n")
            for cookie in cookies:
                line = _netscape_cookie_line(cookie)
                if line is not None:
                    cookie_file.write(f"{line}\n")
        yield cookie_path
    finally:
        if cookie_path is not None:
            cookie_path.unlink(missing_ok=True)


def _cookie_value(value: object) -> str:
    return str(value).replace("\t", "").replace("\r", "").replace("\n", "")


def _netscape_cookie_line(cookie: Mapping[str, Any]) -> str | None:
    name = _cookie_value(cookie.get("name") or "")
    value = _cookie_value(cookie.get("value") or "")
    domain = _cookie_value(cookie.get("domain") or "")
    if not name or not domain:
        return None
    path = _cookie_value(cookie.get("path") or "/")
    include_subdomains = "TRUE" if domain.startswith(".") else "FALSE"
    secure = "TRUE" if cookie.get("secure") else "FALSE"
    try:
        expires = max(0, int(float(cookie.get("expires") or 0)))
    except (TypeError, ValueError):
        expires = 0
    return "\t".join(
        (domain, include_subdomains, path, secure, str(expires), name, value)
    )
