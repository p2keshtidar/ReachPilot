import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import http_exception_handler

from reachpilot import __version__, watch
from reachpilot.db import init_db
from reachpilot.said import speaker
from reachpilot.security import LocalOnly
from reachpilot.services import Services, make_services
from reachpilot.settings import Settings, get_settings
from reachpilot.start import read_everything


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
        threading.Thread(target=read_everything, daemon=True).start()
        stop = watch.start(app)
        yield
        stop.set()

    app = FastAPI(title="ReachPilot", version=__version__, lifespan=lifespan)
    app.state.settings = settings

    from pathlib import Path

    from fastapi.staticfiles import StaticFiles

    from reachpilot.api import router as api_router
    from reachpilot.api_desk import router as desk_router
    from reachpilot.ask_all import router as ask_router
    from reachpilot.ui import router as ui_router
    from reachpilot.ui_accounts import router as accounts_router
    from reachpilot.ui_audience import router as audience_router
    from reachpilot.ui_city import router as city_router
    from reachpilot.ui_desk import router as ui_desk_router
    from reachpilot.ui_firm import api as firm_api
    from reachpilot.ui_firm import router as firm_router
    from reachpilot.ui_orders import router as orders_router
    from reachpilot.ui_projects import api as projects_api
    from reachpilot.ui_projects import router as projects_router
    from reachpilot.ui_report import router as report_router
    from reachpilot.ui_spots import router as spots_router
    from reachpilot.ui_street import router as street_router
    from reachpilot.ui_talk import router as talk_router
    from reachpilot.ui_train import router as train_router

    hosts = {h.strip() for h in settings.allowed_hosts.split(",") if h.strip()}
    app.add_middleware(LocalOnly, hosts=hosts, network=settings.allow_network)
    app.include_router(api_router)
    app.include_router(desk_router)
    app.include_router(ui_desk_router)
    app.include_router(city_router)
    app.include_router(street_router)
    app.include_router(talk_router)
    app.include_router(spots_router)
    app.include_router(audience_router)
    app.include_router(ask_router)
    app.include_router(report_router)
    app.include_router(orders_router)
    app.include_router(train_router)
    app.include_router(firm_api)
    app.include_router(firm_router)
    app.include_router(projects_api)
    app.include_router(projects_router)
    app.include_router(accounts_router)
    app.include_router(ui_router)
    app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")

    @app.exception_handler(HTTPException)
    async def refuse(request: Request, error: HTTPException) -> Response:
        """Error messages appear on the page, so they speak its language."""
        if isinstance(error.detail, str):
            error.detail = speaker(request.cookies.get("lang", "de"))(error.detail)
        return await http_exception_handler(request, error)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    return app
