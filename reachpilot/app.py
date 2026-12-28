import threading
from contextlib import asynccontextmanager

from anyio.to_thread import current_default_thread_limiter
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import http_exception_handler

from reachpilot import __version__, watch
from reachpilot.db import init_db
from reachpilot.gate import Gate
from reachpilot.said import speaker
from reachpilot.security import LocalOnly
from reachpilot.services import Services, make_services
from reachpilot.settings import Settings, get_settings
from reachpilot.space import Spaces, accounts_folder, tidy_up
from reachpilot.start import read_everything
from reachpilot.turns import Turns
from reachpilot.users import Users


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    settings = settings or get_settings()
    accounts = settings.accounts and not settings.demo
    if settings.allow_network and not accounts and not settings.demo:
        raise RuntimeError("REACHPILOT_ALLOW_NETWORK needs REACHPILOT_ACCOUNTS: otherwise everybody could read everything.")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.services = services or make_services(settings)
        app.state.turns = Turns(settings.searches_at_once)
        current_default_thread_limiter().total_tokens = 200  # a running search keeps a thread, and the pages of all others need some too
        if accounts:
            app.state.spaces = Spaces(app, Users(accounts_folder(settings)))
        else:
            app.state.engine = init_db(settings.db_url)
            tidy_up(app.state.engine)
        if settings.demo:
            from sqlmodel import Session

            from reachpilot.demo import seed_demo_documents

            with Session(app.state.engine) as session:
                seed_demo_documents(session, app.state.services.embedder)
        threading.Thread(target=read_everything, daemon=True).start()
        stop = watch.start(app)
        yield
        stop.set()
        if accounts:
            app.state.spaces.close()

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
    from reachpilot.ui_users import router as users_router

    hosts = {h.strip() for h in settings.allowed_hosts.split(",") if h.strip()}
    if accounts:
        app.add_middleware(Gate)
        app.include_router(users_router)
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
