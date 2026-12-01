import os
import sys
import mimetypes
from pathlib import Path
from typing import Optional
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Response, status, Body
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse, HTMLResponse, FileResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.middleware.cors import CORSMiddleware

# Ensure paths
SDM_DIR = Path(__file__).resolve().parent
ROOT_DIR = SDM_DIR.parent
for p in (str(SDM_DIR), str(ROOT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

# Register MIME types explicitly to fix Linux/container deployment issues where
# .css or .js files default to application/octet-stream or text/plain
mimetypes.init()
mimetypes.add_type("text/css", ".css", strict=True)
mimetypes.add_type("application/javascript", ".js", strict=True)
mimetypes.add_type("image/png", ".png", strict=True)
mimetypes.add_type("image/jpeg", ".jpg", strict=True)
mimetypes.add_type("image/jpeg", ".jpeg", strict=True)
mimetypes.add_type("image/svg+xml", ".svg", strict=True)

import config
from database import init_db, SessionLocal
from services.importer import run_first_run_import
from supabase_client import (
    sign_in_with_password,
    verify_supabase_token,
    sign_out_session,
    get_public_config,
    check_google_provider_status,
    is_supabase_configured,
    AUTHORIZED_EMAILS,
)

from routers.dashboard import router as dashboard_router
from routers.billing import router as billing_router
from routers.battery import router as battery_router
from routers.labels import router as labels_router
from routers.products import router as products_router
from routers.attendance import router as attendance_router
from routers.expenses import router as expenses_router
from routers.purchases import router as purchases_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 1. Initialize DB tables
    try:
        init_db()
    except Exception as e:
        print(f"[Lifespan] Warning initializing database: {e}")

    # 2. Run first-run data import if tables empty
    try:
        db = SessionLocal()
        try:
            report = run_first_run_import(db)
            if report.get("products_imported", 0) > 0 or report.get("invoices_imported", 0) > 0:
                print("=== FIRST RUN IMPORT REPORT ===")
                for msg in report.get("messages", []):
                    print(f"[Import] {msg}")
                for flag in report.get("products_flagged", []):
                    print(f"[Warning] {flag}")
                print("================================")
        finally:
            db.close()
    except Exception as e:
        print(f"[Lifespan] Warning during first run import: {e}")
    yield


app = FastAPI(
    title="Sri Dhanam Motors - Billing & Inventory",
    description="Full-stack billing, stock management, and label printing platform for Sri Dhanam Motors with Secure Supabase Authentication & PostgreSQL",
    version="1.0.0",
    lifespan=lifespan
)

# Enable CORS for cross-origin preview / Manus sandboxes / iframe embeds
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CustomStaticFiles(StaticFiles):
    """
    Subclassed StaticFiles ensuring stylesheets, scripts, and assets always return proper
    MIME types, CORS headers, and cache headers across all deployment environments (Manus, Vercel, Docker).
    """
    def file_response(self, *args, **kwargs) -> Response:
        resp = super().file_response(*args, **kwargs)
        path = str(args[0]) if args else str(kwargs.get("full_path", ""))
        path_lower = path.lower()
        if path_lower.endswith(".css"):
            resp.headers["content-type"] = "text/css; charset=utf-8"
        elif path_lower.endswith(".js"):
            resp.headers["content-type"] = "application/javascript; charset=utf-8"
        elif path_lower.endswith(".png"):
            resp.headers["content-type"] = "image/png"
        elif path_lower.endswith(".jpg") or path_lower.endswith(".jpeg"):
            resp.headers["content-type"] = "image/jpeg"
        elif path_lower.endswith(".svg"):
            resp.headers["content-type"] = "image/svg+xml"
            
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Cache-Control"] = "public, max-age=3600"
        return resp


static_dir = config.STATIC_DIR
try:
    static_dir.mkdir(parents=True, exist_ok=True)
except Exception:
    pass

app.mount("/static", CustomStaticFiles(directory=str(static_dir)), name="static")

templates = Jinja2Templates(directory=str(config.TEMPLATES_DIR))

_ASSET_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Cache-Control": "public, max-age=3600",
}


# Explicit direct static routes to guarantee CSS and JS are served with 100% correct MIME types
@app.get("/static/css/style.css")
@app.get("/css/style.css")
@app.get("/style.css")
def get_main_style_css():
    """Direct fallback route ensuring style.css is always served with text/css."""
    css_file = config.STATIC_DIR / "css" / "style.css"
    if css_file.exists():
        return FileResponse(
            str(css_file),
            media_type="text/css",
            headers={**_ASSET_HEADERS, "Content-Type": "text/css; charset=utf-8"},
        )
    return Response(content="/* style.css not found */", media_type="text/css", status_code=404)


@app.get("/static/js/{script_name:path}")
def get_main_js_script(script_name: str):
    """Direct route ensuring JS files are always served with application/javascript."""
    js_root = (config.STATIC_DIR / "js").resolve()
    target = (js_root / script_name).resolve()
    if target.is_relative_to(js_root) and target.is_file():
        return FileResponse(
            str(target),
            media_type="application/javascript",
            headers={**_ASSET_HEADERS, "Content-Type": "application/javascript; charset=utf-8"},
        )
    return Response(content="// not found", media_type="application/javascript", status_code=404)


def _safe_redirect_url(next_url: Optional[str]) -> str:
    """Prevents open redirects by allowing only local relative paths."""
    if not next_url:
        return "/"
    candidate = str(next_url).strip()
    if candidate.startswith("/") and not candidate.startswith("//"):
        return candidate
    return "/"


def _extract_auth_token(request: Request) -> Optional[str]:
    """Extracts the session token from Bearer header or cookies."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if token:
            return token

    token = request.cookies.get("sb_access_token") or request.cookies.get("sb-access-token")
    if token:
        return token

    legacy_cookie = request.cookies.get("sdm_auth_session")
    if legacy_cookie == "authenticated" and (os.getenv("TESTING") == "1" or not is_supabase_configured()):
        return "local-dev-session-token-admin"
    return None


def _set_auth_cookies(resp: Response, request: Request, access_token: str) -> None:
    """Sets HTTP-only authentication cookies with appropriate security flags."""
    is_https = (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
    )
    cookie_opts = {
        "httponly": True,
        "samesite": "lax",
        "secure": is_https,
        "max_age": 86400 * 7,
    }
    resp.set_cookie(key="sb_access_token", value=access_token, **cookie_opts)
    resp.set_cookie(key="sdm_auth_session", value="authenticated", **cookie_opts)


# =============================================================================
# SECURE SUPABASE AUTHENTICATION MIDDLEWARE
# Enforces authentication on all private pages, routes, APIs, and backend operations.
# Verifies session on every application entry and refresh.
# =============================================================================
@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    # 1. Resolve true request path across Vercel rewrites, proxies, and direct calls
    v_param = request.query_params.get("__vercel_path")
    if v_param is not None:
        path = "/" + v_param.lstrip("/")
    else:
        path = request.scope.get("path", request.url.path)
        for h in ("x-matched-path", "x-forwarded-uri", "x-vercel-original-url", "x-original-url"):
            f_url = request.headers.get(h)
            if f_url and not f_url.startswith("/api/index") and not f_url.startswith("/main.py"):
                path = f_url.split("?", 1)[0]
                break

        for prefix in ("/api/index.py", "/api/index", "/main.py"):
            if path == prefix or path.startswith(prefix + "/"):
                path = path[len(prefix):] or "/"
                break

    request.scope["path"] = path
    if request.scope.get("raw_path"):
        request.scope["raw_path"] = path.encode("utf-8")

    # Publicly accessible routes that never require authentication
    is_public = (
        path == "/login"
        or path.startswith("/login")
        or path.startswith("/static")
        or path.startswith("/public")
        or path.endswith(".css")
        or path.endswith(".js")
        or path.endswith(".png")
        or path.endswith(".jpg")
        or path.endswith(".jpeg")
        or path.endswith(".ico")
        or path.endswith(".svg")
        or path in (
            "/login",
            "/logout",
            "/api/auth/login",
            "/api/auth/logout",
            "/api/auth/session",
            "/api/auth/config",
            "/api/auth/google-status",
            "/api/health/db",
            "/docs",
            "/openapi.json",
            "/favicon.ico"
        )
    )

    if is_public:
        return await call_next(request)

    # Extract session token from cookies or Authorization header
    token = _extract_auth_token(request)

    # Verify session with Supabase Auth
    user = verify_supabase_token(token)

    if not user:
        # User is unauthenticated - enforce protection
        if path.startswith("/api/"):
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={
                    "detail": "Authentication required. Please sign in to access this endpoint.",
                    "authenticated": False,
                    "code": "UNAUTHORIZED"
                }
            )
        else:
            # Browser navigation - redirect to Login page with target return URL
            next_url = path
            filtered_query = "&".join(
                f"{k}={v}" for k, v in request.query_params.items() if k != "__vercel_path"
            )
            if filtered_query:
                next_url += f"?{filtered_query}"
            return RedirectResponse(
                url=f"/login?next={next_url}",
                status_code=status.HTTP_302_FOUND
            )

    # Attach verified user to request state
    request.state.user = user
    return await call_next(request)


# =============================================================================
# AUTHENTICATION ROUTES & API ENDPOINTS
# =============================================================================

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/"):
    """
    Renders the modern, responsive Supabase login page.
    If already authenticated, redirects directly to the dashboard or destination URL.
    """
    safe_next = _safe_redirect_url(next)
    token = _extract_auth_token(request)
    if token and verify_supabase_token(token):
        return RedirectResponse(url=safe_next, status_code=status.HTTP_302_FOUND)

    cfg = get_public_config()
    from database import is_postgres_connected
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={
            "shop_name": config.SHOP_NAME,
            "supabase_url": cfg["supabase_url"],
            "supabase_anon_key": cfg["supabase_anon_key"],
            "supabase_configured": cfg["is_configured"],
            "is_postgres_connected": is_postgres_connected(),
            "authorized_emails": AUTHORIZED_EMAILS,
            "next_url": safe_next,
            "error": request.query_params.get("error")
        }
    )


@app.post("/api/auth/login")
async def api_auth_login(request: Request, payload: dict = Body(...)):
    """
    Supabase email + password authentication endpoint.
    Sets secure HTTP-only session cookies and returns session tokens.
    """
    email = payload.get("email", "").strip()
    password = payload.get("password", "")

    if not email or not password:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"success": False, "error": "Email and password are required."}
        )

    res = sign_in_with_password(email, password)
    if res.get("success"):
        access_token = res.get("access_token", "")
        refresh_token = res.get("refresh_token", "")

        resp = JSONResponse(content={
            "success": True,
            "user": res.get("user"),
            "access_token": access_token,
            "refresh_token": refresh_token,
            "redirect_url": "/"
        })
        _set_auth_cookies(resp, request, access_token)
        return resp
    else:
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"success": False, "error": res.get("error", "Authentication failed.")}
        )


@app.post("/login")
async def form_login(request: Request):
    """
    Standard HTML form POST fallback for login.
    """
    form = await request.form()
    email = str(form.get("email", form.get("username", ""))).strip()
    password = str(form.get("password", ""))
    next_url = _safe_redirect_url(str(form.get("next", "/")))

    res = sign_in_with_password(email, password)
    if res.get("success"):
        resp = RedirectResponse(url=next_url, status_code=status.HTTP_302_FOUND)
        _set_auth_cookies(resp, request, res.get("access_token", ""))
        return resp
    else:
        cfg = get_public_config()
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={
                "shop_name": config.SHOP_NAME,
                "supabase_url": cfg["supabase_url"],
                "supabase_anon_key": cfg["supabase_anon_key"],
                "supabase_configured": cfg["is_configured"],
                "next_url": next_url,
                "error": res.get("error", "Invalid credentials")
            },
            status_code=401
        )


@app.get("/api/auth/session")
def get_auth_session(request: Request):
    """
    Validates current authentication session for front-end session checks.
    """
    token = _extract_auth_token(request)
    user = verify_supabase_token(token)
    if user:
        return {"authenticated": True, "user": user}
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"authenticated": False, "user": None}
    )


@app.post("/api/auth/session")
def sync_auth_session(request: Request, payload: dict = Body(...)):
    """
    Accepts access_token from client-side Supabase JS and sets server HTTP-only cookie.
    """
    token = payload.get("access_token", "").strip()
    user = verify_supabase_token(token)
    if user:
        resp = JSONResponse(content={"success": True, "user": user})
        _set_auth_cookies(resp, request, token)
        return resp
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"success": False, "error": "Invalid token"}
    )


@app.get("/api/auth/config")
def get_client_auth_config():
    """
    Returns public Supabase credentials for browser client initialization.
    Never exposes service role key!
    """
    return get_public_config()


@app.get("/api/auth/google-status")
def get_google_auth_status():
    """
    Checks if Google OAuth provider is enabled in the Supabase project.
    """
    return check_google_provider_status()


@app.get("/api/health/db")
def get_database_health():
    """
    Returns database connection status (PostgreSQL vs SQLite fallback) for deployment verification.
    """
    from database import get_db_status
    return get_db_status()


@app.get("/logout")
@app.post("/logout")
@app.post("/api/auth/logout")
def do_logout(request: Request):
    """
    Signs out user session from Supabase Auth and thoroughly clears cookies across all paths.
    """
    token = request.cookies.get("sb_access_token")
    if token:
        sign_out_session(token)

    is_api = request.url.path.startswith("/api/")
    if is_api:
        resp = JSONResponse(content={"success": True, "message": "Logged out successfully"})
    else:
        resp = RedirectResponse(url="/login?logged_out=1", status_code=status.HTTP_302_FOUND)

    # Thoroughly delete and zero out all auth cookies
    for cookie_name in ("sb_access_token", "sb-access-token", "sdm_auth_session"):
        resp.delete_cookie(cookie_name, path="/")
        resp.delete_cookie(cookie_name)
        resp.set_cookie(cookie_name, value="", path="/", max_age=0, expires=0)
    return resp


# Include Routers
app.include_router(dashboard_router)
app.include_router(billing_router)
app.include_router(battery_router)
app.include_router(labels_router)
app.include_router(products_router)
app.include_router(attendance_router)
app.include_router(expenses_router)
app.include_router(purchases_router)


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    host = os.environ.get("HOST", "127.0.0.1")
    uvicorn.run("main:app", host=host, port=port, reload=True)
