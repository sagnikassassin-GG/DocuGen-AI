from uuid import uuid4

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException

CODES = {
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    411: "length_required",
    413: "too_large",
    415: "unsupported_format",
    422: "invalid_request",
    429: "rate_limited",
    503: "service_unavailable",
}


def error(status, message, headers=None):
    return JSONResponse(
        status_code=status,
        headers=headers,
        content={
            "error": {
                "code": CODES.get(status, "request_error"),
                "message": message,
                "request_id": str(uuid4()),
                "retryable": status in (429, 503),
            }
        },
    )


def install_handlers(app):
    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error(exc.status_code, str(exc.detail), exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return error(422, "Check the fields in your request")

    @app.exception_handler(OperationalError)
    async def unavailable(request, exc):
        return error(503, "Database temporarily unavailable")

    @app.middleware("http")
    async def upload_limit(request: Request, next_handler):
        if (
            request.method == "POST"
            and request.url.path.rstrip("/") == "/api/v1/documents"
        ):
            length = request.headers.get("content-length", "")
            if (
                not length.isascii()
                or not length.isdigit()
                or len(length) > 12
                or "transfer-encoding" in request.headers
            ):
                return error(411, "Supply a known upload length")
            if int(length) > 20 * 1024 * 1024 + 65536:
                return error(413, "File exceeds the upload limit")
        return await next_handler(request)
