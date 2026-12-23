from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from engineering_ops_agent.config import get_settings
from engineering_ops_agent.exceptions import SensitiveDataDetectedError
from engineering_ops_agent.lifespan import lifespan
from engineering_ops_agent.llm.exceptions import (
    LLMConnectionError,
    LLMError,
    LLMInvalidResponseError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from engineering_ops_agent.routers import incidents

LLM_ERROR_MAP = {
    LLMInvalidResponseError: {
        "status_code": 502,
        "code": "LLM_INVALID_RESPONSE",
        "message": "Invalid response from LLM provider",
    },
    LLMConnectionError: {
        "status_code": 503,
        "code": "LLM_CONNECTION_ERROR",
        "message": "Unable to connect to LLM provider",
    },
    LLMTimeoutError: {
        "status_code": 504,
        "code": "LLM_TIMEOUT",
        "message": "LLM provider request timed out",
    },
    LLMRateLimitError: {
        "status_code": 503,
        "code": "LLM_RATE_LIMIT",
        "message": "LLM provider rate limit exceeded",
    },
}

DEFAULT_ERROR_RESPONSE = {
    "status_code": 500,
    "code": "LLM_INTERNAL_ERROR",
    "message": "Internal LLM error",
}

SENSITIVE_DATA_ERROR_RESPONSE = {
    "status_code": 422,
    "content": {
        "code": "SENSITIVE_DATA_DETECTED",
        "message": "Potential sensitive data detected",
    },
}

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    debug=settings.debug,
    lifespan=lifespan,
)

app.include_router(incidents.router, prefix="/api/v1")


@app.get("/health")
async def health():
    return {
        "status": "OK",
        "environment": settings.environment,
        "version": settings.app_version,
    }


@app.exception_handler(LLMError)
async def handle_llm_error(request: Request, error: LLMError) -> JSONResponse:
    error_response = DEFAULT_ERROR_RESPONSE

    for source, target in LLM_ERROR_MAP.items():
        if isinstance(error, source):
            error_response = target
            break

    return JSONResponse(
        status_code=error_response["status_code"],
        content={"code": error_response["code"], "message": error_response["message"]},
    )


@app.exception_handler(SensitiveDataDetectedError)
async def handle_sensitive_data_error(
    request: Request, error: SensitiveDataDetectedError
) -> JSONResponse:
    return JSONResponse(**SENSITIVE_DATA_ERROR_RESPONSE)
