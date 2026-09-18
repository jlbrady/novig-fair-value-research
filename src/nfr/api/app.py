"""FastAPI application for the read-only research API.

Run it with ``.venv/bin/python -m nfr.api.app`` (or ``uvicorn nfr.api.app:create_app
--factory``). It binds to loopback by default; exposing it on a routable interface is an
explicit operator decision through ``API_HOST``. Allowed browser origins come from
``API_ALLOWED_ORIGINS`` and never include a wildcard.
"""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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
            "Read-only, versioned access to persisted research results. Every value is "
            "computed by the backend; no endpoint writes, settles or triggers research."
        ),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins(),
        allow_credentials=False,
        allow_methods=["GET"],
        allow_headers=["*"],
    )
    app.include_router(router, prefix="/api/v1")
    return app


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
