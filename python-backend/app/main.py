from contextlib import asynccontextmanager
from fastapi import FastAPI

from app.observability.log_store import init_db
from app.api.query import router as query_router
from app.api.eval import router as eval_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="LangGraph RAG Agent", version="0.1.0", lifespan=lifespan)
app.include_router(query_router)
app.include_router(eval_router)
