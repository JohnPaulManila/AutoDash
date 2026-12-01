import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import __version__
from app.api.router import api_router
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import engine

logger = logging.getLogger("autodash")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    get_settings().storage_dir.mkdir(parents=True, exist_ok=True)
    _warn_if_role_bypasses_rls()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="AutoDash API", version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-Id"],
    )
    app.include_router(api_router, prefix="/api")

    @app.exception_handler(AppError)
    async def app_error(_request: Request, exc: AppError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @app.middleware("http")
    async def log_request(request: Request, call_next):
        response = await call_next(request)
        logger.info("%s %s %s", request.method, request.url.path, response.status_code)
        return response

    return app


def _warn_if_role_bypasses_rls() -> None:
    url = get_settings().database_url.get_secret_value()
    if not url.startswith("postgresql"):
        return
    try:
        with engine.connect() as connection:
            bypass = connection.execute(
                text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")
            ).scalar()
        if bypass:
            logger.warning("Database role bypasses row-level security. Use the autodash_app role for the API.")
    except Exception:
        logger.exception("Could not check the database role")


app = create_app()
