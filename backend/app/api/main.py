from fastapi import FastAPI
from sqlalchemy import text

from app.config import Settings
from app.db.base import make_engine

settings = Settings()
engine = make_engine(settings.database_url)
app = FastAPI(title="FreightResolve", description="Synthetic data, no real messages are sent.")


@app.get("/api/health")
def health() -> dict:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok", "llm_mode": settings.llm_mode}
