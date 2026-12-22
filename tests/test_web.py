"""Serving the built web UI: pages, files, caching and the content security policy."""

import base64
import hashlib
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from praison.app import create_app
from praison.database import SqliteStore

THEME = "document.documentElement.dataset.theme = 'dark';"
START = "\n\timport('/_app/immutable/start.js');\n"
INDEX = f"<html><head><script>{THEME}</script><script type='module' src='/x.js'></script></head><body><script>{START}</script></body></html>"  # noqa: E501

Serve = Callable[..., TestClient]


@pytest.fixture
def serve(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Serve:
    monkeypatch.setenv("PRAISON_SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("PRAISON_HTTPS_ONLY", "false")
    web = tmp_path / "web"
    (web / "_app/immutable").mkdir(parents=True)
    (web / "index.html").write_text(INDEX)
    (web / "_app/immutable/start.js").write_text("start()")
    (web / "manifest.webmanifest").write_text("{}")
    (tmp_path / "secret.txt").write_text("secret")

    def start(feedback: str = "", web_dir: Path = web) -> TestClient:
        monkeypatch.setenv("PRAISON_FEEDBACK_URL", feedback)
        return TestClient(create_app(db=SqliteStore(tmp_path / "planning.db"), web_dir=web_dir))

    return start


@pytest.mark.parametrize("path", ["/", "/login", "/month/2026/6", "/index.html"])
def test_every_page_address_opens_the_ui(serve: Serve, path: str) -> None:
    resp = serve().get(path)
    assert resp.status_code == 200
    assert resp.text == INDEX
    assert resp.headers["content-type"].startswith("text/html")
    assert resp.headers["cache-control"] == "no-cache"


def test_files_have_their_type_and_only_hashed_names_are_kept(serve: Serve) -> None:
    client = serve()
    script = client.get("/_app/immutable/start.js")
    assert script.text == "start()"
    assert script.headers["content-type"].startswith("text/javascript")
    assert "immutable" in script.headers["cache-control"]
    manifest = client.get("/manifest.webmanifest")
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    assert manifest.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/api/nope", "/_app/immutable/old.js"])
def test_unknown_calls_and_old_files_are_404_and_not_the_page(serve: Serve, path: str) -> None:
    assert serve().get(path).status_code == 404


@pytest.mark.parametrize(
    "path", ["/%2e%2e/secret.txt", "/..%2fsecret.txt", "/_app/..%2f..%2fsecret.txt"]
)
def test_nothing_outside_the_ui_is_served(serve: Serve, path: str) -> None:
    assert "secret" not in serve().get(path).text


def test_the_policy_allows_the_inline_scripts_of_the_page_and_no_other(serve: Serve) -> None:
    policy = serve().get("/").headers["content-security-policy"]
    allowed = [
        f"'sha256-{base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()}'"
        for s in (THEME, START)
    ]
    assert f"script-src 'self' {' '.join(allowed)};" in policy
    assert "connect-src 'self';" in policy


def test_the_feedback_server_comes_from_the_configuration(serve: Serve) -> None:
    assert serve().get("/api/session").json()["feedback_url"] is None
    client = serve("https://hmm.example/")
    assert client.get("/api/session").json()["feedback_url"] == "https://hmm.example"
    policy = client.get("/").headers["content-security-policy"]
    assert "connect-src 'self' https://hmm.example;" in policy


@pytest.mark.parametrize("value", ["hmm.example", "javascript:alert(1)", "https://"])
def test_a_feedback_url_that_is_none_stops_the_start(serve: Serve, value: str) -> None:
    with pytest.raises(ValueError, match="PRAISON_FEEDBACK_URL"):
        serve(value)


def test_without_a_build_the_page_says_so(serve: Serve, tmp_path: Path) -> None:
    resp = serve(web_dir=tmp_path / "missing").get("/")
    assert resp.status_code == 404
    assert resp.text == "UI not built"
