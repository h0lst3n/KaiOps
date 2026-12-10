from fastapi import FastAPI
from contextlib import asynccontextmanager
from openai import AsyncOpenAI

from engineering_ops_agent.llm.providers.openai_provider import OpenAIProvider

from engineering_ops_agent.config import get_settings

@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    client = AsyncOpenAI(
        api_key=settings
            .get_openai_api_key()
            .get_secret_value()
    )

    try:
        app.state.llm_provider = OpenAIProvider(
            client=client,
            model=settings.openai_model
        )
        print("Application started")

        yield
    finally:
        print("Cleanup")

        await client.close()

        print("Application stopped")