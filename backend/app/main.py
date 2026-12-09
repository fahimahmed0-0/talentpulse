"""FastAPI application factory, middleware, rate limits, and lifespan artifact loader."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.routers.copilot import build_copilot_router
from app.routers.ghost import build_ghost_router
from app.routers.market import build_market_router
from app.routers.salary import build_salary_router
from app.state import AppState, load_app_state
from config.settings import Settings, get_settings
from pipeline.ml.embedder import EmbeddingBackend


class _BodyTooLargeError(Exception):
    """Raised cleanly when streamed request bytes exceed MAX_BODY_BYTES."""


class RequestBodyLimitMiddleware:
    """ASGI middleware enforcing strict request payload size limits cleanly."""

    def __init__(self, app: ASGIApp, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        content_len = headers.get(b"content-length")
        if content_len is not None:
            try:
                if int(content_len.decode("ascii")) > self.max_body_bytes:
                    resp = JSONResponse(
                        status_code=413,
                        content={"detail": "Request payload exceeds maximum allowed size."},
                    )
                    await resp(scope, receive, send)
                    return
            except ValueError:
                pass

        received_bytes = 0

        async def limited_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self.max_body_bytes:
                    raise _BodyTooLargeError
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _BodyTooLargeError:
            resp = JSONResponse(
                status_code=413,
                content={"detail": "Request payload exceeds maximum allowed size."},
            )
            await resp(scope, receive, send)


def create_app(
    *,
    settings: Settings | None = None,
    app_state: AppState | None = None,
    hf_api: Any | None = None,
    embedding_backend: EmbeddingBackend | None = None,
    llm_client: Any | None = None,
) -> FastAPI:
    """Create configured TalentPulse FastAPI application."""
    cfg = settings or get_settings()
    limiter = Limiter(key_func=get_remote_address)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if app_state is not None:
            application.state.tp = app_state
        else:
            application.state.tp = load_app_state(
                cfg,
                hf_api=hf_api,
                embedding_backend=embedding_backend,
                llm_client=llm_client,
            )
        yield

    application = FastAPI(
        title="TalentPulse Career Intelligence API",
        version="0.1.0",
        description="Honest statistical salary simulation, staleness checking, and RAG copilot.",
        lifespan=lifespan,
    )

    application.state.limiter = limiter
    application.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    origins = [o.strip() for o in cfg.ALLOWED_ORIGINS.split(",") if o.strip()]
    application.add_middleware(RequestBodyLimitMiddleware, max_body_bytes=cfg.MAX_BODY_BYTES)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_origin_regex=cfg.ALLOWED_ORIGIN_REGEX,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    application.include_router(build_market_router(limiter, cfg))
    application.include_router(build_salary_router(limiter, cfg))
    application.include_router(build_ghost_router(limiter, cfg))
    application.include_router(build_copilot_router(limiter, cfg))

    @application.get("/", include_in_schema=False)
    def root(request: Request) -> dict[str, str]:
        return {"service": "talentpulse-api", "health": "/api/health", "docs": "/docs"}

    return application


app = create_app()
