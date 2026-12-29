from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from core.database import create_db_and_tables
from routers.prospects import router as prospects_router
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Social Prospect Engine GTM API",
    description="API for accessing analyzed prospects for GTM team.",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:5174", "http://127.0.0.1:5173", "http://127.0.0.1:5174"],
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(prospects_router)

@app.on_event("startup")
def on_startup():
    logger.info("Initializing database from API startup...")
    create_db_and_tables()

@app.get("/")
def read_root():
    return {"status": "ok", "service": "Social Prospect Engine GTM API"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
