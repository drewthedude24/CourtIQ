"""The API: creates the app and adds the routes. Run it with: uvicorn backend.app:app"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import config
from .database import fail_interrupted_who_shots, initialize_database
from .routes import accounts, live, pickup, sessions, stats


config.UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
config.RESULT_ROOT.mkdir(parents=True, exist_ok=True)
initialize_database()


@asynccontextmanager
async def lifespan(app):
    # When the server starts, not when this file is imported (the tests import it too).
    fail_interrupted_who_shots()
    yield


app = FastAPI(title="CourtIQ", lifespan=lifespan)
for routes in (accounts, sessions, live, pickup, stats):
    app.include_router(routes.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}


# The built React page (`npm run build`). Mounted last so the /api routes above match first.
# Skipped when there is no build, so `npm run dev` and the tests work without one.
if config.FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=config.FRONTEND_DIST, html=True), name="frontend")
