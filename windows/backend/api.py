import httpx
from fastapi import FastAPI, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.config import settings
from backend.db import engine
from backend.doc_runs import router as document_router
from backend.errors import install_handlers
from backend.identity import router as auth_router
from backend.memory import router as memory_router
from backend.operations import router as operations_router
from backend.providers import router as providers_router
from backend.run_events import router as events_router
from backend.study import router as study_router
from backend.workspace import router as workspace_router

app = FastAPI(title="DocuGen AI", version="0.2.0")
install_handlers(app)
app.include_router(auth_router)
app.include_router(workspace_router)
app.include_router(document_router)
app.include_router(events_router)
app.include_router(memory_router)
app.include_router(providers_router)
app.include_router(operations_router)
app.include_router(study_router)


class Readiness(BaseModel):
    status: str
    services: dict[str, str]
    providers: dict[str, str]


@app.get("/health/live")
def live():
    return {"status": "alive"}


@app.get(
    "/health/ready", response_model=Readiness, responses={503: {"model": Readiness}}
)
def ready(response: Response):
    config = settings()
    services = {
        "PostgreSQL": "unavailable",
        "Qdrant": "unavailable",
        "Worker": "unknown",
    }
    try:
        with engine().connect() as conn:
            recent = conn.scalar(
                text("""
                SELECT EXISTS (SELECT FROM worker_heartbeat
                    WHERE name = 'main' AND seen_at > now() - interval '20 seconds')
            """)
            )
        services.update(
            PostgreSQL="ready", Worker="ready" if recent else "heartbeat_missing"
        )
    except SQLAlchemyError:
        pass
    try:
        with httpx.Client(
            base_url=config.qdrant_url,
            timeout=2.5,
            trust_env=False,
            headers={"api-key": config.qdrant_api_key.get_secret_value()},
        ) as client:
            client.get("/readyz").raise_for_status()
            client.get("/collections/document_chunks").raise_for_status()
            services["Qdrant"] = "ready"
    except httpx.HTTPError:
        pass
    healthy = all(value == "ready" for value in services.values())
    response.status_code = 200 if healthy else 503
    return Readiness(
        status="ready" if healthy else "degraded",
        services=services,
        providers=config.provider_states(),
    )
