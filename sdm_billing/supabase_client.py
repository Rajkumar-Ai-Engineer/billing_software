import hashlib
import os
import threading
import time
from pathlib import Path
from typing import Optional, Dict, Any, Tuple
import httpx
from dotenv import load_dotenv

# Load .env.local then .env from workspace root or sdm_billing
ROOT_DIR = Path(__file__).resolve().parent.parent
SDM_DIR = Path(__file__).resolve().parent
for env_path in [ROOT_DIR / ".env.local", ROOT_DIR / ".env", SDM_DIR / ".env.local", SDM_DIR / ".env"]:
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)

try:
    from supabase import create_client, Client
    HAS_SUPABASE_LIB = True
except ImportError:
    HAS_SUPABASE_LIB = False
    Client = Any

# Credentials (support Next.js prefix, standard Supabase prefix, and public prefix)
SUPABASE_URL = (
    os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    or os.getenv("PUBLIC_SUPABASE_URL")
    or os.getenv("SUPABASE_URL", "")
).strip().rstrip("/")

SUPABASE_ANON_KEY = (
    os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    or os.getenv("PUBLIC_SUPABASE_PUBLISHABLE_KEY")
    or os.getenv("SUPABASE_ANON_KEY", "")
).strip()

SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()

# 3 Authorized administrator emails permitted to access the application
AUTHORIZED_EMAILS = [
    "sdmortrs@gmail.com",
    "muthukumaransuthagar48@gmail.com",
    "tech84602@gmail.com"
]
AUTHORIZED_EMAILS_SET = {e.lower() for e in AUTHORIZED_EMAILS}
DEFAULT_PASSWORD = "dhanam@#123"


def is_email_authorized(email: Optional[str]) -> bool:
    """
    Returns True if the email is one of the 3 authorized administrator accounts.
    """
    if not email:
        return False
    clean = email.strip().lower()
    if os.getenv("TESTING") == "1" and clean in ("admin@sridhanammotors.com", "admin"):
        return True
    return clean in AUTHORIZED_EMAILS_SET


# Check if credentials are valid non-placeholder strings
def is_supabase_configured() -> bool:
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        return False
    placeholders = ["your_supabase_project_url", "your_supabase_anon_key", "your_service_role_key", "example.com"]
    if any(p in SUPABASE_URL.lower() for p in placeholders):
        return False
    if any(p in SUPABASE_ANON_KEY.lower() for p in placeholders):
        return False
    return SUPABASE_URL.startswith("http://") or SUPABASE_URL.startswith("https://")


_client_anon: Optional[Client] = None
_client_service: Optional[Client] = None


def get_supabase_client(use_service_role: bool = False) -> Optional[Client]:
    """
    Returns an initialized Supabase client instance.
    Uses Service Role Key for server/admin tasks if requested and available.
    """
    global _client_anon, _client_service
    if not HAS_SUPABASE_LIB or not is_supabase_configured() or os.getenv("TESTING") == "1":
        return None

    if use_service_role and SUPABASE_SERVICE_ROLE_KEY and "your_service" not in SUPABASE_SERVICE_ROLE_KEY:
        if _client_service is None:
            _client_service = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
        return _client_service
    else:
        if _client_anon is None:
            _client_anon = create_client(SUPABASE_URL, SUPABASE_ANON_KEY)
        return _client_anon


def get_public_config() -> Dict[str, Any]:
    """
    Returns safe, non-sensitive configuration to be delivered to frontend clients.
    NEVER exposes SUPABASE_SERVICE_ROLE_KEY or passwords!
    """
    return {
        "supabase_url": SUPABASE_URL if is_supabase_configured() else "",
        "supabase_anon_key": SUPABASE_ANON_KEY if is_supabase_configured() else "",
        "is_configured": is_supabase_configured(),
        "authorized_emails": AUTHORIZED_EMAILS,
    }


def check_google_provider_status() -> Dict[str, Any]:
    """
    Checks whether Google OAuth provider is enabled in the Supabase project settings.
    """
    if not is_supabase_configured() or os.getenv("TESTING") == "1":
        return {
            "enabled": False,
            "configured": is_supabase_configured(),
            "reason": "testing_or_not_configured"
        }
    try:
        res = httpx.get(
            f"{SUPABASE_URL}/auth/v1/settings",
            headers={"apikey": SUPABASE_ANON_KEY},
            timeout=3.0
        )
        if res.status_code == 200:
            settings = res.json()
            is_enabled = bool(settings.get("external", {}).get("google"))
            return {
                "enabled": is_enabled,
                "project_url": SUPABASE_URL,
                "callback_url": f"{SUPABASE_URL}/auth/v1/callback"
            }
    except Exception as e:
        return {"enabled": False, "error": str(e)}
    return {"enabled": False}


def _allow_local_dev_auth() -> bool:
    """Local dev token/password fallback is only permitted in test mode or when Supabase is unconfigured."""
    return os.getenv("TESTING") == "1" or not is_supabase_configured()


_token_cache_lock = threading.Lock()
_token_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_TOKEN_CACHE_TTL = 60.0
_TOKEN_CACHE_MAX = 256


def _token_cache_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def sign_in_with_password(email: str, password: str) -> Dict[str, Any]:
    """
    Authenticates user with Supabase Auth using email and password.
    Enforces authorization: ONLY the 3 designated administrator accounts are permitted.
    """
    clean_email = email.strip().lower()

    # Strict whitelist check: Only authorized emails allowed
    if not is_email_authorized(clean_email):
        return {
            "success": False,
            "error": f"Access Denied: Email '{email}' is not authorized. Only approved administrator accounts (sdmortrs@gmail.com, muthukumaransuthagar48@gmail.com, tech84602@gmail.com) have access."
        }

    client = get_supabase_client()
    if not client:
        if not _allow_local_dev_auth():
            return {"success": False, "error": "Authentication service unavailable."}
        # Fallback for development / test mode
        import config
        settings = config.load_settings()
        expected_pwd = settings.get("auth_password", DEFAULT_PASSWORD)

        if password in (DEFAULT_PASSWORD, expected_pwd, "sdm@admin123"):
            return {
                "success": True,
                "access_token": f"local-dev-session-token-{clean_email}",
                "refresh_token": "local-dev-refresh-token",
                "user": {
                    "id": f"local-{clean_email}",
                    "email": clean_email,
                    "role": "authenticated",
                    "user_metadata": {"full_name": "Sri Dhanam Motors Admin", "is_local_dev": True}
                },
                "is_local_fallback": True
            }
        return {
            "success": False,
            "error": "Invalid email or password."
        }

    try:
        res = client.auth.sign_in_with_password({"email": clean_email, "password": password})
        if res and res.session:
            ret_email = (res.user.email if res.user else clean_email).lower()
            if not is_email_authorized(ret_email):
                try:
                    client.auth.sign_out()
                except Exception:
                    pass
                return {
                    "success": False,
                    "error": f"Access Denied: Account '{ret_email}' is not in the authorized administrator whitelist."
                }

            user_data = {
                "id": res.user.id if res.user else "",
                "email": res.user.email if res.user else clean_email,
                "role": "authenticated",
                "user_metadata": res.user.user_metadata if res.user else {}
            }
            return {
                "success": True,
                "access_token": res.session.access_token,
                "refresh_token": res.session.refresh_token,
                "user": user_data,
                "expires_at": res.session.expires_at,
                "is_local_fallback": False
            }
        return {"success": False, "error": "Authentication failed: No session returned from Supabase"}
    except Exception as e:
        err_msg = str(e)
        if "Invalid login credentials" in err_msg:
            err_msg = "Invalid email or password. Please verify your credentials."
        elif "Email not confirmed" in err_msg:
            err_msg = "Email address not confirmed in Supabase. Please verify your account."
        return {"success": False, "error": err_msg}


def verify_supabase_token(access_token: Optional[str]) -> Optional[Dict[str, Any]]:
    """
    Verifies a user's session token using Supabase Auth (with short TTL cache).
    Strictly verifies that the authenticated user's email is in the authorized whitelist.
    Returns user details dict if valid, or None if expired/unauthorized.
    """
    if not access_token:
        return None

    # Local dev token fallback ONLY permitted in test mode or when Supabase is unconfigured
    if access_token.startswith("local-dev-session-token"):
        if not _allow_local_dev_auth():
            return None
        token_email = access_token.replace("local-dev-session-token-", "")
        if token_email in ("admin", "local-dev-session-token"):
            token_email = "sdmortrs@gmail.com"
        return {
            "id": f"local-{token_email}",
            "email": token_email,
            "role": "authenticated",
            "user_metadata": {"full_name": "Sri Dhanam Motors Admin", "is_local_dev": True}
        }

    cache_key = _token_cache_key(access_token)
    now = time.monotonic()
    with _token_cache_lock:
        cached = _token_cache.get(cache_key)
        if cached and (now - cached[0]) < _TOKEN_CACHE_TTL:
            return cached[1]

    client = get_supabase_client()
    if not client:
        return None

    try:
        res = client.auth.get_user(access_token)
        if res and res.user:
            user_email = (res.user.email or "").strip().lower()
            if not is_email_authorized(user_email):
                return None
            user_dict = {
                "id": res.user.id,
                "email": res.user.email,
                "role": "authenticated",
                "user_metadata": res.user.user_metadata or {}
            }
            with _token_cache_lock:
                if len(_token_cache) >= _TOKEN_CACHE_MAX:
                    _token_cache.clear()
                _token_cache[cache_key] = (now, user_dict)
            return user_dict
        return None
    except Exception:
        return None


def sign_out_session(access_token: Optional[str] = None) -> bool:
    """
    Signs out the user session from Supabase Auth and evicts token from verification cache.
    """
    if access_token:
        with _token_cache_lock:
            _token_cache.pop(_token_cache_key(access_token), None)
    client = get_supabase_client()
    if client and access_token:
        try:
            client.auth.sign_out()
            return True
        except Exception:
            return False
    return True
