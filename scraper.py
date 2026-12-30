"""Live Pakistani brand sale collector (Shopify public products.json adapter)."""

import json
import threading
import time
import urllib.error
import urllib.request
from typing import Callable

from config import BRAND_SOURCES, DB_PATH, REQUEST_TIMEOUT_SECONDS, USER_AGENT
from db import log_sync, upsert_deals, utc_now_iso


def infer_gender(collection_handle: str, title: str, tags: list[str]) -> str:
    haystack = " ".join([collection_handle, title, " ".join(tags)]).lower()
    if any(k in haystack for k in ("kids", "boys", "girls", "junior", "toddler")):
        return "Kids"
    if any(k in haystack for k in ("women", "woman", "ladies", "unstitched", "kurti", "dupatta")):
        return "Women"
    if any(k in haystack for k in (" men", "man ", "man-", "mens", "boys", "last-chance-man")):
        return "Men"
    return "Unisex"


def parse_shopify_products(brand_cfg: dict, collection_handle: str, payload: dict) -> list[dict]:
    """Extract discounted products from a Shopify collection products.json response."""
    products = payload.get("products") or []
    base_url = brand_cfg["base_url"].rstrip("/")
    cities_str = ",".join(brand_cfg.get("cities", []))
    results: list[dict] = []
    now = utc_now_iso()

    for prod in products:
        title = (prod.get("title") or "").strip()
        handle = (prod.get("handle") or "").strip()
        if not title or not handle:
            continue

        variants = prod.get("variants") or []
        best_discount = 0
        best_price = None
        best_compare = None
        in_stock = False

        for v in variants:
            available = bool(v.get("available", True))
            if available:
                in_stock = True
            try:
                price = float(v.get("price") or 0)
                compare_raw = v.get("compare_at_price")
                compare = float(compare_raw) if compare_raw not in (None, "", "0", 0) else 0.0
            except (TypeError, ValueError):
                continue

            if price > 0 and compare > price:
                pct = round((compare - price) / compare * 100)
                if pct > best_discount:
                    best_discount = pct
                    best_price = price
                    best_compare = compare

        if best_discount < 5 or best_price is None or best_compare is None:
            continue

        images = prod.get("images") or []
        image_url = images[0].get("src") if images else None
        raw_tags = prod.get("tags") or []
        tags = raw_tags if isinstance(raw_tags, list) else [t.strip() for t in str(raw_tags).split(",")]
        product_type = (prod.get("product_type") or "").strip()

        results.append(
            {
                "external_id": f"shopify:{brand_cfg['slug']}:{prod.get('id') or handle}",
                "brand": brand_cfg["name"],
                "brand_slug": brand_cfg["slug"],
                "title": title,
                "category": product_type if product_type in ("Footwear", "Fragrances", "Outerwear") else brand_cfg["category"],
                "gender": infer_gender(collection_handle, title, tags),
                "sale_price": round(best_price),
                "original_price": round(best_compare),
                "discount_pct": best_discount,
                "sale_label": f"{best_discount}% OFF · Live Sync",
                "product_url": f"{base_url}/products/{handle}",
                "image_url": image_url,
                "city_scope": brand_cfg.get("city_scope", "Nationwide & Online"),
                "cities": cities_str,
                "collection_name": collection_handle,
                "source_type": "live_scraped",
                "in_stock": 1 if in_stock else 0,
                "last_seen_at": now,
            }
        )

    return results


def fetch_json(url: str, timeout: int = REQUEST_TIMEOUT_SECONDS) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def sync_brand(
    brand_cfg: dict,
    db_path: str = DB_PATH,
    fetcher: Callable[[str], dict] = fetch_json,
    delay_seconds: float = 0.4,
) -> dict:
    collected: list[dict] = []
    errors: list[str] = []
    base_url = brand_cfg["base_url"].rstrip("/")

    for handle in brand_cfg.get("collections", []):
        url = f"{base_url}/collections/{handle}/products.json?limit=30"
        try:
            payload = fetcher(url)
            deals = parse_shopify_products(brand_cfg, handle, payload)
            collected.extend(deals)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
            errors.append(f"{handle}: {exc}")
        if delay_seconds > 0:
            time.sleep(delay_seconds)

    # Deduplicate by external_id keeping highest discount
    dedup: dict[str, dict] = {}
    for d in collected:
        prev = dedup.get(d["external_id"])
        if prev is None or d["discount_pct"] > prev["discount_pct"]:
            dedup[d["external_id"]] = d

    unique_deals = list(dedup.values())
    saved_count = upsert_deals(unique_deals, db_path=db_path)

    if saved_count > 0:
        status = "partial" if errors else "ok"
        msg = f"Synced {saved_count} discounted items."
        if errors:
            msg += f" Warnings: {'; '.join(errors[:2])}"
    elif errors:
        status = "error"
        msg = f"Could not fetch live data: {'; '.join(errors[:2])}"
    else:
        status = "ok"
        msg = "Checked collections; no new discounted variants found."

    log_sync(brand_cfg["name"], status, saved_count, msg, db_path=db_path)
    return {"brand": brand_cfg["name"], "status": status, "items_found": saved_count, "message": msg}


def sync_all_brands(
    sources: list[dict] | None = None,
    db_path: str = DB_PATH,
    fetcher: Callable[[str], dict] = fetch_json,
    delay_seconds: float = 0.4,
) -> list[dict]:
    results = []
    for cfg in sources or BRAND_SOURCES:
        results.append(sync_brand(cfg, db_path=db_path, fetcher=fetcher, delay_seconds=delay_seconds))
    return results


class SyncScheduler:
    """Runs background live sync periodically inside the app server."""

    def __init__(self, interval_minutes: int = 60, db_path: str = DB_PATH):
        self.interval_seconds = max(60, interval_minutes * 60)
        self.db_path = db_path
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.is_running = False
        self.last_run_at: str | None = None
        self._thread: threading.Thread | None = None

    def trigger_once_async(self) -> bool:
        if not self._lock.acquire(blocking=False):
            return False

        def _worker():
            self.is_running = True
            try:
                sync_all_brands(db_path=self.db_path)
                self.last_run_at = utc_now_iso()
            finally:
                self.is_running = False
                self._lock.release()

        threading.Thread(target=_worker, daemon=True, name="salepk-sync-now").start()
        return True

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return

        def _loop():
            while not self._stop.wait(self.interval_seconds):
                self.trigger_once_async()

        self._thread = threading.Thread(target=_loop, daemon=True, name="salepk-scheduler")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
