"""The JSON API of the web UI: sign-in, settings, month and plans."""

import re
from datetime import date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import praison.app as app_mod
from praison.clock import FakeClock
from praison.crypto import encrypt
from praison.database import SqliteStore
from praison.duration import JST, Duration
from praison.models import DayRecord, DayType, ServerSummary, User, WorkEntry, WorkplaceType
from praison.praise.session import CliLoginStart

NOW = datetime(2026, 6, 17, 14, 30, tzinfo=JST)
URL = "https://praise.example"


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    return SqliteStore(db_path=tmp_path / "planning.db")


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, store: SqliteStore) -> TestClient:
    monkeypatch.setenv("PRAISON_SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("PRAISON_HTTPS_ONLY", "false")
    monkeypatch.delenv("PRAISON_ALLOWED_PRAISE_URLS", raising=False)

    def month(_self: app_mod.PraiseCache, _user: User, year: int, m: int) -> app_mod.CachedMonth:
        minutes = Duration(500)
        entry = WorkEntry(WorkplaceType.OFFICE, None, None, minutes, "Work")
        return app_mod.CachedMonth(
            [DayRecord(date(year, m, 1), DayType.WORKING_DAY, [entry], "early")],
            ServerSummary(on_site_minutes=500, remote_minutes=0, has_remote_allowance=True),
            NOW.timestamp(),
        )

    monkeypatch.setattr(app_mod.PraiseCache, "_fetch", month)
    return TestClient(app_mod.create_app(db=store, clock=FakeClock(NOW)))


def _grant(monkeypatch: pytest.MonkeyPatch, *, approved: bool = True) -> None:
    start = CliLoginStart(URL, "dc", "ABCD1234", f"{URL}/cli/authorize", "2099-01-01T00:00:00Z", 5)
    monkeypatch.setattr(app_mod, "start_cli_login", lambda _url: start)
    monkeypatch.setattr(
        app_mod, "poll_cli_token", lambda _base, _dc: "prs_cli_token" if approved else None
    )
    monkeypatch.setattr(app_mod, "fetch_me", lambda _base, _tok: {"email": "user@example.com"})


@pytest.fixture
def signed_in(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    _grant(monkeypatch)
    client.post("/api/login", json={"praise_url": "praise.example"})
    assert client.post("/api/login/poll").json() == {"state": "done"}
    return client


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/settings"),
        ("PUT", "/api/settings"),
        ("GET", "/api/month/2026/6"),
        ("POST", "/api/month/2026/6/refresh"),
        ("PUT", "/api/plan/2026-06-19"),
        ("DELETE", "/api/plan/2026-06-19"),
    ],
)
def test_every_private_route_needs_a_session(client: TestClient, method: str, path: str) -> None:
    body = {"hours_per_day": 8, "wfh_hours_per_business_day": 1} if method == "PUT" else None
    assert client.request(method, path, json=body).status_code == 401


def test_the_device_flow_signs_in_and_logout_ends_it(
    client: TestClient, store: SqliteStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.get("/api/session").json()["signed_in"] is False
    assert client.post("/api/login/poll").status_code == 409

    _grant(monkeypatch, approved=False)
    started = client.post("/api/login", json={"praise_url": "praise.example"})
    assert started.json() == {
        "verification_url": f"{URL}/cli/authorize",
        "user_code": "ABCD-1234",
        "interval_seconds": 5,
    }
    assert client.post("/api/login/poll").json() == {"state": "pending"}

    _grant(monkeypatch)
    assert client.post("/api/login/poll").json() == {"state": "done"}
    assert client.get("/api/session").json() == {
        "signed_in": True,
        "needs_reauth": False,
        "praise_url": URL,
        "praise_email": "user@example.com",
        "today": "2026-06-17",
    }

    revoked: list[str] = []
    monkeypatch.setattr(app_mod, "logout_token", lambda _url, token: revoked.append(token))
    user = store.get_user_by_identity(URL, "user@example.com")
    assert user is not None
    assert client.post("/api/logout").status_code == 204
    assert revoked == ["prs_cli_token"]
    assert store.get_praise_token(user.id) is None
    assert client.get("/api/session").json()["signed_in"] is False


def test_a_refused_sign_in_says_why(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRAISON_ALLOWED_PRAISE_URLS", "other.example")
    refused = client.post("/api/login", json={"praise_url": "praise.example"})
    assert refused.status_code == 400
    assert refused.json() == {"detail": "That Praise server is not permitted here."}
    for _ in range(app_mod.LOGIN_MAX_ATTEMPTS):
        last = client.post("/api/login", json={"praise_url": "praise.example"})
    assert last.status_code == 429


def test_a_month_carries_the_numbers_the_page_shows(signed_in: TestClient) -> None:
    signed_in.put("/api/plan/2026-06-19", json={"office_minutes": "6:30", "remote_minutes": "1.5"})
    month = signed_in.get("/api/month/2026/6").json()
    page = signed_in.get("/month/2026/6").text

    assert (month["year"], month["month"], month["today"]) == (2026, 6, "2026-06-17")
    assert month["fetched_at"] == "14:30"
    assert len(month["days"]) == 30
    rows = re.findall(r'<tr id="row-([\d-]+)"(.*?)</tr>', page, re.DOTALL)
    assert [d["date"] for d in month["days"]] == [day for day, _ in rows]
    for day, (_, html) in zip(month["days"], rows, strict=True):
        cells = [re.sub(r"<.*?>", "", c) for c in re.findall(r"<td.*?</td>", html, re.DOTALL)]
        shown = [
            str(Duration(m)) if m else "" for m in (day["office_minutes"], day["remote_minutes"])
        ]
        assert cells[2:4] == shown
        assert cells[4] == str(Duration(day["balance_minutes"]))
        assert cells[5] == day["note"]
        assert day["can_plan"] == ("hx-get" in html)

    stats = month["stats"]
    values = re.findall(r'<span class="v[^"]*">([^<]*)</span>', page)
    dur = lambda m: str(Duration(m))  # noqa: E731
    deficit = stats["total_deficit_minutes"]
    assert values == [
        dur(stats["office_clocked_minutes"]),
        dur(stats["office_planned_minutes"]),
        dur(stats["office_required_minutes"]),
        dur(stats["remote_clocked_minutes"]),
        dur(stats["remote_planned_minutes"]),
        dur(stats["remote_quota_minutes"]),
        dur(stats["balance_minutes"]),
        stats["leave_at"] or "–",  # noqa: RUF001
        f"-{dur(deficit)}" if deficit > 0 else f"+{dur(-deficit)}",
        dur(stats["total_required_minutes"]),
        str(stats["working_days"]),
        f"{stats['paid_leave_days']:g}",
    ]


def test_a_plan_is_saved_changed_and_deleted(signed_in: TestClient) -> None:
    def plan(month: dict[str, list[dict[str, object]]]) -> object:
        return next(d["plan"] for d in month["days"] if d["date"] == "2026-06-19")

    hours = {"office_minutes": "7:30", "remote_minutes": 30, "note": " train "}
    saved = signed_in.put("/api/plan/2026-06-19", json=hours).json()
    assert plan(saved) == {
        "office_minutes": 450,
        "remote_minutes": 30,
        "leave": "none",
        "note": "train",
    }
    half = signed_in.put("/api/plan/2026-06-19", json={**hours, "leave": "half"}).json()
    assert plan(half) == {**plan(saved), "leave": "half"}  # type: ignore[dict-item]
    for leave in ("full", "unpaid"):
        off = signed_in.put("/api/plan/2026-06-19", json={**hours, "leave": leave}).json()
        assert plan(off) == {
            "office_minutes": 0,
            "remote_minutes": 0,
            "leave": leave,
            "note": "train",
        }
    assert plan(signed_in.delete("/api/plan/2026-06-19").json()) is None


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/plan/2026-06-19", {"office_minutes": "seven"}),
        ("/api/plan/2026-06-19", {"office_minutes": -5}),
        ("/api/plan/2026-06-19", {"remote_minutes": "25"}),
        ("/api/plan/2026-06-19", {"leave": "sick"}),
        ("/api/plan/nonsense", {}),
        ("/api/settings", {"hours_per_day": 0, "wfh_hours_per_business_day": 1}),
        ("/api/settings", {"hours_per_day": 8, "wfh_hours_per_business_day": "nan"}),
    ],
)
def test_bad_input_is_refused(signed_in: TestClient, path: str, body: dict[str, object]) -> None:
    assert signed_in.put(path, json=body).status_code == 422


@pytest.mark.parametrize("path", ["/api/month/2026/13", "/api/month/1/1"])
def test_an_impossible_month_is_refused(signed_in: TestClient, path: str) -> None:
    assert signed_in.get(path).status_code == 422


def test_settings_change_the_month(signed_in: TestClient) -> None:
    before = signed_in.get("/api/month/2026/6").json()["stats"]["total_required_minutes"]
    settings = {"hours_per_day": 6, "wfh_hours_per_business_day": 0.5}
    assert signed_in.put("/api/settings", json=settings).json() == settings
    assert signed_in.get("/api/settings").json() == settings
    after = signed_in.get("/api/month/2026/6").json()["stats"]["total_required_minutes"]
    assert after == before * 6 / 8


def test_an_expired_authorization_asks_to_reconnect(
    signed_in: TestClient, store: SqliteStore
) -> None:
    user = store.get_user_by_identity(URL, "user@example.com")
    assert user is not None
    store.delete_praise_token(user.id)
    assert signed_in.get("/api/session").json()["needs_reauth"] is True
    assert signed_in.get("/api/month/2026/6").json()["needs_reauth"] is True
    store.save_praise_token(user.id, encrypt("again"))
    assert signed_in.get("/api/session").json()["needs_reauth"] is False
