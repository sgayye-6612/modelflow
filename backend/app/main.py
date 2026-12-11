import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from prometheus_client import make_asgi_app
from sqlalchemy import text

from app.admin.routes import router as admin_router
from app.api.v1.chat import router as chat_router
from app.api.v1.health import router as health_router
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.http import http_client
from app.core.redis import redis_client
from app.db.session import engine
from app.observability.tracing import setup_tracing

logging.basicConfig(
    level=get_settings().log_level,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    # shutdown: close shared connections cleanly
    await http_client.aclose()
    await redis_client.aclose()
    await engine.dispose()


app = FastAPI(title="ModelFlow Gateway", version="1.0.0", lifespan=lifespan)
register_error_handlers(app)
app.include_router(chat_router)
app.include_router(health_router)
app.include_router(admin_router)
setup_tracing(app, http_client)

# Prometheus scrapes this. When the gateway is public, set METRICS_TOKEN so only Prometheus can read it.
_metrics_app = make_asgi_app()


async def protected_metrics(scope, receive, send):
    token = get_settings().metrics_token
    if token and scope["type"] == "http":
        headers = dict(scope.get("headers") or [])
        if headers.get(b"authorization", b"").decode() != f"Bearer {token}":
            response = JSONResponse(status_code=401, content={"error": {"code": "unauthorized", "message": "Metrics token required"}})
            await response(scope, receive, send)
            return
    await _metrics_app(scope, receive, send)


app.mount("/metrics", protected_metrics)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    """Every request gets a unique ID - returned in a header and used in logs/errors."""
    request_id = uuid.uuid4().hex
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-ModelFlow-Request-Id"] = request_id
    return response


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.get("/readyz")
async def readyz():
    checks: dict[str, str] = {}

    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception as exc:
        checks["postgres"] = f"error: {type(exc).__name__}"

    try:
        await redis_client.ping()
        checks["redis"] = "ok"
    except Exception as exc:
        checks["redis"] = f"error: {type(exc).__name__}"

    ready = all(v == "ok" for v in checks.values())
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ready" if ready else "not_ready", "checks": checks},
    )
