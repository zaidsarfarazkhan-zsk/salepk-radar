"""Automated tests for SalePK Tracker DB, auth, scraper parser, and HTTP API."""

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from config import BRAND_SOURCES
from db import (
    authenticate_user,
    create_alert,
    create_session,
    create_user,
    delete_alert,
    get_brands_summary,
    get_sync_logs,
    get_user_by_token,
    init_db,
    list_alerts,
    query_deals,
    toggle_saved_deal,
)
from scraper import parse_shopify_products, sync_brand
from server import make_handler


class TestSalePKTracker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test_salepk.db")
        init_db(self.db_path, seed=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_seed_idempotent_and_lama_present(self):
        before = len(query_deals(db_path=self.db_path))
        init_db(self.db_path, seed=True)
        after = len(query_deals(db_path=self.db_path))
        self.assertEqual(before, after)
        self.assertGreaterEqual(after, 20)

        lama_deals = query_deals(brand="lama", db_path=self.db_path)
        self.assertGreaterEqual(len(lama_deals), 5)
        self.assertTrue(all(d["brand_slug"] == "lama" for d in lama_deals))

    def test_filters_and_sorting(self):
        high_off = query_deals(min_discount=50, db_path=self.db_path)
        self.assertTrue(high_off)
        self.assertTrue(all(d["discount_pct"] >= 50 for d in high_off))

        women_lama = query_deals(brand="lama", gender="Women", db_path=self.db_path)
        self.assertTrue(women_lama)
        self.assertTrue(all(d["gender"] == "Women" and d["brand_slug"] == "lama" for d in women_lama))

        searched = query_deals(q="hoodie", db_path=self.db_path)
        self.assertTrue(any("Hoodie" in d["title"] for d in searched))

        by_price = query_deals(sort="price_asc", max_price=5000, db_path=self.db_path)
        prices = [d["sale_price"] for d in by_price if d["sale_price"] is not None]
        self.assertEqual(prices, sorted(prices))
        self.assertTrue(all(p <= 5000 for p in prices))

    def test_auth_saved_and_alerts(self):
        user = create_user("Ayesha Khan", "ayesha@example.pk", "secret123", db_path=self.db_path)
        self.assertEqual(user["email"], "ayesha@example.pk")
        self.assertIsNone(authenticate_user("ayesha@example.pk", "wrongpass", db_path=self.db_path))
        authed = authenticate_user("ayesha@example.pk", "secret123", db_path=self.db_path)
        self.assertIsNotNone(authed)

        token = create_session(user["id"], db_path=self.db_path)
        self.assertEqual(get_user_by_token(token, db_path=self.db_path)["id"], user["id"])

        deal_id = query_deals(brand="lama", db_path=self.db_path)[0]["id"]
        self.assertTrue(toggle_saved_deal(user["id"], deal_id, True, db_path=self.db_path))
        saved = query_deals(saved_only=True, user_id=user["id"], db_path=self.db_path)
        self.assertEqual([d["id"] for d in saved], [deal_id])

        alert = create_alert(user["id"], brand="Lama Retail", category="Outerwear", min_discount=40, city="Lahore", db_path=self.db_path)
        self.assertEqual(len(list_alerts(user["id"], db_path=self.db_path)), 1)
        self.assertTrue(delete_alert(user["id"], alert["id"], db_path=self.db_path))
        self.assertEqual(len(list_alerts(user["id"], db_path=self.db_path)), 0)

    def test_shopify_parser_and_sync_brand(self):
        lama_cfg = next(b for b in BRAND_SOURCES if b["slug"] == "lama")
        sample_payload = {
            "products": [
                {
                    "id": 999111,
                    "title": "Test Winter Coat",
                    "handle": "test-winter-coat",
                    "product_type": "Outerwear",
                    "tags": ["woman", "winter"],
                    "images": [{"src": "https://cdn.example.com/coat.jpg"}],
                    "variants": [
                        {"price": "6000.00", "compare_at_price": "10000.00", "available": True},
                    ],
                },
                {
                    "id": 999112,
                    "title": "Full Price Scarf",
                    "handle": "full-price-scarf",
                    "variants": [{"price": "2000.00", "compare_at_price": None, "available": True}],
                },
            ]
        }
        parsed = parse_shopify_products(lama_cfg, "last-chance-woman", sample_payload)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["discount_pct"], 40)
        self.assertEqual(parsed[0]["gender"], "Women")
        self.assertEqual(parsed[0]["source_type"], "live_scraped")

        res = sync_brand(
            lama_cfg,
            db_path=self.db_path,
            fetcher=lambda _url: sample_payload,
            delay_seconds=0,
        )
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["items_found"], 1)
        self.assertTrue(get_sync_logs(db_path=self.db_path))
        live = [d for d in query_deals(brand="lama", db_path=self.db_path) if d["title"] == "Test Winter Coat"]
        self.assertEqual(len(live), 1)

    def test_http_api_end_to_end(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.db_path, scheduler=None))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}"

        def req(method, path, body=None, token=None):
            headers = {"Content-Type": "application/json"}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            data = json.dumps(body).encode("utf-8") if body is not None else None
            r = urllib.request.Request(base + path, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(r, timeout=5) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode("utf-8"))

        try:
            st, brands = req("GET", "/api/brands")
            self.assertEqual(st, 200)
            self.assertTrue(any(b["brand_slug"] == "lama" for b in brands["brands"]))

            st, lama = req("GET", "/api/deals?brand=lama&min_discount=40")
            self.assertEqual(st, 200)
            self.assertGreaterEqual(lama["count"], 5)

            st, unauth = req("GET", "/api/saved")
            self.assertEqual(st, 401)
            self.assertIn("error", unauth)

            st, reg = req("POST", "/api/auth/register", {"name": "Ali Raza", "email": "ali@pk.test", "password": "password123"})
            self.assertEqual(st, 201)
            self.assertEqual(reg["user"]["role"], "admin")  # first user becomes owner/admin
            admin_token = reg["token"]

            st, reg2 = req("POST", "/api/auth/register", {"name": "Sara Ahmed", "email": "sara@pk.test", "password": "password123"})
            self.assertEqual(st, 201)
            self.assertEqual(reg2["user"]["role"], "user")
            user_token = reg2["token"]

            # Normal user cannot access owner routes or trigger sync
            st, _ = req("GET", "/api/admin/overview", token=user_token)
            self.assertEqual(st, 403)
            st, _ = req("POST", "/api/sync", {}, token=user_token)
            self.assertEqual(st, 403)

            # Owner can read overview, list users, post and delete a manual sale
            st, ov = req("GET", "/api/admin/overview", token=admin_token)
            self.assertEqual(st, 200)
            self.assertEqual(ov["users_count"], 2)

            st, users_res = req("GET", "/api/admin/users", token=admin_token)
            self.assertEqual(st, 200)
            self.assertTrue(all("password_hash" not in u for u in users_res["users"]))

            st, manual = req(
                "POST",
                "/api/admin/deals",
                {"brand": "Packages Mall", "title": "Winter Clearance Flat 50%", "discount_pct": 50, "cities": "Lahore"},
                token=admin_token,
            )
            self.assertEqual(st, 201)
            manual_id = manual["deal"]["id"]

            st, del_manual = req("DELETE", f"/api/admin/deals/{manual_id}", token=admin_token)
            self.assertEqual(st, 200)
            self.assertTrue(del_manual["ok"])

            deal_id = lama["deals"][0]["id"]
            st, saved_res = req("POST", f"/api/saved/{deal_id}", {}, token=user_token)
            self.assertEqual(st, 200)
            self.assertTrue(saved_res["saved"])

            st, saved_list = req("GET", "/api/saved", token=user_token)
            self.assertEqual(st, 200)
            self.assertEqual(saved_list["count"], 1)

            st, alert_res = req("POST", "/api/alerts", {"brand": "Lama Retail", "min_discount": 30, "city": "Karachi"}, token=user_token)
            self.assertEqual(st, 201)
            alert_id = alert_res["alert"]["id"]

            st, del_res = req("DELETE", f"/api/alerts/{alert_id}", token=user_token)
            self.assertEqual(st, 200)
            self.assertTrue(del_res["ok"])

            # Verify PWA manifest, service worker, and binary PNG icon headers
            with urllib.request.urlopen(base + "/manifest.json", timeout=5) as r:
                self.assertEqual(r.status, 200)
                self.assertIn("application/manifest+json", r.headers.get("Content-Type", ""))
                manifest = json.loads(r.read().decode("utf-8"))
                self.assertEqual(manifest["short_name"], "SalePK")

            with urllib.request.urlopen(base + "/sw.js", timeout=5) as r:
                self.assertEqual(r.status, 200)
                self.assertEqual(r.headers.get("Service-Worker-Allowed"), "/")

            with urllib.request.urlopen(base + "/icons/icon-192.png", timeout=5) as r:
                self.assertEqual(r.status, 200)
                self.assertEqual(r.headers.get("Content-Type"), "image/png")
                self.assertTrue(r.read(8).startswith(b"\x89PNG"))
        finally:
            server.shutdown()
            server.server_close()

        self.assertGreaterEqual(len(get_brands_summary(db_path=self.db_path)), 8)

    def test_security_headers_rate_limit_and_payload_cap(self):
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler(self.db_path, scheduler=None, auth_rate_limit=2, rate_window_seconds=60),
        )
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}"
        try:
            with urllib.request.urlopen(base + "/api/deals", timeout=5) as r:
                self.assertEqual(r.headers.get("X-Frame-Options"), "DENY")
                self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertIn("frame-ancestors 'none'", r.headers.get("Content-Security-Policy", ""))
                self.assertEqual(r.headers.get("Server"), "SalePK")

            def post_login(body_bytes: bytes):
                req = urllib.request.Request(
                    base + "/api/auth/login",
                    data=body_bytes,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=5) as r:
                        return r.status, r.headers
                except urllib.error.HTTPError as e:
                    return e.code, e.headers

            # First 2 login attempts return 401 (no-store); 3rd returns 429 rate limited
            st1, h1 = post_login(b'{"email":"a@b.pk","password":"wrongpassword"}')
            self.assertEqual(st1, 401)
            self.assertEqual(h1.get("Cache-Control"), "no-store")
            st2, _ = post_login(b'{"email":"a@b.pk","password":"wrongpassword"}')
            self.assertEqual(st2, 401)
            st3, h3 = post_login(b'{"email":"a@b.pk","password":"wrongpassword"}')
            self.assertEqual(st3, 429)
            self.assertIsNotNone(h3.get("Retry-After"))

            # Oversized payload rejected with 413
            server2 = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                make_handler(self.db_path, scheduler=None, auth_rate_limit=10, rate_window_seconds=60),
            )
            p2 = server2.server_address[1]
            t2 = threading.Thread(target=server2.serve_forever, daemon=True)
            t2.start()
            try:
                big = b'{"x":"' + (b"a" * 70_000) + b'"}'
                r_big = urllib.request.Request(
                    f"http://127.0.0.1:{p2}/api/auth/login",
                    data=big,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(r_big, timeout=5)
                self.assertEqual(ctx.exception.code, 413)
            finally:
                server2.shutdown()
                server2.server_close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()

