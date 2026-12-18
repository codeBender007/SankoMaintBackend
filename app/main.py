from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.AssetManagement.MachineManagement.breakdownManagement import (
    router as breakdowns_router,
)
from app.api.AssetManagement.MachineManagement.rcaManagement import (
    router as rca_router,
)
from app.api.AssetManagement.machines import router as machines_router
from app.api.Auth.auth import router as auth_router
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
    first_error = exc.errors()[0] if exc.errors() else None
    message = first_error.get("msg", "Validation error.") if first_error else "Validation error."
    return JSONResponse(
        status_code=422,
        content={"success": False, "detail": exc.errors(), "message": message},
    )


app.include_router(auth_router)
app.include_router(users_router)
app.include_router(roles_router)
app.include_router(machines_router)
app.include_router(breakdowns_router)
app.include_router(rca_router)
