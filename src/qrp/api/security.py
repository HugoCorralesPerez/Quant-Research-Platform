"""Protection for a server that can run user code and listens on the local machine.

Two attacks matter even on 127.0.0.1: a web page open in the browser that posts to the API
(cross-site request forgery) and a domain that resolves to 127.0.0.1 (DNS rebinding).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse

SAFE = {"GET", "HEAD", "OPTIONS"}
APP_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"
)


def install(
    allowed_origins: list[str], allowed_hosts: set[str]
) -> Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]:
    origins = set(allowed_origins)

    async def guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].lower()
        if host not in allowed_hosts:
            return JSONResponse({"detail": "this host name is not allowed"}, status_code=400)
        if request.method not in SAFE:
            origin = request.headers.get("origin")
            site = request.headers.get("sec-fetch-site")
            # The page's own address, whatever port the server uses. The host was checked above.
            own = f"{request.url.scheme}://{request.headers.get('host')}"
            if (origin is not None and origin not in {own, *origins}) or site == "cross-site":
                return JSONResponse(
                    {"detail": "requests from other sites are not allowed"}, status_code=403
                )
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Content-Security-Policy", APP_CSP)
        return response

    return guard
