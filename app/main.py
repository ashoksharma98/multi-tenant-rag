import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.endpoints.analytics import router as analytics_router
from app.api.v1.endpoints.auth import router as auth_router
from app.api.v1.endpoints.chat import router as chat_router
from app.api.v1.endpoints.documents import router as documents_router
from app.api.v1.endpoints.rag import router as rag_router
from app.api.v1.endpoints.search import router as search_router
from app.api.v1.endpoints.tenants import router as tenants_router
from app.core.config import settings
from app.core.rate_limit import enforce_rate_limit, get_client_ip
from app.core.redis_client import dispose_redis, get_redis
from app.db.session import dispose_engine, get_sessionmaker
from app.db.tenant_context import role_bypasses_rls
from app.services.reranker import get_reranker

# Paths exempt from the global baseline limiter: health checks and API docs
# tooling shouldn't compete with real traffic for the same per-IP budget.
_RATE_LIMIT_EXEMPT_PATHS = {"/health", "/docs", "/redoc", "/openapi.json"}


logger = logging.getLogger(__name__)
_IS_DEV = settings.ENVIRONMENT.lower() == "development"


async def _check_database_role() -> None:
    """RLS is silently skipped for superuser/BYPASSRLS roles, so refuse to serve with one."""
    async with get_sessionmaker()() as db:
        if not await role_bypasses_rls(db):
            return
    message = (
        "The database role bypasses row-level security, so tenant isolation relies on "
        "application filters alone. Set POSTGRES_USER to the ai_engine_app role (see README)."
    )
    if _IS_DEV:
        logger.warning(message)
    else:
        raise RuntimeError(message)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await _check_database_role()
    get_reranker()  # if enabled, load it now: a missing model should stop the start
    yield
    await dispose_engine()
    await dispose_redis()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version="0.1.0",
    # API docs are only exposed in development.
    docs_url="/docs" if _IS_DEV else None,
    redoc_url="/redoc" if _IS_DEV else None,
    openapi_url="/openapi.json" if _IS_DEV else None,
    lifespan=lifespan,
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Last-resort handler: log the traceback server-side, never leak it to the client."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error."})


@app.middleware("http")
async def global_rate_limit_middleware(request: Request, call_next):
    """
    Coarse, generous per-IP baseline applied to every request. Route-specific
    limits (auth, AI endpoints) are the ones that actually matter for abuse
    protection -- this just stops one IP from flooding anything we haven't
    explicitly rate-limited yet.
    """
    if request.url.path not in _RATE_LIMIT_EXEMPT_PATHS:
        try:
            await enforce_rate_limit(
                get_redis(),
                f"global:ip:{get_client_ip(request)}",
                settings.RATE_LIMIT_GLOBAL_PER_IP,
                settings.RATE_LIMIT_GLOBAL_PER_IP_WINDOW_SECONDS,
            )
        except HTTPException as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail},
                headers=exc.headers,
            )
    return await call_next(request)


# Added AFTER the rate limiter above so it ends up OUTERMOST in the
# middleware stack (Starlette wraps in the reverse of add-order) -- a CORS
# preflight (OPTIONS) request must be intercepted and answered by this
# middleware before it ever reaches the rate limiter. Added the other way
# around, a rate-limited IP's preflight would get a 429 with no CORS headers,
# which the browser can't read, so it'd report a CORS failure instead of the
# real 429 -- and worse, it'd burn rate-limit budget on every preflight.
#
# Only matters when the FE is served from a different origin than this API
# (e.g. the Vite dev server on :5173) -- a same-origin reverse proxy in
# production makes this a no-op. No cookies are used for auth (Bearer tokens
# only), so allow_credentials is off; Authorization has to be explicitly
# allowed since it isn't one of the CORS-safelisted headers.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/health", status_code=status.HTTP_200_OK)
async def health_check():
    """System health check endpoint."""
    return {"status": "healthy", "environment": settings.ENVIRONMENT}


# Endpoints Registration
app.include_router(auth_router, prefix="/api/v1")
app.include_router(tenants_router, prefix="/api/v1")
app.include_router(documents_router, prefix="/api/v1")
app.include_router(search_router, prefix="/api/v1")
app.include_router(rag_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
app.include_router(analytics_router, prefix="/api/v1")
