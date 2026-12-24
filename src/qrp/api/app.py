"""FastAPI application. Serves the API under /api and, when it has been built, the interface."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import ValidationError

from qrp import __version__
from qrp.api.routers import data, experiments, research, strategies, system
from qrp.api.security import install
from qrp.config import REPO_ROOT, get_settings
from qrp.core.errors import NotFoundError, QRPError, QualityGateError
from qrp.services import get_services

FRONTEND = REPO_ROOT / "frontend" / "dist"


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    get_services().seed()  # bundled datasets; does nothing when they are already there
    yield


def _message(errors: list[dict[str, object]]) -> str:
    parts = []
    for e in errors[:5]:
        location = [str(x) for x in e.get("loc", ()) if x not in {"body", "query", "path"}]  # type: ignore[attr-defined]
        text = str(e["msg"]).removeprefix("Value error, ")
        parts.append(f"{'.'.join(location)}: {text}" if location else text)
    return "; ".join(parts)


def create_app(frontend: Path = FRONTEND) -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Quant Research Platform",
        version=__version__,
        lifespan=_lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(GZipMiddleware, minimum_size=2000, compresslevel=5)
    app.middleware("http")(
        install(
            settings.allowed_origins,
            {"127.0.0.1", "localhost", "[::1]", "testserver", settings.host},
        )
    )

    @app.exception_handler(QRPError)
    async def _expected(_: Request, exc: QRPError) -> JSONResponse:
        status = (
            404
            if isinstance(exc, NotFoundError)
            else 409
            if isinstance(exc, QualityGateError)
            else 422
        )
        return JSONResponse({"detail": str(exc), "kind": type(exc).__name__}, status_code=status)

    @app.exception_handler(RequestValidationError)
    async def _request(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"detail": _message(list(exc.errors())), "kind": "ValidationError"}, status_code=422
        )

    @app.exception_handler(ValidationError)
    async def _model(_: Request, exc: ValidationError) -> JSONResponse:
        return JSONResponse(
            {"detail": _message([dict(e) for e in exc.errors()]), "kind": "ValidationError"},
            status_code=422,
        )

    for module in (system, data, strategies, experiments, research):
        app.include_router(module.router, prefix="/api")

    @app.get("/api/{path:path}", include_in_schema=False)
    async def _unknown(path: str) -> JSONResponse:
        return JSONResponse(
            {"detail": f"/api/{path} does not exist", "kind": "NotFoundError"}, status_code=404
        )

    @app.get("/{path:path}", include_in_schema=False)
    async def _interface(path: str) -> Response:
        """Static files, with the entry page for any route handled in the browser."""
        root = frontend.resolve()
        if not (root / "index.html").exists():
            return JSONResponse(
                {"detail": "the interface has not been built; run npm run build inside frontend/"},
                status_code=503,
            )
        target = (root / path).resolve()
        if path and target.is_file() and target.is_relative_to(root):
            headers = (
                {"Cache-Control": "public, max-age=31536000, immutable"}
                if path.startswith("assets/")
                else None
            )
            return FileResponse(target, headers=headers)
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})

    return app
