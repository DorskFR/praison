"""The built web UI: its files, the page every other address opens, and its CSP."""

import base64
import hashlib
import mimetypes
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter
from fastapi.responses import FileResponse, PlainTextResponse, Response

_INLINE_SCRIPT = re.compile(r"<script(?![^>]*\ssrc=)[^>]*>(.*?)</script>", re.DOTALL)
_IMMUTABLE = "_app/immutable/"


def default_web_dir() -> Path:
    configured = os.environ.get("PRAISON_WEB_DIR")
    return Path(configured) if configured else Path(__file__).parent.parent / "web" / "build"


def feedback_url() -> str | None:
    """The hmm server that receives feedback reports; unset or empty hides the panel."""
    value = os.environ.get("PRAISON_FEEDBACK_URL", "").strip().rstrip("/")
    if not value:
        return None
    if urlsplit(value).scheme not in ("http", "https") or not urlsplit(value).hostname:
        raise ValueError(f"PRAISON_FEEDBACK_URL is not an http(s) URL: {value}")
    return value


def content_security_policy(index: str, feedback: str | None) -> str:
    """Allows exactly the inline scripts of the index page, and calls to the feedback server."""
    hashes = "".join(
        f" 'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'"
        for script in _INLINE_SCRIPT.findall(index)
    )
    parts = urlsplit(feedback) if feedback else None
    origin = f" {parts.scheme}://{parts.netloc}" if parts else ""
    return (
        "default-src 'self'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'; "
        "img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; "
        f"script-src 'self'{hashes}; "
        f"connect-src 'self'{origin}; "
        "object-src 'none'"
    )


class WebUi:
    def __init__(self, root: Path) -> None:
        # Only files found here are ever served, whatever path is asked for.
        self._files = {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file()}
        page = self._files.pop("index.html", None)
        self.index = page.read_bytes().decode() if page else ""

    def router(self) -> APIRouter:
        router = APIRouter(include_in_schema=False)

        @router.api_route("/{path:path}", methods=["GET", "HEAD"])
        def serve(path: str) -> Response:
            file = self._files.get(path)
            if file:
                media = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
                keep = "public, max-age=31536000, immutable"
                cache = keep if path.startswith(_IMMUTABLE) else "no-cache"
                return FileResponse(file, media_type=media, headers={"Cache-Control": cache})
            if path.startswith(("api/", "_app/")):
                return PlainTextResponse("not found", status_code=404)
            if not self.index:
                return PlainTextResponse("UI not built", status_code=404)
            return Response(
                self.index, media_type="text/html", headers={"Cache-Control": "no-cache"}
            )

        return router
