from fastapi import APIRouter

from app.api.routes import audit, auth, connections, documents, health, organizations, webhooks, workflows

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(auth.router, tags=["auth"])
api_router.include_router(organizations.router, tags=["organizations"])
api_router.include_router(workflows.router, tags=["workflows"])
api_router.include_router(connections.router, tags=["connections"])
api_router.include_router(documents.router, tags=["documents"])
api_router.include_router(audit.router, tags=["audit"])
api_router.include_router(webhooks.router, tags=["webhooks"])
