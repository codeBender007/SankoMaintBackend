from app.api.moulds.mould_management.breakdowns import (
    router as mould_breakdowns_router,
)
from app.api.moulds.mould_management.moulds_status import router as moulds_router

__all__ = ["mould_breakdowns_router", "moulds_router"]
