from contextlib import asynccontextmanager

from fastapi import FastAPI

from reachpilot import __version__
from reachpilot.db import init_db
from reachpilot.security import LocalOnly
from reachpilot.services import Services, make_services
from reachpilot.settings import Settings, get_settings


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.engine = init_db(settings.db_url)
        app.state.services = services or make_services(settings)
        from sqlmodel import Session, select

        from reachpilot.models import Campaign

        with Session(app.state.engine) as session:  # a restart interrupted these runs
            for camp in session.exec(select(Campaign).where(Campaign.status.in_(("running", "drafting")))):
                camp.status, camp.progress = "failed", (camp.progress + "\nUnterbrochen (Neustart). Bitte erneut starten.").strip()
                session.add(camp)
            session.commit()
        if settings.demo:
            from sqlmodel import Session

            from reachpilot.demo import seed_demo_documents

            with Session(app.state.engine) as session:
                seed_demo_documents(session, app.state.services.embedder)
        yield

    app = FastAPI(title="ReachPilot", version=__version__, lifespan=lifespan)
    app.state.settings = settings

    from pathlib import Path

    from fastapi.staticfiles import StaticFiles

    from reachpilot.api import router as api_router
    from reachpilot.ui import router as ui_router

    app.add_middleware(LocalOnly, hosts={h.strip() for h in settings.allowed_hosts.split(",") if h.strip()})
    app.include_router(api_router)
    app.include_router(ui_router)
    app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    return app
