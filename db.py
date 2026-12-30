"""SQLite persistence layer, auth hashing, and deal filtering helpers."""

import hashlib
import hmac
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from config import DB_PATH, FIRST_USER_IS_ADMIN, OWNER_EMAIL
from seed_data import SEED_DEALS


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_conn(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db(db_path: str = DB_PATH, seed: bool = True) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS deals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                external_id TEXT NOT NULL UNIQUE,
                brand TEXT NOT NULL,
                brand_slug TEXT NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                gender TEXT NOT NULL DEFAULT 'Unisex',
                sale_price REAL,
                original_price REAL,
                discount_pct INTEGER NOT NULL DEFAULT 0,
                sale_label TEXT NOT NULL DEFAULT '',
                product_url TEXT NOT NULL,
                image_url TEXT,
                city_scope TEXT NOT NULL DEFAULT 'Online & Major Cities',
                cities TEXT NOT NULL DEFAULT '',
                collection_name TEXT NOT NULL DEFAULT '',
                source_type TEXT NOT NULL DEFAULT 'live_scraped',
                in_stock INTEGER NOT NULL DEFAULT 1,
                last_seen_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS saved_deals (
                user_id INTEGER NOT NULL,
                deal_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (user_id, deal_id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (deal_id) REFERENCES deals(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                brand TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT '',
                min_discount INTEGER NOT NULL DEFAULT 20,
                city TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS sync_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                brand TEXT NOT NULL,
                status TEXT NOT NULL,
                items_found INTEGER NOT NULL DEFAULT 0,
                message TEXT NOT NULL DEFAULT '',
                synced_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_deals_brand ON deals(brand_slug);
            CREATE INDEX IF NOT EXISTS idx_deals_discount ON deals(discount_pct);
            CREATE INDEX IF NOT EXISTS idx_deals_category ON deals(category);
            """
        )

    if seed:
        upsert_deals(SEED_DEALS, db_path=db_path)


def hash_password(password: str, salt: str | None = None) -> str:
    if salt is None:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, expected_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    actual = hash_password(password, salt).split("$", 1)[1]
    return hmac.compare_digest(actual, expected_hex)


def create_user(name: str, email: str, password: str, db_path: str = DB_PATH) -> dict:
    clean_email = email.strip().lower()
    clean_name = name.strip()
    if len(clean_name) < 2:
        raise ValueError("Name must be at least 2 characters.")
    if "@" not in clean_email or "." not in clean_email:
        raise ValueError("Please enter a valid email address.")
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters.")

    pw_hash = hash_password(password)
    now = utc_now_iso()
    try:
        with get_conn(db_path) as conn:
            has_admin = conn.execute("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1").fetchone() is not None
            role = "user"
            if OWNER_EMAIL and clean_email == OWNER_EMAIL:
                role = "admin"
            elif not OWNER_EMAIL and FIRST_USER_IS_ADMIN and not has_admin:
                role = "admin"
            cur = conn.execute(
                "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
                (clean_name, clean_email, pw_hash, role, now),
            )
            user_id = cur.lastrowid
    except sqlite3.IntegrityError as exc:
        raise ValueError("An account with this email already exists.") from exc
    return {"id": user_id, "name": clean_name, "email": clean_email, "role": role, "created_at": now}


def authenticate_user(email: str, password: str, db_path: str = DB_PATH) -> dict | None:
    clean_email = email.strip().lower()
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT id, name, email, password_hash, role, created_at FROM users WHERE email = ?",
            (clean_email,),
        ).fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        return None
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "created_at": row["created_at"],
    }


def create_session(user_id: int, db_path: str = DB_PATH, days: int = 7) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=days)
    with get_conn(db_path) as conn:
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token, user_id, now.replace(microsecond=0).isoformat(), expires.replace(microsecond=0).isoformat()),
        )
    return token


def get_user_by_token(token: str | None, db_path: str = DB_PATH) -> dict | None:
    if not token:
        return None
    now = utc_now_iso()
    with get_conn(db_path) as conn:
        row = conn.execute(
            """
            SELECT u.id, u.name, u.email, u.role, u.created_at, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if not row:
            return None
        if row["expires_at"] < now:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            return None
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "created_at": row["created_at"],
    }


def delete_session(token: str, db_path: str = DB_PATH) -> None:
    with get_conn(db_path) as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


def upsert_deals(deals: list[dict], db_path: str = DB_PATH) -> int:
    if not deals:
        return 0
    now = utc_now_iso()
    with get_conn(db_path) as conn:
        for deal in deals:
            conn.execute(
                """
                INSERT INTO deals (
                    external_id, brand, brand_slug, title, category, gender,
                    sale_price, original_price, discount_pct, sale_label,
                    product_url, image_url, city_scope, cities,
                    collection_name, source_type, in_stock, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(external_id) DO UPDATE SET
                    brand = excluded.brand,
                    brand_slug = excluded.brand_slug,
                    title = excluded.title,
                    category = excluded.category,
                    gender = excluded.gender,
                    sale_price = excluded.sale_price,
                    original_price = excluded.original_price,
                    discount_pct = excluded.discount_pct,
                    sale_label = excluded.sale_label,
                    product_url = excluded.product_url,
                    image_url = COALESCE(excluded.image_url, deals.image_url),
                    city_scope = excluded.city_scope,
                    cities = excluded.cities,
                    collection_name = excluded.collection_name,
                    source_type = excluded.source_type,
                    in_stock = excluded.in_stock,
                    last_seen_at = excluded.last_seen_at
                """,
                (
                    deal["external_id"],
                    deal["brand"],
                    deal["brand_slug"],
                    deal["title"],
                    deal["category"],
                    deal.get("gender", "Unisex"),
                    deal.get("sale_price"),
                    deal.get("original_price"),
                    int(deal.get("discount_pct", 0)),
                    deal.get("sale_label", ""),
                    deal["product_url"],
                    deal.get("image_url"),
                    deal.get("city_scope", "Online & Major Cities"),
                    deal.get("cities", ""),
                    deal.get("collection_name", ""),
                    deal.get("source_type", "live_scraped"),
                    int(deal.get("in_stock", 1)),
                    deal.get("last_seen_at") or now,
                ),
            )
    return len(deals)


def log_sync(brand: str, status: str, items_found: int, message: str, db_path: str = DB_PATH) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            "INSERT INTO sync_logs (brand, status, items_found, message, synced_at) VALUES (?, ?, ?, ?, ?)",
            (brand, status, items_found, message[:400], utc_now_iso()),
        )


def query_deals(
    brand: str = "",
    category: str = "",
    gender: str = "",
    min_discount: int = 0,
    max_price: float | None = None,
    city: str = "",
    q: str = "",
    sort: str = "discount_desc",
    saved_only: bool = False,
    user_id: int | None = None,
    db_path: str = DB_PATH,
) -> list[dict]:
    clauses = ["d.in_stock = 1"]
    params: list = []

    if brand:
        clauses.append("(LOWER(d.brand_slug) = LOWER(?) OR LOWER(d.brand) LIKE LOWER(?))")
        params.extend([brand.strip(), f"%{brand.strip()}%"])
    if category:
        clauses.append("LOWER(d.category) = LOWER(?)")
        params.append(category.strip())
    if gender:
        clauses.append("LOWER(d.gender) = LOWER(?)")
        params.append(gender.strip())
    if min_discount > 0:
        clauses.append("d.discount_pct >= ?")
        params.append(int(min_discount))
    if max_price is not None and max_price > 0:
        clauses.append("(d.sale_price IS NOT NULL AND d.sale_price <= ?)")
        params.append(float(max_price))
    if city:
        clauses.append("LOWER(d.cities) LIKE LOWER(?)")
        params.append(f"%{city.strip()}%")
    if q:
        like = f"%{q.strip()}%"
        clauses.append("(LOWER(d.title) LIKE LOWER(?) OR LOWER(d.brand) LIKE LOWER(?) OR LOWER(d.sale_label) LIKE LOWER(?))")
        params.extend([like, like, like])

    saved_join = ""
    saved_select = "0 AS is_saved"
    if user_id is not None:
        saved_join = "LEFT JOIN saved_deals s ON s.deal_id = d.id AND s.user_id = ?"
        saved_select = "CASE WHEN s.deal_id IS NOT NULL THEN 1 ELSE 0 END AS is_saved"
        params = [user_id] + params
        if saved_only:
            clauses.append("s.deal_id IS NOT NULL")
    elif saved_only:
        return []

    order_map = {
        "discount_desc": "d.discount_pct DESC, d.last_seen_at DESC",
        "price_asc": "CASE WHEN d.sale_price IS NULL THEN 1 ELSE 0 END, d.sale_price ASC",
        "price_desc": "CASE WHEN d.sale_price IS NULL THEN 1 ELSE 0 END, d.sale_price DESC",
        "newest": "d.last_seen_at DESC, d.discount_pct DESC",
    }
    order_by = order_map.get(sort, order_map["discount_desc"])

    sql = f"""
        SELECT d.*, {saved_select}
        FROM deals d
        {saved_join}
        WHERE {' AND '.join(clauses)}
        ORDER BY {order_by}
    """
    with get_conn(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def get_brands_summary(db_path: str = DB_PATH) -> list[dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT brand, brand_slug, category,
                   COUNT(*) AS deal_count,
                   MAX(discount_pct) AS max_discount,
                   MAX(last_seen_at) AS last_seen_at
            FROM deals
            WHERE in_stock = 1
            GROUP BY brand_slug
            ORDER BY deal_count DESC, brand ASC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def get_sync_logs(limit: int = 25, db_path: str = DB_PATH) -> list[dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM sync_logs ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    return [dict(r) for r in rows]


def toggle_saved_deal(user_id: int, deal_id: int, save: bool, db_path: str = DB_PATH) -> bool:
    with get_conn(db_path) as conn:
        exists = conn.execute("SELECT 1 FROM deals WHERE id = ?", (deal_id,)).fetchone()
        if not exists:
            return False
        if save:
            conn.execute(
                "INSERT OR IGNORE INTO saved_deals (user_id, deal_id, created_at) VALUES (?, ?, ?)",
                (user_id, deal_id, utc_now_iso()),
            )
        else:
            conn.execute(
                "DELETE FROM saved_deals WHERE user_id = ? AND deal_id = ?",
                (user_id, deal_id),
            )
    return True


def list_alerts(user_id: int, db_path: str = DB_PATH) -> list[dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM alerts WHERE user_id = ? ORDER BY id DESC",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def create_alert(
    user_id: int,
    brand: str = "",
    category: str = "",
    min_discount: int = 20,
    city: str = "",
    db_path: str = DB_PATH,
) -> dict:
    now = utc_now_iso()
    with get_conn(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO alerts (user_id, brand, category, min_discount, city, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, brand.strip(), category.strip(), max(5, min(90, int(min_discount))), city.strip(), now),
        )
        alert_id = cur.lastrowid
    return {
        "id": alert_id,
        "user_id": user_id,
        "brand": brand.strip(),
        "category": category.strip(),
        "min_discount": max(5, min(90, int(min_discount))),
        "city": city.strip(),
        "created_at": now,
    }


def delete_alert(user_id: int, alert_id: int, db_path: str = DB_PATH) -> bool:
    with get_conn(db_path) as conn:
        cur = conn.execute("DELETE FROM alerts WHERE id = ? AND user_id = ?", (alert_id, user_id))
    return cur.rowcount > 0


def get_admin_overview(db_path: str = DB_PATH) -> dict:
    with get_conn(db_path) as conn:
        users_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        deals_count = conn.execute("SELECT COUNT(*) FROM deals WHERE in_stock = 1").fetchone()[0]
        live_deals_count = conn.execute("SELECT COUNT(*) FROM deals WHERE in_stock = 1 AND source_type = 'live_scraped'").fetchone()[0]
        manual_deals_count = conn.execute("SELECT COUNT(*) FROM deals WHERE in_stock = 1 AND source_type = 'owner_manual'").fetchone()[0]
        brands_count = conn.execute("SELECT COUNT(DISTINCT brand_slug) FROM deals WHERE in_stock = 1").fetchone()[0]
        saved_count = conn.execute("SELECT COUNT(*) FROM saved_deals").fetchone()[0]
        alerts_count = conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
    return {
        "users_count": users_count,
        "deals_count": deals_count,
        "live_deals_count": live_deals_count,
        "manual_deals_count": manual_deals_count,
        "brands_count": brands_count,
        "saved_count": saved_count,
        "alerts_count": alerts_count,
    }


def list_users_admin(db_path: str = DB_PATH) -> list[dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT id, name, email, role, created_at FROM users ORDER BY id DESC LIMIT 200"
        ).fetchall()
    return [dict(r) for r in rows]


def _slugify(value: str) -> str:
    clean = "".join(ch.lower() if ch.isalnum() else "-" for ch in value.strip())
    while "--" in clean:
        clean = clean.replace("--", "-")
    return clean.strip("-") or "custom-brand"


def create_manual_deal(payload: dict, db_path: str = DB_PATH) -> dict:
    brand = str(payload.get("brand") or "").strip()
    title = str(payload.get("title") or "").strip()
    product_url = str(payload.get("product_url") or "").strip()
    if len(brand) < 2:
        raise ValueError("Brand or shop name is required.")
    if len(title) < 3:
        raise ValueError("Sale title is required.")
    if product_url and not product_url.startswith(("http://", "https://")):
        raise ValueError("Link must start with http:// or https://")
    if not product_url:
        product_url = "https://www.google.com/search?q=" + brand.replace(" ", "+") + "+sale+Pakistan"

    try:
        discount_pct = int(payload.get("discount_pct") or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError("Discount % must be a number.") from exc
    if discount_pct < 1 or discount_pct > 95:
        raise ValueError("Discount % must be between 1 and 95.")

    sale_price = payload.get("sale_price")
    original_price = payload.get("original_price")
    sale_price_val = float(sale_price) if sale_price not in (None, "") else None
    original_price_val = float(original_price) if original_price not in (None, "") else None

    brand_slug = _slugify(brand)
    external_id = f"manual:{brand_slug}:{secrets.token_hex(6)}"
    cities = str(payload.get("cities") or "Lahore,Karachi,Islamabad,Rawalpindi,Faisalabad,Multan").strip()
    deal = {
        "external_id": external_id,
        "brand": brand,
        "brand_slug": brand_slug,
        "title": title,
        "category": str(payload.get("category") or "Western Wear").strip(),
        "gender": str(payload.get("gender") or "Unisex").strip(),
        "sale_price": sale_price_val,
        "original_price": original_price_val,
        "discount_pct": discount_pct,
        "sale_label": str(payload.get("sale_label") or f"{discount_pct}% OFF · Verified by Owner").strip(),
        "product_url": product_url,
        "image_url": None,
        "city_scope": str(payload.get("city_scope") or "In-Store & Online").strip(),
        "cities": cities,
        "collection_name": "owner-manual",
        "source_type": "owner_manual",
        "in_stock": 1,
        "last_seen_at": utc_now_iso(),
    }
    upsert_deals([deal], db_path=db_path)
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM deals WHERE external_id = ?", (external_id,)).fetchone()
    return dict(row)


def delete_deal(deal_id: int, db_path: str = DB_PATH) -> bool:
    with get_conn(db_path) as conn:
        cur = conn.execute("DELETE FROM deals WHERE id = ?", (int(deal_id),))
    return cur.rowcount > 0

