from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError


def get_for_org(session: Session, model, organization_id, object_id):
    statement = select(model).where(model.id == object_id, model.organization_id == organization_id)
    obj = session.scalar(statement)
    if obj is None:
        raise AppError(404, "Not found")
    return obj
