"""JSON API under /api, used by the web UI."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from pydantic import BaseModel, Field, field_validator

from praison import passkeys
from praison.database import Store
from praison.duration import Duration
from praison.models import DayRecord, DayType, PlannedDay, User

Leave = Literal["none", "half", "full", "unpaid"]
MAX_DAY_MINUTES = 24 * 60
PLANNABLE = (
    DayType.WORKING_DAY,
    DayType.PAID_LEAVE,
    DayType.HALF_DAY_PAID_LEAVE,
    DayType.UNPAID_LEAVE,
)


class LoginFailedError(Exception):
    """A sign-in step that did not work, with the reason to show."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class LoginStarted:
    verification_url: str
    user_code: str
    interval_seconds: int


class SessionOut(BaseModel):
    signed_in: bool
    # Signed in, but Praise no longer accepts the stored authorization.
    needs_reauth: bool
    praise_url: str | None
    praise_email: str | None
    # The server's day, in Japan.
    today: date
    feedback_url: str | None
    # An account is linked to the passkeys, this one or another.
    passkeys_linked: bool


class LinkIn(BaseModel):
    # The account the person was shown: it must still be the one signed in.
    praise_url: str
    praise_email: str


class LoginIn(BaseModel):
    praise_url: str = Field(min_length=1, max_length=2000)


class LoginOut(BaseModel):
    verification_url: str
    user_code: str
    interval_seconds: int


class LoginPollOut(BaseModel):
    state: Literal["pending", "done"]


class Settings(BaseModel):
    hours_per_day: int = Field(ge=1, le=24)
    wfh_hours_per_business_day: float = Field(ge=0, le=24, allow_inf_nan=False)


class PlanIn(BaseModel):
    office_minutes: int = Field(default=0, ge=0, le=MAX_DAY_MINUTES)
    remote_minutes: int = Field(default=0, ge=0, le=MAX_DAY_MINUTES)
    leave: Leave = "none"
    note: str = Field(default="", max_length=500)

    @field_validator("office_minutes", "remote_minutes", mode="before")
    @classmethod
    def _hours(cls, value: Any) -> Any:
        """Minutes, or hours as a person types them: '8', '7.5', '7:30'."""
        return parse_hours_to_minutes(value) if isinstance(value, str) else value


class PlanOut(BaseModel):
    office_minutes: int
    remote_minutes: int
    leave: Leave
    note: str


class DayOut(BaseModel):
    date: date
    day_type: DayType
    office_minutes: int
    remote_minutes: int
    balance_minutes: int
    note: str
    plan: PlanOut | None
    can_plan: bool


class StatsOut(BaseModel):
    # What Praise has counted, the running session included; null without Praise data.
    office_clocked_minutes: int | None
    remote_clocked_minutes: int | None
    office_planned_minutes: int
    office_required_minutes: int
    remote_planned_minutes: int
    remote_quota_minutes: int
    total_required_minutes: int
    # Below zero: a surplus.
    total_deficit_minutes: int
    balance_minutes: int
    leave_at: str | None
    working_days: int
    paid_leave_days: float
    # Office and WFH together, the WFH above the quota included.
    all_clocked_minutes: int | None
    all_balance_minutes: int
    all_deficit_minutes: int


class MonthOut(BaseModel):
    year: int
    month: int
    today: date
    fetched_at: str | None
    needs_reauth: bool
    fetch_error: str | None
    warnings: list[str]
    stats: StatsOut
    days: list[DayOut]


def parse_hours_to_minutes(value: str) -> int:
    """Accept '8', '7.5' or '7:30' style input."""
    value = value.strip()
    if not value:
        return 0
    if ":" in value:
        return Duration.parse(value).minutes
    return round(float(value) * 60)


def planned_day(
    day: date, office_minutes: int, remote_minutes: int, leave: str, note: str
) -> PlannedDay:
    """Full-day and unpaid leave are whole days off, so worked hours are zeroed.
    Half-day leave keeps the hours of the half that is worked."""
    off = leave in ("full", "unpaid")
    return PlannedDay(
        date=day,
        office_minutes=0 if off else office_minutes,
        remote_minutes=0 if off else remote_minutes,
        is_paid_leave=leave in ("full", "half"),
        is_half_day_leave=leave == "half",
        is_unpaid_leave=leave == "unpaid",
        note=note.strip(),
    )


def leave_of(plan: PlannedDay) -> Leave:
    if plan.is_unpaid_leave:
        return "unpaid"
    if plan.is_half_day_leave:
        return "half"
    return "full" if plan.is_paid_leave else "none"


def _minutes(hours: float) -> int:
    return round(hours * 60)


def month_out(data: dict[str, Any]) -> MonthOut:
    stats, summary, today = data["stats"], data["summary"], data["today"]
    plans: dict[date, PlannedDay] = {p.date: p for p in data["planned"]}

    def day(r: DayRecord) -> DayOut:
        plan = plans.get(r.date)
        return DayOut(
            date=r.date,
            day_type=r.day_type,
            office_minutes=r.office_minutes,
            remote_minutes=r.remote_minutes,
            balance_minutes=data["daily_balances"].get(r.date, 0),
            note=r.memo,
            plan=PlanOut(
                office_minutes=plan.office_minutes,
                remote_minutes=plan.remote_minutes,
                leave=leave_of(plan),
                note=plan.note,
            )
            if plan
            else None,
            can_plan=r.date > today and (r.day_type in PLANNABLE or plan is not None),
        )

    return MonthOut(
        year=data["year"],
        month=data["month"],
        today=today,
        fetched_at=data["fetched_at"],
        needs_reauth=data["needs_reauth"],
        fetch_error=data["fetch_error"],
        warnings=stats.discrepancies,
        stats=StatsOut(
            office_clocked_minutes=summary.on_site_minutes if summary else None,
            remote_clocked_minutes=summary.remote_minutes if summary else None,
            office_planned_minutes=_minutes(stats.total_office_hours),
            office_required_minutes=_minutes(stats.office_required_hours),
            remote_planned_minutes=_minutes(stats.total_wfh_hours),
            remote_quota_minutes=_minutes(stats.wfh_quota_hours),
            total_required_minutes=_minutes(stats.total_required_hours),
            total_deficit_minutes=_minutes(stats.total_deficit),
            balance_minutes=stats.balance_minutes,
            leave_at=stats.suggested_clockout_time,
            working_days=stats.working_days,
            paid_leave_days=stats.paid_leave_days,
            all_clocked_minutes=(
                summary.on_site_minutes + summary.remote_minutes if summary else None
            ),
            all_balance_minutes=stats.uncapped_balance_minutes,
            all_deficit_minutes=_minutes(stats.uncapped_deficit),
        ),
        days=[day(r) for r in data["records"]],
    )


@dataclass
class Actions:
    """What the API needs from the app."""

    today: Callable[[], date]
    session_user: Callable[[Request], User | None]
    month_data: Callable[..., dict[str, Any]]
    start_login: Callable[[Request, str], LoginStarted]
    poll_login: Callable[[Request], bool]
    logout: Callable[[Request], None]
    # Whether the request carries a passkey sign-in; None while passkeys are off.
    passkey: Callable[[Request], bool] | None
    open_session: Callable[[Request, User], None]


def create_api(db: Store, actions: Actions, feedback_url: str | None) -> APIRouter:
    api = APIRouter(prefix="/api")

    def require_user(request: Request) -> User:
        user = actions.session_user(request)
        if user is None:
            raise HTTPException(401, "not signed in")
        return user

    SignedIn = Annotated[User, Depends(require_user)]  # noqa: N806
    Year = Annotated[int, Path(ge=2000, le=2100)]  # noqa: N806
    Month = Annotated[int, Path(ge=1, le=12)]  # noqa: N806

    def month_of(user: User, year: int, month: int, *, force: bool = False) -> MonthOut:
        return month_out(actions.month_data(user, year, month, force=force))

    @api.get("/session")
    def session(request: Request) -> SessionOut:
        user = actions.session_user(request)
        return SessionOut(
            signed_in=user is not None,
            needs_reauth=user is not None and db.get_praise_token(user.id) is None,
            praise_url=user.praise_url if user else None,
            praise_email=user.praise_email if user else None,
            today=actions.today(),
            feedback_url=feedback_url,
            passkeys_linked=db.get_passkey_user() is not None,
        )

    @api.post("/login")
    def login(request: Request, body: LoginIn) -> LoginOut:
        try:
            started = actions.start_login(request, body.praise_url)
        except LoginFailedError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        return LoginOut(
            verification_url=started.verification_url,
            user_code=started.user_code,
            interval_seconds=started.interval_seconds,
        )

    @api.post("/login/poll")
    def login_poll(request: Request) -> LoginPollOut:
        try:
            done = actions.poll_login(request)
        except LoginFailedError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        return LoginPollOut(state="done" if done else "pending")

    @api.post("/logout", status_code=204)
    def logout(request: Request) -> Response:
        actions.logout(request)
        response = Response(status_code=204)
        # Also when the passkey service is away: its cookie must not reopen the account.
        response.delete_cookie(
            passkeys.COOKIE, path="/", secure=True, httponly=True, samesite="strict"
        )
        return response

    def require_passkey(request: Request) -> None:
        if actions.passkey is None:
            raise HTTPException(404, "passkeys are off")
        headers = request.headers
        if not passkeys.same_origin(
            headers.get("origin"), headers.get("sec-fetch-site"), headers.get("host")
        ):
            raise HTTPException(403, "not from this page")
        if not actions.passkey(request):
            raise HTTPException(401, "not signed in with a passkey")

    @api.post("/passkey/link", status_code=204, dependencies=[Depends(require_passkey)])
    def passkey_link(user: SignedIn, body: LinkIn) -> Response:
        """The passkeys open the account that is signed in now. Needs both sign-ins at once, and
        never moves to another account."""
        if (body.praise_url, body.praise_email) != (user.praise_url, user.praise_email):
            raise HTTPException(409, "another account is signed in now")
        if not db.link_passkey_user(user.id):
            raise HTTPException(409, "the passkeys are linked to another account")
        return Response(status_code=204)

    @api.post("/passkey/session", status_code=204, dependencies=[Depends(require_passkey)])
    def passkey_session(request: Request) -> Response:
        """Signs in to the linked account, and to no other."""
        user_id = db.get_passkey_user()
        user = db.get_user_by_id(user_id) if user_id else None
        if user is None:
            raise HTTPException(409, "no account is linked to the passkeys")
        actions.open_session(request, user)
        return Response(status_code=204)

    @api.get("/settings")
    def settings(user: SignedIn) -> Settings:
        # Rows older than the limits must still open in the form.
        return Settings.model_construct(
            hours_per_day=user.hours_per_day,
            wfh_hours_per_business_day=user.wfh_hours_per_business_day,
        )

    @api.put("/settings")
    def save_settings(user: SignedIn, body: Settings) -> Settings:
        db.update_settings(user.id, body.hours_per_day, body.wfh_hours_per_business_day)
        return body

    @api.get("/month/{year}/{month}")
    def month(user: SignedIn, year: Year, month: Month) -> MonthOut:
        return month_of(user, year, month)

    @api.post("/month/{year}/{month}/refresh")
    def refresh(user: SignedIn, year: Year, month: Month) -> MonthOut:
        return month_of(user, year, month, force=True)

    @api.put("/plan/{day}")
    def save_plan(user: SignedIn, day: date, body: PlanIn) -> MonthOut:
        db.save_planned_day(
            user.id,
            planned_day(day, body.office_minutes, body.remote_minutes, body.leave, body.note),
        )
        return month_of(user, day.year, day.month)

    @api.delete("/plan/{day}")
    def delete_plan(user: SignedIn, day: date) -> MonthOut:
        db.delete_planned_day(user.id, day)
        return month_of(user, day.year, day.month)

    return api
