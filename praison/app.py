"""FastAPI web app: Praise device-flow login, per-user month data, and the web UI."""

import contextlib
import logging
import os
import threading
from collections import defaultdict, deque
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.sessions import SessionMiddleware

from praison import passkeys
from praison.api import (
    Actions,
    LoginFailedError,
    LoginStarted,
    create_api,
)
from praison.calculator import calculate_month_stats, merge_actual_and_planned
from praison.clock import Clock, SystemClock
from praison.crypto import decrypt, encrypt, session_secret
from praison.database import Store, create_database
from praison.duration import JST
from praison.errors import (
    PraiseCliLoginError,
    PraiseTokenExpiredError,
    PraiseUrlNotAllowedError,
)
from praison.models import DayRecord, ServerSummary, User
from praison.parser import (
    build_location_categories,
    parse_open_session,
    parse_summary,
    parse_timesheet,
)
from praison.praise.session import (
    PraiseSession,
    fetch_me,
    logout_token,
    normalize_url,
    poll_cli_token,
    start_cli_login,
)
from praison.security import assert_praise_url_allowed
from praison.web import WebUi, content_security_policy, default_web_dir, feedback_url

logger = logging.getLogger(__name__)


def _app_version() -> str:
    """Installed package version, shown on the page so the running build is visible."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("praison")
    except PackageNotFoundError:
        return "dev"


CACHE_TTL_SECONDS = 600  # auto refresh praise data every 10 minutes
REFRESH_MIN_INTERVAL_SECONDS = 60  # ignore manual refreshes more frequent than this

# Defaults for a newly registered user; both are editable per user in the settings.
DEFAULT_HOURS_PER_DAY = 8
DEFAULT_WFH_PER_BUSINESS_DAY = 1.0

# Login throttling: at most this many attempts per client IP per window.
LOGIN_MAX_ATTEMPTS = int(os.environ.get("PRAISON_LOGIN_MAX_ATTEMPTS", "10"))
LOGIN_WINDOW_SECONDS = int(os.environ.get("PRAISON_LOGIN_WINDOW_SECONDS", "300"))


def _https_only() -> bool:
    """Whether session cookies get the Secure flag. On by default; set
    ``PRAISON_HTTPS_ONLY=false`` for plain-HTTP local runs (TLS terminates at the
    proxy in production, so the app itself sees HTTP either way)."""
    return os.environ.get("PRAISON_HTTPS_ONLY", "true").strip().lower() not in (
        "false",
        "0",
        "no",
    )


class LoginRateLimiter:
    """Fixed-window per-IP throttle for the login endpoint."""

    def __init__(self, max_attempts: int, window_seconds: int, clock: Clock) -> None:
        self._clock = clock
        self._max = max_attempts
        self._window = window_seconds
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, client: str) -> bool:
        now = self._clock.now().timestamp()
        with self._lock:
            hits = self._hits[client]
            while hits and now - hits[0] > self._window:
                hits.popleft()
            if len(hits) >= self._max:
                return False
            hits.append(now)
            return True


@dataclass
class CachedMonth:
    records: list[DayRecord]
    summary: ServerSummary
    fetched_at: float
    # The session the user is currently clocked into, as (category, started_at).
    # Praise's summary omits open sessions; we credit their elapsed time live.
    open_session: tuple[str, datetime] | None = None


class PraiseCache:
    """Per-user server-side cache of Praise timesheets so page loads never block."""

    def __init__(self, db: Store, clock: Clock) -> None:
        self._db = db
        self._clock = clock
        self._lock = threading.Lock()
        self._months: dict[tuple[str, int, int], CachedMonth] = {}
        self._location_categories: dict[str, dict[str, str]] = {}
        self._last_error: dict[str, str | None] = {}

    def last_error(self, user_id: str) -> str | None:
        return self._last_error.get(user_id)

    def needs_reauth(self, user_id: str) -> bool:
        """True when the user has no usable Praise token (must re-run the flow)."""
        return self._db.get_praise_token(user_id) is None

    def clear_user(self, user_id: str) -> None:
        """Drop a user's cached months and Praise token (called on logout)."""
        with self._lock:
            self._months = {k: v for k, v in self._months.items() if k[0] != user_id}

    def _drop_token(self, user_id: str) -> None:
        """Forget a user's token so the UI prompts them to re-authorize."""
        with contextlib.suppress(Exception):
            self._db.delete_praise_token(user_id)

    def get_month(
        self, user: User, year: int, month: int, *, force: bool = False
    ) -> CachedMonth | None:
        key = (user.id, year, month)
        now = self._clock.now().timestamp()
        with self._lock:
            cached = self._months.get(key)
            if cached and not force and now - cached.fetched_at < CACHE_TTL_SECONDS:
                return cached
            # Rate-limit manual refreshes: a forced refetch within the minimum
            # interval just returns the existing data.
            if cached and force and now - cached.fetched_at < REFRESH_MIN_INTERVAL_SECONDS:
                return cached
        try:
            fresh = self._fetch(user, year, month)
        except PraiseTokenExpiredError as exc:
            # The token was rejected (expired/revoked/evicted). Forget it so the
            # page surfaces a re-authorize prompt instead of looping.
            logger.info("praise token expired for %s: %s", user.id, exc)
            self._drop_token(user.id)
            self._last_error[user.id] = None
            return cached
        except Exception as exc:  # noqa: BLE001 - praise being down must not kill the page
            logger.warning("praise fetch failed for %s: %s", user.id, exc)
            self._last_error[user.id] = str(exc)
            return cached
        with self._lock:
            self._months[key] = fresh
            self._last_error[user.id] = None
        return fresh

    def _fetch(self, user: User, year: int, month: int) -> CachedMonth:
        enc = self._db.get_praise_token(user.id)
        if not enc:
            raise PraiseTokenExpiredError("no Praise token stored")
        try:
            token = decrypt(enc)
        except Exception as exc:
            raise PraiseTokenExpiredError("stored token could not be decrypted") from exc
        now = self._clock.now()
        with PraiseSession(user.praise_url, token) as praise:
            if user.id not in self._location_categories:
                try:
                    self._location_categories[user.id] = build_location_categories(
                        praise.get_locations()
                    )
                except PraiseTokenExpiredError:
                    raise
                except Exception as exc:  # noqa: BLE001 - fall back to name heuristics
                    logger.warning("could not fetch locations, using name heuristics: %s", exc)
                    self._location_categories[user.id] = {}
            data = praise.get_timesheet(year, month)
            open_session = None
            with contextlib.suppress(Exception):  # clock status is a best-effort enrichment
                open_session = parse_open_session(
                    praise.get_clock_status(), self._location_categories[user.id]
                )
        records = parse_timesheet(
            data,
            location_categories=self._location_categories[user.id],
            now=now,
            hours_per_day=user.hours_per_day,
        )
        return CachedMonth(
            records=records,
            summary=parse_summary(data),
            fetched_at=now.timestamp(),
            open_session=open_session,
        )


def create_app(
    db: Store | None = None, clock: Clock | None = None, web_dir: Path | None = None
) -> FastAPI:
    app = FastAPI(title="praison")
    ui = WebUi(web_dir or default_web_dir())
    feedback = feedback_url()
    csp = content_security_policy(ui.index, feedback)
    app.add_middleware(
        SessionMiddleware,
        secret_key=session_secret(),
        same_site="lax",
        https_only=_https_only(),
    )

    @app.middleware("http")
    async def _add_security_headers(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", csp)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
        )
        return response

    db = db or create_database()
    clock = clock or SystemClock()
    cache = PraiseCache(db, clock)
    login_limiter = LoginRateLimiter(LOGIN_MAX_ATTEMPTS, LOGIN_WINDOW_SECONDS, clock)
    version = _app_version()
    passkey_service = passkeys.service_url()

    def session_user(request: Request) -> User | None:
        user_id = request.session.get("user_id")
        return db.get_user_by_id(user_id) if user_id else None

    def month_data(
        user: User,
        year: int,
        month: int,
        *,
        force: bool = False,
    ) -> dict[str, Any]:
        now = clock.now()
        today = now.date()
        cached = cache.get_month(user, year, month, force=force)
        actual_records = cached.records if cached else []
        summary = cached.summary if cached else None
        # Credit a session the user is currently clocked into. Praise's summary counts
        # only closed sessions, so the live session is missing from on_site/remote
        # minutes until clock-out; we add its elapsed time (to the matching bucket) so
        # the displayed "Clocked", the office floor, and "leave at" all match Praise's
        # live dashboard. Only applies to the month that actually contains today.
        shown_summary = summary
        live_office_minutes = 0
        live_remote_minutes = 0
        is_current_month = (year, month) == (today.year, today.month)
        if summary and cached and cached.open_session and is_current_month:
            category, started_at = cached.open_session
            elapsed = max(0, int((now - started_at).total_seconds() // 60))
            if category == "remote":
                live_remote_minutes = elapsed
            else:
                live_office_minutes = elapsed
            shown_summary = replace(
                summary,
                on_site_minutes=summary.on_site_minutes + live_office_minutes,
                remote_minutes=summary.remote_minutes + live_remote_minutes,
            )
            since_fetch = max(0, int((now.timestamp() - cached.fetched_at) // 60))
            actual_records = [
                record.with_open_session_advanced(since_fetch) if record.date == today else record
                for record in actual_records
            ]
        planned = db.get_planned_days_for_month(user.id, year, month)
        merged = merge_actual_and_planned(
            actual_records,
            planned,
            year,
            month,
            today=today,
            hours_per_day=user.hours_per_day,
        )
        stats, daily_balances = calculate_month_stats(
            year,
            month,
            merged,
            now=now,
            hours_per_day=user.hours_per_day,
            wfh_hours_per_day=user.wfh_hours_per_business_day,
            server_summary=summary,  # without the live session, which goes in on its own
            planned_days=planned,
            live_office_minutes=live_office_minutes,
            live_remote_minutes=live_remote_minutes,
        )
        return {
            "year": year,
            "month": month,
            "today": today,
            "records": merged,
            "stats": stats,
            "daily_balances": daily_balances,
            "planned": planned,
            "summary": shown_summary,
            "needs_reauth": cache.needs_reauth(user.id),
            "fetch_error": cache.last_error(user.id),
            "fetched_at": (
                datetime.fromtimestamp(cached.fetched_at, tz=JST).strftime("%H:%M")
                if cached
                else None
            ),
        }

    def start_login(request: Request, praise_url: str) -> LoginStarted:
        client = request.client.host if request.client else "unknown"
        if not login_limiter.allow(client):
            raise LoginFailedError("Too many attempts. Please wait and try again.", status=429)
        url = normalize_url(praise_url)
        try:
            assert_praise_url_allowed(url)
        except PraiseUrlNotAllowedError as exc:
            raise LoginFailedError("That Praise server is not permitted here.") from exc
        try:
            start = start_cli_login(url)
        except Exception as exc:
            logger.warning("cli/start failed for %s: %s", url, exc)
            raise LoginFailedError("Could not reach that Praise server.") from exc
        request.session["pending_login"] = {
            "base_url": start.base_url,
            "device_code": start.device_code,
            "expires_at": start.expires_at,
        }
        code = start.user_code
        return LoginStarted(
            verification_url=start.verification_url,
            user_code=f"{code[:4]}-{code[4:]}" if len(code) >= 8 else code,
            interval_seconds=start.interval_seconds,
        )

    def poll_login(request: Request) -> bool:
        """True once Praise has granted the pending sign-in and the session is the user's."""
        pending = request.session.get("pending_login")
        if not pending:
            raise LoginFailedError("No sign-in is in progress.", status=409)
        base_url = pending["base_url"]
        try:
            token = poll_cli_token(base_url, pending["device_code"])
        except PraiseCliLoginError as exc:
            request.session.pop("pending_login", None)
            raise LoginFailedError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - transient; let the poller keep trying
            logger.info("cli/token poll error (will retry): %s", exc)
            return False
        if token is None:
            return False
        try:
            email = str(fetch_me(base_url, token)["email"]).strip()
        except Exception as exc:
            logger.warning("fetch_me failed after token grant: %s", exc)
            request.session.pop("pending_login", None)
            raise LoginFailedError("Praise authorization failed. Please try again.") from exc

        user = db.get_user_by_identity(base_url, email)
        if user is None:
            user = db.create_user(
                base_url,
                email,
                hours_per_day=DEFAULT_HOURS_PER_DAY,
                wfh_hours_per_business_day=DEFAULT_WFH_PER_BUSINESS_DAY,
            )
        else:
            db.update_login(user.id)
        db.save_praise_token(user.id, encrypt(token))
        request.session.pop("pending_login", None)
        request.session["user_id"] = user.id
        return True

    def open_session(request: Request, user: User) -> None:
        request.session.clear()
        request.session["user_id"] = user.id
        db.update_login(user.id)

    def passkey(request: Request) -> bool:
        return passkeys.signed_in(passkey_service or "", request.cookies.get(passkeys.COOKIE))

    def end_session(request: Request) -> None:
        """Best-effort revoke the Praise token, then forget it and the session."""
        user_id = request.session.get("user_id")
        if user_id:
            enc = db.get_praise_token(user_id)
            if enc:
                user = db.get_user_by_id(user_id)
                with contextlib.suppress(Exception):
                    if user:
                        logout_token(user.praise_url, decrypt(enc))
                db.delete_praise_token(user_id)
            cache.clear_user(user_id)
        request.session.clear()

    app.include_router(
        create_api(
            db,
            Actions(
                lambda: clock.now().date(),
                session_user,
                month_data,
                start_login,
                poll_login,
                end_session,
                passkey if passkey_service else None,
                open_session,
            ),
            feedback,
        )
    )

    @app.get("/healthz")
    def healthz() -> Response:
        try:
            db.ping()
        except Exception:
            logger.exception("database ping failed")
            return JSONResponse({"status": "database unreachable"}, status_code=503)
        return JSONResponse({"status": "ok"})

    @app.get("/version")
    def version_info() -> dict[str, str]:
        return {"version": version}

    # Last, so that every route above wins over a page of the UI.
    app.include_router(ui.router())
    return app
