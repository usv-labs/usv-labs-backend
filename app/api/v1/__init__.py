from .auth.router import auth_router
from .equipment.router import equipment_router
from .health.router import health_router
from .laboratories.router import laboratories_router
from .notifications.router import notifications_router
from .reservations.router import reservations_router
from .users.router import users_router

routers = (
    auth_router,
    health_router,
    users_router,
    laboratories_router,
    equipment_router,
    reservations_router,
    notifications_router,
)


__all__ = ["routers"]
