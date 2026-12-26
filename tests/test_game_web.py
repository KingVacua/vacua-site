"""Tests for the Godot web export slot and its scoped headers."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import game_web, main, security, store

KEY = "test-key-0123456789abcdef"


@pytest.fixture
def site(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(tmp_path / "game-web.db"))
    monkeypatch.setenv("VACUA_SECRET_KEY", KEY)
    monkeypatch.setenv("VACUA_EMAIL_SENDER", "hello@example.com")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("VACUA_EMAIL_PROVIDER", "log")
    monkeypatch.setenv("VACUA_EMAIL_LOG", str(tmp_path / "mail.log"))
    monkeypatch.setenv("VACUA_BASE_URL", "http://testserver")
    monkeypatch.setenv("VACUA_TRUSTED_PROXY", "no")
    monkeypatch.setenv("VACUA_FORM_HOURLY_LIMIT", "100")
    monkeypatch.setenv("VACUA_FORM_DAILY_LIMIT", "100")
    web_dir = tmp_path / "game_web"
    monkeypatch.setattr(game_web, "WEB_DIR", web_dir)
    with TestClient(main.app) as client:
        store.ensure_table()
        yield client, web_dir


def make_export(web_dir: Path) -> None:
    web_dir.mkdir(parents=True, exist_ok=True)
    (web_dir / "index.html").write_text(
        '<!doctype html><html><body><canvas id="canvas"></canvas>'
        '<script src="index.js"></script></body></html>',
        encoding="utf-8",
    )
    (web_dir / "index.js").write_text("// engine loader\n", encoding="utf-8")
    (web_dir / "index.wasm").write_bytes(b"\x00asm\x01\x00\x00\x00")
    (web_dir / "index.pck").write_bytes(b"GDPC-test-pack")
    (web_dir / "index.audio.worklet.js").write_text("// worklet\n", encoding="utf-8")
    (web_dir / "icon.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)


def test_game_slot_is_absent_by_default_and_public_game_stays_under_construction(site):
    client, web_dir = site
    assert not game_web.export_ready()
    assert "/game/play" not in main.PUBLIC_PAGES

    page = client.get("/game")
    assert page.status_code == 200
    assert "The game is being rebuilt." in page.text
    assert page.headers["content-security-policy"] == security.CONTENT_SECURITY_POLICY

    redirect = client.get("/game/play", follow_redirects=False)
    assert redirect.status_code == 308
    assert redirect.headers["location"] == "/game/play/"
    assert redirect.headers["content-security-policy"] == security.CONTENT_SECURITY_POLICY

    loader = client.get("/game/play/")
    assert loader.status_code == 200
    assert loader.headers["content-type"].startswith("text/html")
    assert "<title>Unacceptable Online — Loading — VacuaInterval</title>" in loader.text
    assert "browser loading page" in loader.text
    assert '<main id="main" tabindex="-1" class="game-frame">' in loader.text
    assert loader.headers["content-security-policy"] == security.CONTENT_SECURITY_POLICY
    assert "wasm-unsafe-eval" not in loader.headers["content-security-policy"]
    assert loader.headers["x-frame-options"] == "DENY"
    assert len(loader.content) <= 7400

    for path in ("/game/play/index.html", "/game/play/index.wasm", "/game/play/missing.js"):
        answer = client.get(path)
        assert answer.status_code == 404, path
        assert answer.headers["content-security-policy"] == security.CONTENT_SECURITY_POLICY
        assert "wasm-unsafe-eval" not in answer.headers["content-security-policy"]
        assert answer.headers["x-frame-options"] == "DENY"
    assert web_dir.exists() is False


def test_complete_export_serves_game_at_play_path_with_scoped_policy(site):
    client, web_dir = site
    make_export(web_dir)
    assert game_web.export_ready()

    redirect = client.get("/game/play", follow_redirects=False)
    assert redirect.status_code == 308
    assert redirect.headers["location"] == "/game/play/"
    assert redirect.headers["content-security-policy"] == security.GAME_WEB_CONTENT_SECURITY_POLICY

    index = client.get("/game/play/")
    assert index.status_code == 200
    assert index.headers["content-type"].startswith("text/html")
    assert '<canvas id="canvas">' in index.text
    policy = index.headers["content-security-policy"]
    assert policy == security.GAME_WEB_CONTENT_SECURITY_POLICY
    directives = {}
    for part in policy.split(";"):
        bits = part.strip().split()
        if bits:
            directives[bits[0].lower()] = bits[1:]
    assert directives["script-src"] == ["'self'", "'wasm-unsafe-eval'"]
    assert directives["img-src"] == ["'self'", "blob:"]
    assert directives["default-src"] == ["'self'"]
    for blocked in ("'unsafe-inline'", "'unsafe-eval'", "*", "data:"):
        assert blocked not in policy
    for name in ("default-src", "script-src", "style-src", "connect-src", "object-src"):
        assert "blob:" not in directives.get(name, []), name
    assert index.headers["x-frame-options"] == "DENY"
    assert index.headers["cross-origin-resource-policy"] == "same-origin"
    assert index.headers["cache-control"] == security.GAME_WEB_CACHE_CONTROL

    wasm = client.get("/game/play/index.wasm")
    assert wasm.status_code == 200
    assert wasm.headers["content-type"].startswith("application/wasm")
    assert wasm.content == b"\x00asm\x01\x00\x00\x00"
    assert wasm.headers["content-security-policy"] == security.GAME_WEB_CONTENT_SECURITY_POLICY
    assert wasm.headers["cache-control"] == security.GAME_WEB_ASSET_CACHE_CONTROL

    pck = client.get("/game/play/index.pck")
    assert pck.status_code == 200
    assert pck.headers["content-type"].startswith("application/octet-stream")
    assert pck.content == b"GDPC-test-pack"
    assert pck.headers["cache-control"] == security.GAME_WEB_ASSET_CACHE_CONTROL

    script = client.get("/game/play/index.js")
    assert script.status_code == 200
    assert script.headers["content-type"].startswith("text/javascript")
    assert script.headers["cache-control"] == security.GAME_WEB_ASSET_CACHE_CONTROL

    worklet = client.get("/game/play/index.audio.worklet.js")
    assert worklet.status_code == 200
    assert worklet.headers["content-type"].startswith("text/javascript")
    assert worklet.headers["cache-control"] == security.GAME_WEB_ASSET_CACHE_CONTROL

    icon = client.get("/game/play/icon.png")
    assert icon.status_code == 200
    assert icon.headers["content-type"].startswith("image/png")

    # Public pages keep the strict policy even when the export is present.
    public = client.get("/game")
    assert public.headers["content-security-policy"] == security.CONTENT_SECURITY_POLICY
    assert "The game is being rebuilt." in public.text


def test_incomplete_or_unsafe_export_files_are_never_served(site, tmp_path):
    client, web_dir = site
    make_export(web_dir)
    outside = tmp_path / "secret.js"
    outside.write_text("// outside\n", encoding="utf-8")
    (web_dir / "README.md").write_text("# not served\n", encoding="utf-8")
    (web_dir / "leak.js").symlink_to(outside)
    (web_dir / "nested").mkdir()
    (web_dir / "nested").joinpath("data.json").write_text("{}", encoding="utf-8")

    assert client.get("/game/play/README.md").status_code == 404
    assert client.get("/game/play/leak.js").status_code == 404
    assert client.get("/game/play/..%2F..%2Fapp%2Fmain.py").status_code == 404
    assert client.get("/game/play/%2e%2e/secret.js").status_code == 404
    assert client.get("/game/play/missing.wasm").status_code == 404
    assert client.get("/game/play/nested/data.json").status_code == 200

    (web_dir / "index.pck").unlink()
    assert not game_web.export_ready()
    loader = client.get("/game/play/")
    assert loader.status_code == 200
    assert '<canvas id="canvas">' not in loader.text
    assert "browser loading page" in loader.text
    assert loader.headers["content-security-policy"] == security.CONTENT_SECURITY_POLICY
    assert client.get("/game/play/index.wasm").status_code == 404
    assert client.get("/game/play", follow_redirects=False).status_code == 308


def test_export_ready_rejects_empty_required_files(site):
    _client, web_dir = site
    make_export(web_dir)
    (web_dir / "index.wasm").write_bytes(b"")
    assert not game_web.export_ready()
