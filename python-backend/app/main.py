import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI

logging.basicConfig(level=logging.INFO)

from app.observability.log_buffer import install as install_log_buffer
install_log_buffer()

from app.observability.log_store import init_db
from app.core.evaluator import start_scheduler, stop_scheduler
from app.api.query import router as query_router
from app.api.eval import router as eval_router
from app.api.ingest import router as ingest_router
from app.api.admin import router as admin_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(title="LangGraph RAG Agent", version="0.2.0", lifespan=lifespan)
app.include_router(query_router)
app.include_router(eval_router)
app.include_router(ingest_router)
app.include_router(admin_router)
