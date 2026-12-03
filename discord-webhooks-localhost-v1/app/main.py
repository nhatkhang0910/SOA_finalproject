import os
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import auth, leaves, notifications, staffing
from app.database import ROOT, open_engine
from app.discord import DiscordClient
from app.interactions import BotSettings, router as interactions_router


def create_app(*, database_url=None, discord_client=None):
    url = database_url if database_url is not None else os.getenv("DATABASE_URL")
    engine = open_engine(url) if url else None

    @asynccontextmanager
    async def lifespan(_):
        yield
        if engine is not None:
            engine.dispose()

    app = FastAPI(title="SOA · Discord Webhooks", lifespan=lifespan)
    app.state.engine = engine
    settings = BotSettings.from_env()
    app.state.discord_bot = settings
    app.state.customer_identity = auth.current_identity
    channels = {"leave": settings.leave_channel_id} if settings.leave_channel_id else {}
    if settings.staffing_channel_id or settings.shift_invitation_channel_id:
        channels.update(coverage=settings.staffing_channel_id or settings.channel_id,
                        invitation=settings.shift_invitation_channel_id or settings.channel_id)
    app.state.discord = discord_client or DiscordClient(
        os.getenv("DISCORD_WEBHOOK_URL", ""), bot_token=settings.token if settings.ready else "",
        bot_channel_id=settings.channel_id if settings.ready else "", guild_id=settings.guild_id,
        application_id=settings.application_id,
        case_categories={"leave": settings.leave_category_id, "invitation": settings.shift_invitation_category_id},
        operator_role_ids=tuple(settings.role_ids),
        business_channels=channels or None)
    api = APIRouter(prefix="/api", dependencies=[Depends(auth.require_operator)])
    for router in (leaves.router, notifications.router, staffing.router):
        api.include_router(router)

    @api.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                   include_in_schema=False)
    def unknown_api_route(path: str):
        raise HTTPException(404, "Không tìm thấy đường dẫn API.")

    app.include_router(api)
    app.include_router(interactions_router)
    app.include_router(auth.router)
    app.include_router(staffing.staff_router)

    @app.middleware("http")
    async def private_session_responses(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith(("/auth/", "/staff-api/", "/api/")):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_, error):
        # Input values may contain credentials accidentally pasted into the form.
        return JSONResponse(status_code=422, content={"detail": [
            {"type": e["type"], "loc": list(e["loc"]), "msg": e["msg"]} for e in error.errors()
        ]})

    @app.exception_handler(SQLAlchemyError)
    async def database_error(_, __):
        return JSONResponse(status_code=503, content={"detail": "Cơ sở dữ liệu tạm thời không khả dụng."})

    @app.get("/health")
    def health():
        if engine is not None:
            try:
                with engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
                return {"status": "ok"}
            except SQLAlchemyError:
                pass
        return JSONResponse(status_code=503, content={"status": "unavailable"})

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/index.html", methods=["GET", "HEAD"], include_in_schema=False)
    def frontend_index():
        # Vercel fixes file timestamps; equal-size HTML builds can share a stale ETag.
        return FileResponse(ROOT / "frontend" / "dist" / "index.html", headers={"Cache-Control": "no-store"})

    app.frontend("/", directory=ROOT / "frontend" / "dist", fallback="index.html", check_dir=False)
    return app


app = create_app()
