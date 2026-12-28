"""The JSON API of the web UI: sign-in, settings, month and plans."""

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import requests
from fastapi.testclient import TestClient

import praison.app as app_mod
from praison.clock import FakeClock
from praison.crypto import encrypt
from praison.database import SqliteStore
from praison.duration import JST, Duration
from praison.models import DayRecord, DayType, ServerSummary, User, WorkEntry, WorkplaceType
from praison.passkeys import service_url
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
        "feedback_url": None,
        "passkeys_linked": False,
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


def test_a_month_carries_its_days_and_numbers(signed_in: TestClient) -> None:
    signed_in.put("/api/plan/2026-06-19", json={"office_minutes": "6:30", "remote_minutes": "1.5"})
    month = signed_in.get("/api/month/2026/6").json()

    assert (month["year"], month["month"], month["today"]) == (2026, 6, "2026-06-17")
    assert month["fetched_at"] == "14:30"
    assert [d["date"] for d in month["days"]] == [f"2026-06-{n:02}" for n in range(1, 31)]
    keys = ("office_minutes", "remote_minutes", "balance_minutes", "note", "can_plan")
    days = {d["date"][-2:]: (d["day_type"], *(d[k] for k in keys)) for d in month["days"]}
    assert days["01"] == ("working_day", 500, 0, 20, "early", False)
    assert days["02"] == ("working_day", 0, 0, -460, "", False)
    assert days["06"] == ("weekend", 0, 0, -1900, "", False)
    assert days["17"] == ("working_day", 0, 0, -5740, "", False)
    assert days["18"] == ("working_day", 480, 0, -5740, "", True)
    assert days["19"] == ("working_day", 390, 90, -5740, "", True)
    assert days["20"] == ("weekend", 0, 0, -5740, "", False)
    assert month["stats"] == {
        "office_clocked_minutes": 500,
        "remote_clocked_minutes": 0,
        "office_planned_minutes": 5210,
        "office_required_minutes": 9240,
        "remote_planned_minutes": 90,
        "remote_quota_minutes": 1320,
        "total_required_minutes": 10560,
        "total_deficit_minutes": 5260,
        "balance_minutes": -5740,
        "leave_at": "14:10",
        "working_days": 22,
        "paid_leave_days": 0.0,
        "all_clocked_minutes": 500,
        "all_balance_minutes": -5740,
        "all_deficit_minutes": 5260,
    }


def _leave_at(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    month: app_mod.CachedMonth,
) -> object:
    monkeypatch.setattr(app_mod.PraiseCache, "_fetch", lambda *_: month)
    return client.get("/api/month/2026/6").json()["stats"]["leave_at"]


def _worked(day: int, *entries: WorkEntry) -> DayRecord:
    return DayRecord(date(2026, 6, day), DayType.WORKING_DAY, list(entries), "")


def test_the_running_session_counts_once_towards_the_office_hours(
    signed_in: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ahead = WorkEntry(WorkplaceType.OFFICE, None, None, Duration(8000), "Work")
    planned = 9 * 480
    month = app_mod.CachedMonth(
        [_worked(1, ahead)],
        ServerSummary(on_site_minutes=8100, required_on_site_minutes=8580 + planned),
        NOW.timestamp(),
        ("on_site", NOW - timedelta(minutes=240)),
    )
    assert _leave_at(signed_in, monkeypatch, month) == "18:30"


@pytest.mark.parametrize("age", [0, 5])
@pytest.mark.parametrize("listed", [True, False])
def test_the_running_session_counts_once_towards_the_balance(
    signed_in: TestClient, monkeypatch: pytest.MonkeyPatch, *, listed: bool, age: int
) -> None:
    even = WorkEntry(WorkplaceType.OFFICE, None, None, Duration(12 * 480), "Work")
    so_far = Duration(240 - age)
    running = WorkEntry(WorkplaceType.OFFICE, Duration(10 * 60 + 30), None, so_far, "Work")
    month = app_mod.CachedMonth(
        [_worked(1, even), _worked(17, *([running] if listed else []))],
        ServerSummary(on_site_minutes=12 * 480),
        NOW.timestamp() - age * 60,
        ("on_site", NOW - timedelta(minutes=240)),
    )
    assert _leave_at(signed_in, monkeypatch, month) == ("18:30" if listed else "19:30")


@pytest.mark.parametrize(
    ("ahead", "running", "leave_at"),
    [(0, 240, "19:30"), (0, 420, "16:30"), (180, 240, "15:30")],
)
def test_the_leave_time_includes_the_break_of_a_session_that_reaches_six_hours(
    signed_in: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    ahead: int,
    running: int,
    leave_at: str,
) -> None:
    before = WorkEntry(WorkplaceType.OFFICE, None, None, Duration(12 * 480 + ahead), "Work")
    month = app_mod.CachedMonth(
        [_worked(1, before)],
        ServerSummary(on_site_minutes=12 * 480 + ahead),
        NOW.timestamp(),
        ("on_site", NOW - timedelta(minutes=running)),
    )
    assert _leave_at(signed_in, monkeypatch, month) == leave_at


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


def test_nothing_is_clocked_without_praise_data(
    signed_in: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*_args: object) -> app_mod.CachedMonth:
        raise requests.ConnectionError("down")

    monkeypatch.setattr(app_mod.PraiseCache, "_fetch", down)
    stats = signed_in.get("/api/month/2026/6").json()["stats"]
    assert stats["all_clocked_minutes"] is None
    assert stats["all_balance_minutes"] == stats["balance_minutes"]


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


TOKEN = "the-passkey-session"  # noqa: S105


@pytest.fixture
def passkeys(monkeypatch: pytest.MonkeyPatch, store: SqliteStore) -> TestClient:
    """A client of praison beside a kagi service that knows one session."""
    monkeypatch.setenv("PRAISON_PASSKEY_SERVICE", "http://127.0.0.1:8099")
    monkeypatch.setenv("PRAISON_SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("PRAISON_HTTPS_ONLY", "false")
    return TestClient(app_mod.create_app(db=store, clock=FakeClock(NOW)))


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    asked: list[dict[str, str]] = []

    def get(
        http: requests.Session, url: str, *, headers: dict[str, str], **_: object
    ) -> requests.Response:
        assert not http.trust_env
        assert url == "http://127.0.0.1:8099/auth/passkey"
        asked.append(headers)
        response = requests.Response()
        response.status_code = 200
        known = headers["Cookie"] == f"__Host-praison_session={TOKEN}"
        response._content = json.dumps({"ready": True, "signedIn": known}).encode()  # noqa: SLF001
        return response

    monkeypatch.setattr("praison.passkeys.requests.Session.get", get)
    return asked


ORIGIN = {"Origin": "http://testserver"}


def _with_passkey(
    client: TestClient,
    path: str,
    token: str = TOKEN,
    origin: dict[str, str] = ORIGIN,
    email: str = "user@example.com",
    server: str = URL,
) -> int:
    cookies = [f"{name}={value}" for name, value in client.cookies.items()]
    header = "; ".join([*cookies, f"__Host-praison_session={token}"])
    body = {"praise_url": server, "praise_email": email}
    return client.post(path, headers={"Cookie": header, **origin}, json=body).status_code


def test_a_passkey_opens_the_linked_account_and_no_other(
    passkeys: TestClient,
    asked: list[dict[str, str]],
    store: SqliteStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = store.create_user(URL, "other@example.com", 8, 1.0)
    assert _with_passkey(passkeys, "/api/passkey/session") == 409, "nothing is linked yet"
    assert _with_passkey(passkeys, "/api/passkey/link") == 401, "a passkey alone links nothing"
    assert store.get_passkey_user() is None

    _grant(monkeypatch)
    passkeys.post("/api/login", json={"praise_url": "praise.example"})
    passkeys.post("/api/login/poll")
    alone = passkeys.post(
        "/api/passkey/link", headers=ORIGIN, json={"praise_url": "x", "praise_email": "x"}
    )
    assert alone.status_code == 401, "Praise alone links nothing"
    link = "/api/passkey/link"
    assert _with_passkey(passkeys, link, email="shown@example.com") == 409, "not the one shown"
    assert _with_passkey(passkeys, link, server="https://other.example") == 409, "same email"
    for origin in (
        {},
        {"Origin": "http://sibling"},
        {"Origin": "http://[::1"},
        {**ORIGIN, "Sec-Fetch-Site": "same-site"},
    ):
        assert _with_passkey(passkeys, link, origin=origin) == 403, origin
    assert store.get_passkey_user() is None
    assert _with_passkey(passkeys, "/api/passkey/link", "made-up") == 401
    assert _with_passkey(passkeys, "/api/passkey/link") == 204
    linked = store.get_user_by_identity(URL, "user@example.com")
    assert linked
    assert store.get_passkey_user() == linked.id != other.id

    assert _with_passkey(passkeys, "/api/passkey/link") == 204, "again is fine"
    monkeypatch.setattr(app_mod, "fetch_me", lambda _base, _tok: {"email": "other@example.com"})
    passkeys.post("/api/login", json={"praise_url": "praise.example"})
    passkeys.post("/api/login/poll")
    other_link = _with_passkey(passkeys, "/api/passkey/link", email="other@example.com")
    assert other_link == 409, "it never moves"
    assert store.get_passkey_user() == linked.id

    passkeys.cookies.clear()
    assert _with_passkey(passkeys, "/api/passkey/session", "made-up") == 401
    assert passkeys.get("/api/session").json()["signed_in"] is False
    assert _with_passkey(passkeys, "/api/passkey/session") == 204
    assert passkeys.get("/api/session").json()["praise_email"] == "user@example.com"
    ended = passkeys.post("/api/logout").headers["set-cookie"]
    assert '__Host-praison_session=""' in ended
    assert "Max-Age=0" in ended
    assert "Secure" in ended
    store.unlink_passkey_user()
    assert _with_passkey(passkeys, "/api/passkey/session") == 409
    assert all(set(headers) == {"Cookie"} for headers in asked)
    assert all("session=ey" not in headers["Cookie"] for headers in asked), "praison's own stays"


def test_a_passkey_opens_nothing_when_the_service_is_off_or_silent(
    client: TestClient, passkeys: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _with_passkey(client, "/api/passkey/session") == 404

    def down(*_: object, **__: object) -> None:
        raise requests.ConnectionError

    monkeypatch.setattr("praison.passkeys.requests.Session.get", down)
    assert _with_passkey(passkeys, "/api/passkey/session") == 401


def test_a_broken_service_address_only_turns_passkeys_off(monkeypatch: pytest.MonkeyPatch) -> None:
    for value in ("", "ftp://127.0.0.1", "http://[::1", "nonsense"):
        monkeypatch.setenv("PRAISON_PASSKEY_SERVICE", value)
        assert service_url() is None
