"""SalePK Tracker HTTP server: REST API + Auth + Owner Admin Controls + Rate Limiting + Security Headers."""

import argparse
import hmac
import json
import mimetypes
import os
import re
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from config import (
    ADMIN_API_KEY,
    ALLOWED_ORIGINS,
    DB_PATH,
    HOST,
    MAX_JSON_BODY_BYTES,
    PORT,
    RATE_LIMIT_API_MAX,
    RATE_LIMIT_AUTH_MAX,
    RATE_LIMIT_WINDOW_SECONDS,
    STATIC_DIR,
    SYNC_INTERVAL_MINUTES,
)
from db import (
    authenticate_user,
    create_alert,
    create_manual_deal,
    create_session,
    create_user,
    delete_alert,
    delete_deal,
    delete_session,
    get_admin_overview,
    get_brands_summary,
    get_sync_logs,
    get_user_by_token,
    init_db,
    list_alerts,
    list_users_admin,
    query_deals,
    toggle_saved_deal,
)
from scraper import SyncScheduler, sync_all_brands

TEXT_MIME_PREFIXES = ("text/", "application/json", "application/javascript", "application/manifest+json")

CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' https: data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


class RateLimiter:
    """Thread-safe in-memory sliding window rate limiter."""

    def __init__(self, window_seconds: int = RATE_LIMIT_WINDOW_SECONDS):
        self.window = max(1, int(window_seconds))
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, max_requests: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                retry_after = max(1, int(self.window - (now - bucket[0])) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0


def make_handler(
    db_path: str,
    scheduler: SyncScheduler | None = None,
    auth_rate_limit: int = RATE_LIMIT_AUTH_MAX,
    api_rate_limit: int = RATE_LIMIT_API_MAX,
    rate_window_seconds: int = RATE_LIMIT_WINDOW_SECONDS,
):
    limiter = RateLimiter(window_seconds=rate_window_seconds)

    class SalePKHandler(BaseHTTPRequestHandler):
        server_version = "SalePK"
        sys_version = ""

        def version_string(self) -> str:
            return "SalePK"

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            print(f"[SalePK] {self.address_string()} - {format % args}")

        def _client_ip(self) -> str:
            forwarded = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            return forwarded or self.client_address[0]

        def _send_security_headers(self, no_store: bool = False) -> None:
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
            self.send_header("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
            self.send_header("Content-Security-Policy", CSP_HEADER)
            if no_store:
                self.send_header("Cache-Control", "no-store")
            if ALLOWED_ORIGINS:
                self.send_header("Access-Control-Allow-Origin", ALLOWED_ORIGINS)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Admin-Key")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")

        def _send_json(self, status: int, data: dict | list, extra_headers: dict[str, str] | None = None, no_store: bool = False) -> None:
            body = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._send_security_headers(no_store=no_store)
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _check_rate_limit(self, bucket: str, limit: int) -> bool:
            ok, retry_after = limiter.allow(f"{bucket}:{self._client_ip()}", limit)
            if not ok:
                self._send_json(
                    429,
                    {"error": "Too many requests. Please wait and try again."},
                    extra_headers={"Retry-After": str(retry_after)},
                    no_store=True,
                )
            return ok

        def _read_json(self) -> tuple[dict | None, int | None]:
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                return None, 400
            if length < 0:
                return None, 400
            if length > MAX_JSON_BODY_BYTES:
                return None, 413
            if length == 0:
                return {}, None
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict):
                    return None, 400
                return parsed, None
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None, 400

        def _bearer_token(self) -> str | None:
            auth = self.headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                return auth[7:].strip()
            return None

        def _current_user(self) -> dict | None:
            return get_user_by_token(self._bearer_token(), db_path=db_path)

        def _is_admin_request(self) -> tuple[bool, dict | None]:
            header_key = (self.headers.get("X-Admin-Key") or "").strip()
            if ADMIN_API_KEY and header_key and hmac.compare_digest(header_key, ADMIN_API_KEY):
                return True, None
            user = self._current_user()
            if user and user.get("role") == "admin":
                return True, user
            return False, user

        def _require_admin(self) -> bool:
            ok, user = self._is_admin_request()
            if ok:
                return True
            if not user:
                self._send_json(401, {"error": "Owner login required."}, no_store=True)
            else:
                self._send_json(403, {"error": "Only the app owner/admin can perform this action."}, no_store=True)
            return False

        def do_OPTIONS(self) -> None:  # noqa: N802
            if not ALLOWED_ORIGINS:
                return self._send_json(403, {"error": "Cross-origin requests disabled."})
            self._send_json(200, {"ok": True})

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path.startswith("/api/") and path != "/api/health":
                if not self._check_rate_limit("api", api_rate_limit):
                    return

            def qval(key: str, default: str = "") -> str:
                vals = qs.get(key)
                return vals[0] if vals else default

            if path == "/api/health":
                return self._send_json(200, {"ok": True, "service": "SalePK Tracker"})

            if path == "/api/auth/me":
                user = self._current_user()
                if not user:
                    return self._send_json(401, {"error": "Not authenticated"}, no_store=True)
                return self._send_json(200, {"user": user}, no_store=True)

            if path == "/api/brands":
                return self._send_json(200, {"brands": get_brands_summary(db_path=db_path)})

            if path == "/api/deals":
                user = self._current_user()
                try:
                    min_discount = int(qval("min_discount", "0") or 0)
                except ValueError:
                    min_discount = 0
                max_price_raw = qval("max_price", "")
                try:
                    max_price = float(max_price_raw) if max_price_raw else None
                except ValueError:
                    max_price = None

                deals = query_deals(
                    brand=qval("brand"),
                    category=qval("category"),
                    gender=qval("gender"),
                    min_discount=min_discount,
                    max_price=max_price,
                    city=qval("city"),
                    q=qval("q"),
                    sort=qval("sort", "discount_desc"),
                    saved_only=qval("saved_only") in ("1", "true"),
                    user_id=user["id"] if user else None,
                    db_path=db_path,
                )
                return self._send_json(200, {"count": len(deals), "deals": deals})

            if path == "/api/saved":
                user = self._current_user()
                if not user:
                    return self._send_json(401, {"error": "Login required"}, no_store=True)
                deals = query_deals(saved_only=True, user_id=user["id"], db_path=db_path)
                return self._send_json(200, {"count": len(deals), "deals": deals}, no_store=True)

            if path == "/api/alerts":
                user = self._current_user()
                if not user:
                    return self._send_json(401, {"error": "Login required"}, no_store=True)
                return self._send_json(200, {"alerts": list_alerts(user["id"], db_path=db_path)}, no_store=True)

            if path == "/api/sync/status":
                return self._send_json(
                    200,
                    {
                        "is_running": bool(scheduler.is_running) if scheduler else False,
                        "last_run_at": scheduler.last_run_at if scheduler else None,
                        "logs": get_sync_logs(limit=25, db_path=db_path),
                    },
                    no_store=True,
                )

            if path == "/api/admin/overview":
                if not self._require_admin():
                    return
                return self._send_json(200, get_admin_overview(db_path=db_path), no_store=True)

            if path == "/api/admin/users":
                if not self._require_admin():
                    return
                return self._send_json(200, {"users": list_users_admin(db_path=db_path)}, no_store=True)

            return self._serve_static(path)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path in ("/api/auth/login", "/api/auth/register"):
                if not self._check_rate_limit("auth", auth_rate_limit):
                    return
            elif path == "/api/sync":
                if not self._check_rate_limit("sync", 6):
                    return
            elif path.startswith("/api/"):
                if not self._check_rate_limit("api", api_rate_limit):
                    return

            body, err_status = self._read_json()
            if err_status == 413:
                return self._send_json(413, {"error": "Request body too large."}, no_store=True)
            if err_status is not None or body is None:
                return self._send_json(400, {"error": "Invalid JSON body"}, no_store=True)

            if path == "/api/auth/register":
                try:
                    user = create_user(
                        name=str(body.get("name", "")),
                        email=str(body.get("email", "")),
                        password=str(body.get("password", "")),
                        db_path=db_path,
                    )
                except ValueError as exc:
                    return self._send_json(400, {"error": str(exc)}, no_store=True)
                token = create_session(user["id"], db_path=db_path)
                return self._send_json(201, {"token": token, "user": user}, no_store=True)

            if path == "/api/auth/login":
                user = authenticate_user(
                    email=str(body.get("email", "")),
                    password=str(body.get("password", "")),
                    db_path=db_path,
                )
                if not user:
                    return self._send_json(401, {"error": "Invalid email or password"}, no_store=True)
                token = create_session(user["id"], db_path=db_path)
                return self._send_json(200, {"token": token, "user": user}, no_store=True)

            if path == "/api/auth/logout":
                token = self._bearer_token()
                if token:
                    delete_session(token, db_path=db_path)
                return self._send_json(200, {"ok": True}, no_store=True)

            if path == "/api/sync":
                if not self._require_admin():
                    return
                if scheduler:
                    started = scheduler.trigger_once_async()
                    if not started:
                        return self._send_json(409, {"error": "A sync is already running."}, no_store=True)
                    return self._send_json(202, {"ok": True, "message": "Live sync started in background."}, no_store=True)
                results = sync_all_brands(db_path=db_path)
                return self._send_json(200, {"ok": True, "results": results}, no_store=True)

            if path == "/api/admin/deals":
                if not self._require_admin():
                    return
                try:
                    deal = create_manual_deal(body, db_path=db_path)
                except ValueError as exc:
                    return self._send_json(400, {"error": str(exc)}, no_store=True)
                return self._send_json(201, {"deal": deal}, no_store=True)

            saved_match = re.fullmatch(r"/api/saved/(\d+)", path)
            if saved_match:
                user = self._current_user()
                if not user:
                    return self._send_json(401, {"error": "Login required"}, no_store=True)
                deal_id = int(saved_match.group(1))
                ok = toggle_saved_deal(user["id"], deal_id, True, db_path=db_path)
                if not ok:
                    return self._send_json(404, {"error": "Deal not found"}, no_store=True)
                return self._send_json(200, {"ok": True, "deal_id": deal_id, "saved": True}, no_store=True)

            if path == "/api/alerts":
                user = self._current_user()
                if not user:
                    return self._send_json(401, {"error": "Login required"}, no_store=True)
                try:
                    min_discount = int(body.get("min_discount", 20))
                except (TypeError, ValueError):
                    min_discount = 20
                alert = create_alert(
                    user_id=user["id"],
                    brand=str(body.get("brand", "")),
                    category=str(body.get("category", "")),
                    min_discount=min_discount,
                    city=str(body.get("city", "")),
                    db_path=db_path,
                )
                return self._send_json(201, {"alert": alert}, no_store=True)

            return self._send_json(404, {"error": "Not found"})

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path.startswith("/api/") and not self._check_rate_limit("api", api_rate_limit):
                return

            admin_deal_match = re.fullmatch(r"/api/admin/deals/(\d+)", path)
            if admin_deal_match:
                if not self._require_admin():
                    return
                deleted = delete_deal(int(admin_deal_match.group(1)), db_path=db_path)
                if not deleted:
                    return self._send_json(404, {"error": "Deal not found"}, no_store=True)
                return self._send_json(200, {"ok": True}, no_store=True)

            saved_match = re.fullmatch(r"/api/saved/(\d+)", path)
            if saved_match:
                user = self._current_user()
                if not user:
                    return self._send_json(401, {"error": "Login required"}, no_store=True)
                deal_id = int(saved_match.group(1))
                toggle_saved_deal(user["id"], deal_id, False, db_path=db_path)
                return self._send_json(200, {"ok": True, "deal_id": deal_id, "saved": False}, no_store=True)

            alert_match = re.fullmatch(r"/api/alerts/(\d+)", path)
            if alert_match:
                user = self._current_user()
                if not user:
                    return self._send_json(401, {"error": "Login required"}, no_store=True)
                deleted = delete_alert(user["id"], int(alert_match.group(1)), db_path=db_path)
                if not deleted:
                    return self._send_json(404, {"error": "Alert not found"}, no_store=True)
                return self._send_json(200, {"ok": True}, no_store=True)

            return self._send_json(404, {"error": "Not found"})

        def _serve_static(self, path: str) -> None:
            rel = "index.html" if path in ("/", "") else path.lstrip("/")
            full = os.path.normpath(os.path.join(STATIC_DIR, rel))
            if not full.startswith(os.path.normpath(STATIC_DIR)) or not os.path.isfile(full):
                if path.startswith("/icons/") or path.endswith((".json", ".js", ".png", ".jpg", ".ico")):
                    return self._send_json(404, {"error": "Asset not found"})
                fallback = os.path.join(STATIC_DIR, "index.html")
                if os.path.isfile(fallback):
                    full = fallback
                else:
                    return self._send_json(404, {"error": "Static UI not found"})
            if full.endswith(".json"):
                ctype = "application/manifest+json" if full.endswith("manifest.json") else "application/json"
            else:
                ctype, _ = mimetypes.guess_type(full)
                ctype = ctype or "application/octet-stream"
            if ctype.startswith(TEXT_MIME_PREFIXES):
                content_type_header = f"{ctype}; charset=utf-8"
            else:
                content_type_header = ctype
            with open(full, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type_header)
            self.send_header("Content-Length", str(len(data)))
            self._send_security_headers()
            if rel == "sw.js":
                self.send_header("Service-Worker-Allowed", "/")
            self.end_headers()
            self.wfile.write(data)

    return SalePKHandler


def main() -> None:
    parser = argparse.ArgumentParser(description="SalePK Tracker backend & live collector")
    parser.add_argument("--host", default=HOST)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--sync-now", action="store_true", help="Run a live scrape once and exit")
    parser.add_argument("--interval", type=int, default=SYNC_INTERVAL_MINUTES, help="Auto-sync interval (minutes)")
    args = parser.parse_args()

    init_db(DB_PATH, seed=True)

    if args.sync_now:
        results = sync_all_brands(db_path=DB_PATH)
        print(json.dumps(results, indent=2))
        return

    scheduler = SyncScheduler(interval_minutes=args.interval, db_path=DB_PATH)
    scheduler.start()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(DB_PATH, scheduler=scheduler))
    print(f"SalePK Tracker running on http://{args.host}:{args.port} (auto-sync every {args.interval} min)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        scheduler.stop()
        server.server_close()


if __name__ == "__main__":
    main()
