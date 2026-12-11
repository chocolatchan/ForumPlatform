"""API Gateway FastAPI application entry point."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from http.cookiejar import CookieJar
from pathlib import Path

import httpx
import yaml
from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from src.common.logging import configure_logging
from src.common.metrics import MetricsRegistry, setup_metrics_endpoint
from src.common.rate_limit import SlidingWindowRateLimiter, get_client_ip
from src.gateway.auth import GatewayAuthenticator, GatewayAuthError, is_public_path
from src.gateway.config import GatewaySettings, gateway_settings
from src.gateway.forwarder import forward_request, get_or_generate_request_id
from src.gateway.router import GatewayRouter

configure_logging(gateway_settings.service_name, gateway_settings.log_level)
metrics_registry = MetricsRegistry(gateway_settings.service_name)
authenticator = GatewayAuthenticator(gateway_settings, metrics_registry)
gateway_rate_limiter: SlidingWindowRateLimiter | None = None
if gateway_settings.rate_limit_per_minute:
    gateway_rate_limiter = SlidingWindowRateLimiter(
        gateway_settings.rate_limit_per_minute, window_seconds=60
    )

OPENAPI_SPEC_PATH = (
    Path(__file__).resolve().parent.parent / "docs" / "forum_public_api.openapi.yaml"
)
FRONTEND_DIR = Path(__file__).resolve().parent.parent.parent / "frontend"
FRONTEND_BUILD_DIR = (
    Path(__file__).resolve().parent.parent.parent / "frontend-app" / "dist"
)
_cached_openapi: dict | None = None


def load_canonical_openapi() -> dict:
    global _cached_openapi
    if _cached_openapi is None and OPENAPI_SPEC_PATH.is_file():
        _cached_openapi = yaml.safe_load(OPENAPI_SPEC_PATH.read_text(encoding="utf-8"))
    if _cached_openapi is None:
        _cached_openapi = {
            "openapi": "3.1.0",
            "info": {"title": "Forum Platform Public API", "version": "1.1.0"},
        }
    return _cached_openapi


class StatelessCookieJar(CookieJar):
    """Stateless cookie jar to prevent cross-request cookie leakage on shared gateway client."""

    def extract_cookies(self, response: object, request: object) -> None:
        pass

    def set_cookie(self, cookie: object) -> None:
        pass


# Shared HTTP client for connection pooling
http_client: httpx.AsyncClient | None = None
router = GatewayRouter(gateway_settings)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    global http_client
    limits = httpx.Limits(max_keepalive_connections=50, max_connections=200)
    timeouts = httpx.Timeout(
        connect=gateway_settings.connect_timeout_seconds,
        read=gateway_settings.request_timeout_seconds,
        write=gateway_settings.request_timeout_seconds,
        pool=5.0,
    )
    http_client = httpx.AsyncClient(limits=limits, timeout=timeouts, cookies=StatelessCookieJar())
    yield
    await http_client.aclose()
    http_client = None
    await authenticator.close()


app = FastAPI(
    title="Forum Platform Public API",
    version="1.1.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

setup_metrics_endpoint(app, metrics_registry)


def cors_middleware_options(
    settings: GatewaySettings = gateway_settings,
) -> dict[str, object] | None:
    """Return hardened CORS options, or ``None`` when no origin is allowlisted."""
    if not settings.cors_allowed_origins:
        return None
    return {
        "allow_origins": list(settings.cors_allowed_origins),
        "allow_credentials": True,
        "allow_methods": ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
        "allow_headers": ["Authorization", "Content-Type", "X-CSRF-Token", "X-Request-ID"],
        "expose_headers": ["X-Request-ID"],
    }


_cors_options = cors_middleware_options()
if _cors_options is not None:
    app.add_middleware(CORSMiddleware, **_cors_options)  # type: ignore[arg-type]


def custom_openapi() -> dict:
    return load_canonical_openapi()


app.openapi = custom_openapi


@app.get("/health/live", tags=["Health"])
async def liveness() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["Health"])
async def readiness() -> Response:
    if http_client is None:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "degraded", "client": "uninitialized"},
        )
    return JSONResponse(status_code=status.HTTP_200_OK, content={"status": "ready"})


@app.api_route(
    "/api/v1/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    include_in_schema=False,
)
async def gateway_proxy(request: Request, path: str) -> Response:
    request_id = get_or_generate_request_id(request)
    route = router.resolve(path)

    if route is None:
        return JSONResponse(
            status_code=404,
            headers={"X-Request-ID": request_id},
            content={
                "error": {
                    "code": "ROUTE_NOT_FOUND",
                    "message": f"No service registered for route: /api/v1/{path}",
                    "details": [],
                    "request_id": request_id,
                }
            },
        )

    if http_client is None:
        return JSONResponse(
            status_code=503,
            headers={"X-Request-ID": request_id},
            content={
                "error": {
                    "code": "GATEWAY_UNAVAILABLE",
                    "message": "Gateway client not ready.",
                    "details": [],
                    "request_id": request_id,
                }
            },
        )

    target_url = f"{route.target_base_url}{route.upstream_path}"
    if gateway_rate_limiter is not None and not gateway_rate_limiter.is_allowed(
        get_client_ip(request, gateway_settings.trusted_proxies)
    ):
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"X-Request-ID": request_id},
            content={
                "error": {
                    "code": "RATE_LIMITED",
                    "message": "Too many requests. Please try again later.",
                    "details": [],
                    "request_id": request_id,
                }
            },
        )

    extra_headers: dict[str, str] = {}
    if gateway_settings.auth_mode != "cookie" and not is_public_path(path):
        try:
            extra_headers = await authenticator.upstream_headers(request, route.service_name)
        except GatewayAuthError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                headers={"X-Request-ID": request_id},
                content={
                    "error": {
                        "code": exc.code,
                        "message": exc.message,
                        "details": [],
                        "request_id": request_id,
                    }
                },
            )

    return await forward_request(
        client=http_client,
        request=request,
        target_url=target_url,
        request_id=request_id,
        extra_headers=extra_headers,
    )


# --- Frontend Client Serving (DEC / Task 019) ---
if FRONTEND_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

if FRONTEND_BUILD_DIR.is_dir():
    app.mount(
        "/assets",
        StaticFiles(directory=str(FRONTEND_BUILD_DIR / "assets")),
        name="frontend-assets",
    )


def frontend_index() -> Path:
    """Prefer the React build; keep the original UI available before it is built."""
    react_index = FRONTEND_BUILD_DIR / "index.html"
    if react_index.is_file():
        return react_index
    return FRONTEND_DIR / "index.html"


@app.get("/", include_in_schema=False)
async def serve_index() -> Response:
    index_file = frontend_index()
    if index_file.is_file():
        return FileResponse(str(index_file))
    return JSONResponse({"status": "ok", "message": "Forum Platform Gateway"})


@app.get("/{path:path}", include_in_schema=False)
async def serve_frontend_route(path: str) -> Response:
    """Let client-side routes such as /threads/{id} load on direct navigation."""
    index_file = frontend_index()
    if index_file.is_file() and FRONTEND_BUILD_DIR.joinpath("index.html").is_file():
        return FileResponse(str(index_file))
    return JSONResponse({"detail": "Not Found"}, status_code=404)
