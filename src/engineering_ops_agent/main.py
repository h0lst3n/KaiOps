from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from engineering_ops_agent.routers import incidents
from engineering_ops_agent.config import get_settings
from engineering_ops_agent.lifespan import lifespan
from engineering_ops_agent.llm.exceptions import (
    LLMError,
    LLMInvalidResponseError,
    LLMConnectionError,
    LLMRateLimitError,
    LLMTimeoutError
)

LLM_ERROR_MAP = {
    LLMInvalidResponseError: {
        "status_code": 502,
        "code": "LLM_INVALID_RESPONSE",
        "message": "Invalid response from LLM provider"
    },
    LLMConnectionError: {
        "status_code": 503,
        "code": "LLM_CONNECTION_ERROR",
        "message": "Unable to connect to LLM provider"
    },
    LLMTimeoutError: {
        "status_code": 504,
        "code": "LLM_TIMEOUT",
        "message": "LLM provider request timed out"
    },
    LLMRateLimitError: {
        "status_code": 503,
        "code": "LLM_RATE_LIMIT",
        "message": "LLM provider rate limit exceeded"
    },
}

DEFAULT_ERROR_RESPONSE = {
    "status_code": 500,
    "code": "LLM_INTERNAL_ERROR",
    "message": "Internal LLM error"
}

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    debug=settings.debug,
    lifespan=lifespan
)

app.include_router(
    incidents.router,
    prefix="/api/v1"
)

@app.get("/health")
async def health():
    return {
        "status": "OK",
        "environment": settings.environment,
        "version": settings.app_version
    }

@app.exception_handler(LLMError)
async def handle_llm_error(
    request: Request,
    error: LLMError
) -> JSONResponse:
    error_response = DEFAULT_ERROR_RESPONSE

    for source, target in LLM_ERROR_MAP.items():
        if isinstance(error, source):
            error_response = target
            break

    return JSONResponse(
        status_code=error_response["status_code"],
        content={
            "code": error_response["code"],
            "message": error_response["message"]
        }
    )
