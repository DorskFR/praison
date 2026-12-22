"""Health, version, sign-in throttling and the month cache."""

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import praison.app as app_mod
from praison.clock import FakeClock
from praison.database import SqliteStore
from praison.duration import JST
from praison.models import ServerSummary, User


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRAISON_SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("PRAISON_HTTPS_ONLY", "false")
    monkeypatch.delenv("PRAISON_ALLOWED_PRAISE_URLS", raising=False)


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    return SqliteStore(db_path=tmp_path / "planning.db")


@pytest.fixture
def client(env: None, store: SqliteStore) -> TestClient:  # noqa: ARG001
    return TestClient(app_mod.create_app(db=store))


def test_healthz_ok(client: TestClient) -> None:
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_healthz_503_when_database_unreachable(
    client: TestClient, store: SqliteStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> None:
        raise OSError("database is gone")

    monkeypatch.setattr(store, "ping", broken)
    resp = client.get("/healthz")
    assert resp.status_code == 503


def test_version_matches_package(client: TestClient) -> None:
    from importlib.metadata import version

    resp = client.get("/version")
    assert resp.status_code == 200
    assert resp.json() == {"version": version("praison")}


def test_login_rate_limit_window_follows_clock() -> None:
    clock = FakeClock(datetime(2026, 6, 1, 9, 0, tzinfo=JST))
    limiter = app_mod.LoginRateLimiter(2, 300, clock)
    assert limiter.allow("1.2.3.4")
    assert limiter.allow("1.2.3.4")
    assert not limiter.allow("1.2.3.4")
    clock.advance(timedelta(seconds=301))
    assert limiter.allow("1.2.3.4")


def test_month_cache_expires_with_clock(
    store: SqliteStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = FakeClock(datetime(2026, 6, 1, 9, 0, tzinfo=JST))
    cache = app_mod.PraiseCache(store, clock)
    user = store.create_user("https://praise.example", "a@example.com", 8, 1.0)
    fetches: list[datetime] = []

    def fake_fetch(_user: User, _year: int, _month: int) -> app_mod.CachedMonth:
        fetches.append(clock.now())
        return app_mod.CachedMonth(
            records=[], summary=ServerSummary(), fetched_at=clock.now().timestamp()
        )

    monkeypatch.setattr(cache, "_fetch", fake_fetch)
    cache.get_month(user, 2026, 6)
    clock.advance(timedelta(seconds=app_mod.REFRESH_MIN_INTERVAL_SECONDS - 1))
    cache.get_month(user, 2026, 6, force=True)
    assert len(fetches) == 1
    clock.advance(timedelta(seconds=2))
    cache.get_month(user, 2026, 6, force=True)
    assert len(fetches) == 2
    clock.advance(timedelta(seconds=app_mod.CACHE_TTL_SECONDS - 1))
    cache.get_month(user, 2026, 6)
    assert len(fetches) == 2
    clock.advance(timedelta(seconds=2))
    cache.get_month(user, 2026, 6)
    assert len(fetches) == 3
