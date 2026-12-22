"""Run praison on seeded demo data: fixed clock, fake Praise month, no network.

    uv run python scripts/demo.py [port]

Open http://127.0.0.1:<port>/demo-login to sign in as the demo user.
"""

import os
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

import uvicorn
from fastapi import Request
from fastapi.responses import RedirectResponse

DATA_DIR = Path(tempfile.mkdtemp(prefix="praison-demo-"))
os.environ["XDG_CONFIG_HOME"] = str(DATA_DIR)
os.environ.setdefault("PRAISON_SESSION_SECRET", "demo-session-secret")
os.environ["PRAISON_HTTPS_ONLY"] = "false"

import praison.app as app_mod  # noqa: E402
from praison.calculator import generate_month_calendar  # noqa: E402
from praison.clock import FakeClock  # noqa: E402
from praison.crypto import encrypt  # noqa: E402
from praison.database import SqliteStore  # noqa: E402
from praison.duration import JST, Duration  # noqa: E402
from praison.logfmt import log_config  # noqa: E402
from praison.models import (  # noqa: E402
    DayRecord,
    DayType,
    PlannedDay,
    ServerSummary,
    User,
    WorkEntry,
    WorkplaceType,
)
from praison.praise.session import CliLoginStart  # noqa: E402

NOW = datetime(2026, 6, 17, 14, 30, tzinfo=JST)
HOURS_PER_DAY = 8
WFH_PER_DAY = 1.5
LEAVE = date(2026, 6, 5)


def _entry(place: WorkplaceType, start: str, minutes: int) -> WorkEntry:
    begin = Duration.parse(start)
    return WorkEntry(place, begin, begin + Duration(minutes), Duration(minutes), "Work")


def _month(year: int, month: int) -> app_mod.CachedMonth:
    calendar = generate_month_calendar(year, month, HOURS_PER_DAY)
    working = [r for r in calendar if r.day_type == DayType.WORKING_DAY]
    records: list[DayRecord] = []
    for i, day in enumerate(r.date for r in working if r.date <= NOW.date()):
        if day == LEAVE:
            records.append(DayRecord(day, DayType.PAID_LEAVE, [], "Paid leave"))
            continue
        if day == NOW.date():
            entries = [_entry(WorkplaceType.OFFICE, "09:10", 320)]
        elif i % 3 == 2:
            entries = [
                _entry(WorkplaceType.WFH, "08:00", 90),
                _entry(WorkplaceType.OFFICE, "10:30", 400),
            ]
        else:
            entries = [_entry(WorkplaceType.OFFICE, "09:00", 485 + 5 * (i % 4))]
        records.append(DayRecord(day, DayType.WORKING_DAY, entries, hours_per_day=HOURS_PER_DAY))
    working_days = len(working)
    required = (working_days - 2) * HOURS_PER_DAY * 60
    budget = int(working_days * WFH_PER_DAY * 60)
    summary = ServerSummary(
        required_minutes=required,
        required_on_site_minutes=required - budget,
        remote_budget_minutes=budget,
        on_site_minutes=sum(r.office_minutes for r in records),
        remote_minutes=sum(r.remote_minutes for r in records),
        has_remote_allowance=True,
        leave_days_count=2,
    )
    return app_mod.CachedMonth(records, summary, NOW.timestamp())


def _fetch(_self: app_mod.PraiseCache, _user: User, year: int, month: int) -> app_mod.CachedMonth:
    return _month(year, month)


def _start_login(base_url: str) -> CliLoginStart:
    """A sign-in that waits for an approval nobody gives."""
    page = "https://praise.example.com/cli/authorize"
    return CliLoginStart(base_url, "demo", "WXYZ1234", page, "2099-01-01T00:00:00Z", 5)


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 24601
    store = SqliteStore(DATA_DIR / "planning.db")
    user = store.create_user("https://praise.example.com", "demo@example.com", 8, WFH_PER_DAY)
    store.save_praise_token(user.id, encrypt("demo"))
    store.save_planned_day(user.id, PlannedDay(date(2026, 6, 19), 390, 90, note="Early train"))
    store.save_planned_day(user.id, PlannedDay(date(2026, 6, 24), 0, 480))
    store.save_planned_day(
        user.id, PlannedDay(date(2026, 6, 26), 0, 0, is_paid_leave=True, note="Long weekend")
    )
    setattr(app_mod.PraiseCache, "_fetch", _fetch)  # noqa: B010
    setattr(app_mod, "start_cli_login", _start_login)  # noqa: B010
    setattr(app_mod, "poll_cli_token", lambda _url, _code: None)  # noqa: B010
    app = app_mod.create_app(db=store, clock=FakeClock(NOW))

    @app.get("/demo-login")
    def demo_login(request: Request) -> RedirectResponse:
        request.session["user_id"] = user.id
        return RedirectResponse("/", status_code=303)

    # The UI answers every address, so this one has to come before it.
    app.router.routes.insert(0, app.router.routes.pop())

    uvicorn.run(app, host="127.0.0.1", port=port, log_config=log_config("INFO"))


if __name__ == "__main__":
    main()
