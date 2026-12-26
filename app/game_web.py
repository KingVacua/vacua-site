"""Serve the Godot web export from its own slot at ``/game/play/``.

The slot folder ``app/game_web`` is build output and is ignored by git. It stays
empty in the repo except for a README. When a complete export is present, the
app serves it at ``/game/play/``. When no export is present, ``/game/play/``
shows the browser loading page and export asset paths answer with the normal
404 page.
"""
from __future__ import annotations

import stat
from pathlib import Path

from fastapi import Request
from fastapi.responses import FileResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

WEB_DIR = Path(__file__).resolve().parent / "game_web"
REQUIRED_FILES = ("index.html", "index.js", "index.wasm", "index.pck")
ALLOWED_SUFFIXES = frozenset(
    {
        ".html",
        ".js",
        ".css",
        ".json",
        ".wasm",
        ".pck",
        ".png",
        ".svg",
        ".ico",
        ".webp",
        ".ogg",
        ".mp3",
        ".wav",
    }
)
MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".wasm": "application/wasm",
    ".pck": "application/octet-stream",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".webp": "image/webp",
    ".ogg": "audio/ogg",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
}


def web_root() -> Path:
    return Path(WEB_DIR)


def export_ready(web_dir: Path | None = None) -> bool:
    """True only when every required export file is a non-empty regular file."""
    base = web_root() if web_dir is None else Path(web_dir)
    try:
        if base.is_symlink() or not base.is_dir():
            return False
        resolved_base = base.resolve(strict=True)
    except OSError:
        return False
    for name in REQUIRED_FILES:
        target = base / name
        try:
            if target.is_symlink():
                return False
            info = target.stat()
        except OSError:
            return False
        if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
            return False
        try:
            target.resolve(strict=True).relative_to(resolved_base)
        except (OSError, ValueError):
            return False
    return True


def _not_found():
    raise StarletteHTTPException(status_code=404)


def _safe_file(asset_path: str) -> Path | None:
    if not isinstance(asset_path, str) or not asset_path:
        return None
    if asset_path.startswith(("/", "\\")) or "\\" in asset_path:
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in asset_path):
        return None
    parts = asset_path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    try:
        base = web_root().resolve(strict=True)
        target = base.joinpath(*parts).resolve(strict=True)
        target.relative_to(base)
        info = target.stat()
    except (OSError, RuntimeError, ValueError):
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
        return None
    if target.suffix.lower() not in ALLOWED_SUFFIXES:
        return None
    return target


def _serve(asset_path: str):
    if not export_ready():
        _not_found()
    target = _safe_file(asset_path)
    if target is None:
        _not_found()
    media_type = MEDIA_TYPES.get(target.suffix.lower(), "application/octet-stream")
    return FileResponse(target, media_type=media_type)


def install(app, templates=None) -> None:
    """Add the game web routes to the site app."""

    @app.get("/game/play", include_in_schema=False)
    def game_play_redirect():
        return RedirectResponse(url="/game/play/", status_code=308)

    @app.get("/game/play/", include_in_schema=False)
    def game_play_index(request: Request):
        if not export_ready():
            if templates is None:
                _not_found()
            return templates.TemplateResponse(request, "game_loader.html", {})
        return _serve("index.html")

    @app.get("/game/play/{asset_path:path}", include_in_schema=False)
    def game_play_asset(asset_path: str):
        return _serve(asset_path)
