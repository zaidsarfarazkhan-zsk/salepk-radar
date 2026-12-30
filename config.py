"""Configuration and Pakistani brand registry for SalePK Tracker."""

import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("SALEPK_DB_PATH", os.path.join(BASE_DIR, "salepk.db"))
STATIC_DIR = os.path.join(BASE_DIR, "static")

HOST = os.environ.get("SALEPK_HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT") or os.environ.get("SALEPK_PORT") or "8080")
SYNC_INTERVAL_MINUTES = int(os.environ.get("SALEPK_SYNC_INTERVAL_MINUTES", "60"))
REQUEST_TIMEOUT_SECONDS = int(os.environ.get("SALEPK_TIMEOUT", "12"))

# Owner / Admin control settings
OWNER_EMAIL = os.environ.get("SALEPK_OWNER_EMAIL", "").strip().lower()
ADMIN_API_KEY = os.environ.get("SALEPK_ADMIN_KEY", "").strip()
FIRST_USER_IS_ADMIN = os.environ.get("SALEPK_FIRST_USER_IS_ADMIN", "1") == "1"
# Set to your exact frontend origin (e.g. "https://salepk.pk") in production.
# Leaving empty disables cross-origin API access (same-origin only).
ALLOWED_ORIGINS = os.environ.get("SALEPK_ALLOWED_ORIGINS", "").strip()

# Brute-force / abuse protection (requests per window per IP)
RATE_LIMIT_WINDOW_SECONDS = int(os.environ.get("SALEPK_RATE_WINDOW", "60"))
RATE_LIMIT_AUTH_MAX = int(os.environ.get("SALEPK_RATE_AUTH_MAX", "15"))
RATE_LIMIT_API_MAX = int(os.environ.get("SALEPK_RATE_API_MAX", "120"))
MAX_JSON_BODY_BYTES = int(os.environ.get("SALEPK_MAX_BODY_BYTES", "65536"))

USER_AGENT = (
    "Mozilla/5.0 (compatible; SalePKTracker/1.0; +https://github.com/salepk-tracker)"
)

# Public Shopify-backed Pakistani retail brand sale endpoints.
# Each brand lists one or more collection handles to inspect via
# <base_url>/collections/<handle>/products.json?limit=30
BRAND_SOURCES = [
    {
        "slug": "lama",
        "name": "Lama Retail",
        "base_url": "https://pk.lamaretail.com",
        "collections": ["last-chance-woman", "last-chance-man", "woman", "man"],
        "category": "Western Wear",
        "city_scope": "Online & Major Cities",
        "cities": ["Lahore", "Karachi", "Islamabad", "Rawalpindi", "Faisalabad"],
        "adapter": "shopify",
    },
    {
        "slug": "outfitters",
        "name": "Outfitters",
        "base_url": "https://outfitters.com.pk",
        "collections": [
            "women-season-end-sale-upto-50-off",
            "men-summer-sale-upto-50-off",
            "men-sale-week-flat-30-off",
            "men-shirt-sale",
        ],
        "category": "Western Wear",
        "city_scope": "Nationwide & Online",
        "cities": ["Lahore", "Karachi", "Islamabad", "Rawalpindi", "Multan", "Faisalabad", "Peshawar"],
        "adapter": "shopify",
    },
    {
        "slug": "gul-ahmed",
        "name": "Gul Ahmed Ideas",
        "base_url": "https://www.gulahmedshop.com",
        "collections": ["sale", "sale-men", "sale-ideas-pret-ready-to-wear"],
        "category": "Eastern & Lifestyle",
        "city_scope": "Nationwide & Online",
        "cities": ["Karachi", "Lahore", "Islamabad", "Rawalpindi", "Multan", "Faisalabad", "Hyderabad"],
        "adapter": "shopify",
    },
    {
        "slug": "breakout",
        "name": "Breakout",
        "base_url": "https://www.breakout.com.pk",
        "collections": ["new-year-sale"],
        "category": "Western & Kids",
        "city_scope": "Nationwide & Online",
        "cities": ["Lahore", "Karachi", "Islamabad", "Rawalpindi", "Multan", "Faisalabad"],
        "adapter": "shopify",
    },
    {
        "slug": "j-junaid-jamshed",
        "name": "J. Junaid Jamshed",
        "base_url": "https://www.junaidjamshed.com",
        "collections": ["sale", "sale-women"],
        "category": "Eastern Wear",
        "city_scope": "Nationwide & Online",
        "cities": ["Karachi", "Lahore", "Islamabad", "Rawalpindi", "Multan", "Peshawar", "Quetta"],
        "adapter": "shopify",
    },
    {
        "slug": "limelight",
        "name": "Limelight",
        "base_url": "https://www.limelight.pk",
        "collections": ["women-sale", "unstitched-50-sale"],
        "category": "Eastern Wear",
        "city_scope": "Nationwide & Online",
        "cities": ["Lahore", "Karachi", "Islamabad", "Rawalpindi", "Faisalabad", "Multan", "Sialkot"],
        "adapter": "shopify",
    },
    {
        "slug": "sana-safinaz",
        "name": "Sana Safinaz",
        "base_url": "https://sanasafinaz.com",
        "collections": ["sale"],
        "category": "Eastern Wear",
        "city_scope": "Nationwide & Online",
        "cities": ["Karachi", "Lahore", "Islamabad", "Rawalpindi", "Faisalabad"],
        "adapter": "shopify",
    },
    {
        "slug": "bata",
        "name": "Bata Pakistan",
        "base_url": "https://www.bata.com.pk",
        "collections": ["super-sale", "super-sale-women-1", "flash-sale"],
        "category": "Footwear",
        "city_scope": "Nationwide & Online",
        "cities": ["Lahore", "Karachi", "Islamabad", "Rawalpindi", "Multan", "Faisalabad", "Peshawar", "Quetta"],
        "adapter": "shopify",
    },
    {
        "slug": "stylo",
        "name": "Stylo",
        "base_url": "https://stylo.pk",
        "collections": ["51-off"],
        "category": "Footwear & Bags",
        "city_scope": "Nationwide & Online",
        "cities": ["Lahore", "Karachi", "Islamabad", "Rawalpindi", "Multan", "Faisalabad", "Gujranwala"],
        "adapter": "shopify",
    },
    {
        "slug": "borjan",
        "name": "Borjan",
        "base_url": "https://www.borjan.com.pk",
        "collections": ["sale"],
        "category": "Footwear",
        "city_scope": "Nationwide & Online",
        "cities": ["Lahore", "Karachi", "Islamabad", "Rawalpindi", "Multan", "Faisalabad"],
        "adapter": "shopify",
    },
    {
        "slug": "ecs",
        "name": "ECS",
        "base_url": "https://shopecs.com",
        "collections": ["sale"],
        "category": "Footwear & Bags",
        "city_scope": "Nationwide & Online",
        "cities": ["Lahore", "Karachi", "Islamabad", "Rawalpindi", "Multan", "Faisalabad"],
        "adapter": "shopify",
    },
]
