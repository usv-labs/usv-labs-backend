from .auth.router import auth_router
from .health.router import health_router
from .laboratories.router import laboratories_router
from .users.router import users_router

routers = (auth_router, health_router, users_router, laboratories_router)


__all__ = ["routers"]
