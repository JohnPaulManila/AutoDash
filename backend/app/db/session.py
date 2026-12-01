from datetime import UTC, datetime

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings


def _build_engine():
    url = get_settings().database_url.get_secret_value()
    kwargs: dict = {}
    connect_args: dict = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        if ":memory:" in url:
            kwargs["poolclass"] = StaticPool
    else:
        kwargs["pool_pre_ping"] = True
    return create_engine(url, connect_args=connect_args, **kwargs)


engine = _build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@event.listens_for(engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
    if engine.dialect.name != "sqlite":
        return
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@event.listens_for(Session, "after_begin")
def _apply_row_level_tenant(session, _transaction, connection):
    """Re-apply tenant scope for every transaction. The setting is local and ends at commit."""
    if connection.dialect.name != "postgresql":
        return
    organization_id = session.info.get("organization_id")
    if organization_id:
        connection.exec_driver_sql(
            "SELECT set_config('app.current_organization_id', %s, true)",
            (str(organization_id),),
        )
    user_id = session.info.get("user_id")
    if user_id:
        connection.exec_driver_sql(
            "SELECT set_config('app.current_user_id', %s, true)",
            (str(user_id),),
        )


@event.listens_for(Session, "before_flush")
def _touch_updated_at(session, _flush_context, _instances):
    now = datetime.now(UTC)
    for obj in session.dirty:
        if hasattr(obj, "updated_at"):
            obj.updated_at = now


def bind_tenant(session: Session, organization_id, user_id=None) -> None:
    session.info["organization_id"] = str(organization_id)
    if user_id is not None:
        session.info["user_id"] = str(user_id)
    bind = session.get_bind()
    if bind is None or bind.dialect.name != "postgresql" or not session.in_transaction():
        return
    session.execute(
        text("SELECT set_config('app.current_organization_id', :organization_id, true)"),
        {"organization_id": str(organization_id)},
    )
    if user_id is not None:
        session.execute(
            text("SELECT set_config('app.current_user_id', :user_id, true)"),
            {"user_id": str(user_id)},
        )


def get_db():
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def ping_database() -> bool:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
