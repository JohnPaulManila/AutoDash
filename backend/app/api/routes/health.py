import redis
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app import __version__
from app.core.config import get_settings
from app.db.session import ping_database

router = APIRouter()


@router.get("/health")
def health():
    return {"status": "ok", "service": "autodash", "version": __version__}


@router.get("/health/ready")
def ready():
    database = "ok" if ping_database() else "error"
    redis_status = "ok" if _redis_ok() else "error"
    body = {"status": "ok" if database == "ok" and redis_status == "ok" else "degraded", "database": database, "redis": redis_status}
    code = 200 if body["status"] == "ok" else 503
    return JSONResponse(status_code=code, content=body)


def _redis_ok() -> bool:
    client = redis.Redis.from_url(
        get_settings().redis_url.get_secret_value(),
        socket_connect_timeout=1,
        socket_timeout=1,
    )
    try:
        return bool(client.ping())
    except Exception:
        return False
    finally:
        client.close()
