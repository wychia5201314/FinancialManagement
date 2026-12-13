from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import (
    alerts,
    attachments,
    auth,
    budget,
    commute,
    control,
    forecast,
    health,
    imports,
    insights,
    invest,
    ledger,
    loans,
    reports,
    rules,
)
from app.config import get_settings
from app.db import get_sessionmaker
from app.services.alerts import AlertScheduler
from app.services.ledger import LedgerError
from app.services.prices import PriceScheduler, parse_times

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
CSRF_HEADER = "x-requested-with"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    times = parse_times(settings.price_update_times)
    jobs = []
    if times:
        jobs.append(PriceScheduler(times, get_sessionmaker()))
    if settings.alert_check_minutes > 0:
        jobs.append(AlertScheduler(settings.alert_check_minutes, get_sessionmaker()))
    for job in jobs:
        job.start()
    yield
    for job in jobs:
        job.shutdown()


def create_app() -> FastAPI:
    app = FastAPI(
        lifespan=lifespan,
        title="Financial Management API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )

    @app.middleware("http")
    async def csrf_guard(request: Request, call_next):
        # Cookies are SameSite=Strict; as a second layer, state-changing calls must carry a
        # custom header, which another site's page cannot send without a CORS preflight
        # (and this API allows no cross-origin requests).
        if request.method in UNSAFE_METHODS and request.headers.get(CSRF_HEADER) != "fetch":
            return JSONResponse({"detail": "Missing X-Requested-With header."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(LedgerError)
    async def ledger_error(_request: Request, exc: LedgerError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status_code)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(ledger.router)
    app.include_router(imports.router)
    app.include_router(rules.router)
    app.include_router(budget.router)
    app.include_router(reports.router)
    app.include_router(invest.router)
    app.include_router(control.router)
    app.include_router(loans.router)
    app.include_router(attachments.router)
    app.include_router(forecast.router)
    app.include_router(insights.router)
    app.include_router(alerts.router)
    app.include_router(commute.router)
    return app


app = create_app()
