import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError

logger = logging.getLogger("modelflow")


class GatewayError(Exception):
    """Any error we deliberately return to the client."""

    def __init__(self, status_code: int, code: str, message: str, headers: dict | None = None):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers or {}


def _error_body(request: Request, code: str, message: str) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "request_id": getattr(request.state, "request_id", None),
        }
    }


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(GatewayError)
    async def gateway_error_handler(request: Request, exc: GatewayError):
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(request, exc.code, exc.message),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        # FastAPI's default 422 echoes the request input back - that could include the prompt.
        # We return only WHERE the problem is, never the content.
        first = exc.errors()[0]
        location = ".".join(str(p) for p in first.get("loc", []))
        return JSONResponse(
            status_code=400,
            content=_error_body(request, "invalid_request", f"{location}: {first.get('msg')}"),
        )

    @app.exception_handler(RedisError)
    async def redis_error_handler(request: Request, exc: RedisError):
        # FAIL CLOSED: without Redis we can't enforce limits or budgets, so we refuse
        # instead of letting unlimited (and unbudgeted) traffic through.
        logger.error("Redis unavailable request_id=%s: %s", getattr(request.state, "request_id", None), type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content=_error_body(request, "dependency_unavailable", "Rate-limit/budget store unavailable"),
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception):
        logger.exception("Unhandled error request_id=%s", getattr(request.state, "request_id", None))
        return JSONResponse(
            status_code=500, content=_error_body(request, "internal_error", "Internal server error")
        )
