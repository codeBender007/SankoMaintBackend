from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.machine.AssetManagement.MachineManagement.breakdownManagement import (
    router as breakdowns_router,
)
from app.api.machine.AssetManagement.MachineManagement.rcaManagement import (
    router as rca_router,
)
from app.api.machine.AssetManagement.machines import router as machines_router
from app.api.Auth.auth import router as auth_router
from app.api.machine.InventoryManagement.spareParts import router as spare_parts_router
from app.api.machine.MachineQR.qrCodeManagement import router as qr_router
from app.api.machine.PreventiveMaintenance.pmManagement import router as pm_router
from app.api.moulds.mould_management.breakdowns import (
    router as mould_breakdowns_router,
)
from app.api.moulds.mould_management.moulds_status import router as moulds_router
from app.api.moulds.mould_management.rca import router as mould_rca_router
from app.api.moulds.moulds_inventory.spare_parts import (
    router as mould_spare_parts_router,
)
from app.api.moulds.moulds_pm.pm import router as mould_pm_router
from app.api.RolesAndPermissions.roles import router as roles_router
from app.api.UserManagement.users import router as users_router
from app.core.config import settings

app = FastAPI(
    title=settings.APP_NAME,
    debug=settings.DEBUG,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(HTTPException)
async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    message = exc.detail if isinstance(exc.detail, str) else "Request failed."
    return JSONResponse(
        status_code=exc.status_code,
        content={"success": False, "detail": exc.detail, "message": message},
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    _: Request, exc: RequestValidationError
) -> JSONResponse:
    encoded_errors = jsonable_encoder(
        exc.errors(),
        custom_encoder={Exception: lambda exc_obj: str(exc_obj)},
    )
    first_error = encoded_errors[0] if encoded_errors else None
    message = (
        first_error.get("msg", "Validation error.")
        if first_error
        else "Validation error."
    )
    return JSONResponse(
        status_code=422,
        content={"success": False, "detail": encoded_errors, "message": message},
    )


app.include_router(auth_router)
app.include_router(users_router)
app.include_router(roles_router)
app.include_router(machines_router)
app.include_router(breakdowns_router)
app.include_router(rca_router)
app.include_router(spare_parts_router)
app.include_router(pm_router)
app.include_router(qr_router)
# Register /api/moulds/spare-parts, /api/moulds/breakdowns, /api/moulds/rca, and /api/moulds/pm
# BEFORE moulds_router so static prefixes never collide with /api/moulds/{mould_id}.
app.include_router(mould_spare_parts_router)
app.include_router(mould_breakdowns_router)
app.include_router(mould_rca_router)
app.include_router(mould_pm_router)
app.include_router(moulds_router)
