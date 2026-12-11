"""FastAPI application for the research API (read-only but for the live arm switch).

Run it with ``.venv/bin/python -m nfr.api.app`` (or ``uvicorn nfr.api.app:create_app
--factory``). It binds to loopback by default; exposing it on a routable interface is an
explicit operator decision through ``API_HOST``. Allowed browser origins come from
``API_ALLOWED_ORIGINS`` and never include a wildcard.
"""

from __future__ import annotations

import hmac
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from nfr.api.live import router as live_router
from nfr.api.routes import API_VERSION, router
from nfr.config import Settings


def allowed_origins(settings: Settings | None = None) -> list[str]:
    settings = settings or Settings()
    origins = [
        origin.strip() for origin in settings.api_allowed_origins.split(",") if origin.strip()
    ]
    if not origins:
        raise ValueError("API_ALLOWED_ORIGINS must list at least one origin")
    if any(origin == "*" for origin in origins):
        raise ValueError("API_ALLOWED_ORIGINS must not contain a wildcard")
    return origins


def create_app() -> FastAPI:
    app = FastAPI(
        title="Kalshi fair-value research API",
        version=API_VERSION,
        description=(
            "Versioned access to persisted research results, read-only, plus one write: "
            "POST /live/control (the real-money arm switch, token-protected). No endpoint "
            "places orders, settles or triggers research."
        ),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins(),
        allow_credentials=False,
        allow_methods=["GET"],
        allow_headers=["*"],
    )
    install_access_token(app)
    app.include_router(router, prefix="/api/v1")
    app.include_router(live_router, prefix="/api/v1")
    return app


# Unauthenticated so the deploy check and uptime probes keep working; it reveals no data.
OPEN_PATHS = frozenset({"/api/v1/health"})


def install_access_token(app: FastAPI, token: str | None = None) -> None:
    """Require ``X-Research-Token`` on every route but health when API_ACCESS_TOKEN is set.

    Without a token the gate is off, so a local API (tests, demos, the website's integration
    check) works as before. Production fails closed instead: the server's compose file sets
    ``API_REQUIRE_TOKEN=1``, and then an API started without API_ACCESS_TOKEN (a lost ``.env``
    line) answers 503 on everything but health rather than serving data to anyone
    (docs/SAFETY.md). The website sends the same value as RESEARCH_API_TOKEN.

    This is an HTTP middleware: it never sees WebSocket connections, so the API has none
    (tests/test_safety.py checks that).
    """

    expected = (token if token is not None else os.environ.get("API_ACCESS_TOKEN", "")).strip()
    required = os.environ.get("API_REQUIRE_TOKEN", "").strip().lower() in {"1", "true", "yes"}
    if not expected and not required:
        return

    @app.middleware("http")
    async def require_token(request: Request, call_next):
        if request.method != "OPTIONS" and request.url.path not in OPEN_PATHS:
            if not expected:
                return JSONResponse(
                    {"detail": "API access token is not configured"}, status_code=503
                )
            supplied = request.headers.get("x-research-token", "")
            if not hmac.compare_digest(supplied.encode(), expected.encode()):
                return JSONResponse({"detail": "access token required"}, status_code=401)
        return await call_next(request)


app = create_app()


def main() -> None:  # pragma: no cover - process entry point
    import uvicorn

    uvicorn.run(
        "nfr.api.app:app",
        host=os.environ.get("API_HOST", "127.0.0.1"),
        port=int(os.environ.get("API_PORT", "8000")),
        log_level=os.environ.get("API_LOG_LEVEL", "info"),
    )


if __name__ == "__main__":  # pragma: no cover
    main()
