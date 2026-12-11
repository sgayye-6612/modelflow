import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1.chat import router as chat_router
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.http import http_client
from app.core.redis import redis_client
from app.db.session import engine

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


app = FastAPI(title="ModelFlow Gateway", version="0.2.0", lifespan=lifespan)
register_error_handlers(app)
app.include_router(chat_router)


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