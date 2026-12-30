# SalePK Tracker — Pakistan Brand Sales Aggregator

Ek full-stack web app jo Pakistan ke bade clothing aur footwear brands (Lama Retail, Outfitters, Gul Ahmed Ideas, Breakout, J. Junaid Jamshed, Limelight, Sana Safinaz, Bata, Stylo, Borjan, ECS) ke online sale pages se discounted products automatically collect karke SQLite database mein save karti hai.

## Features

- **User Login & Signup**: Secure salted PBKDF2 password hashing + session tokens (`/api/auth/register`, `/api/auth/login`).
- **Auto Sale Collector (`scraper.py`)**: Public Shopify `/collections/<handle>/products.json` endpoints ko schedule par check karke `price` vs `compare_at_price` se real discount percentage nikalta hai.
- **Powerful Filters**: Brand (e.g. `Lama Retail`), Category, Gender (`Women`, `Men`, `Kids`, `Unisex`), City, Minimum Discount (`% OFF`), Max Price (PKR), Search, aur Sort.
- **Saved Deals & Alerts**: Login users deals ko save/wishlist kar sakte hain aur apne pasand ke brand/discount ke alerts bana sakte hain.
- **Zero External Dependencies**: Sirf Python 3.12 standard library chahiye (`sqlite3`, `http.server`, `urllib`).

## Quick Start

```bash
cd /home/antigravity/pk-sales-tracker

# Server start karein (har 60 min auto-sync ke sath)
python3 server.py --port 8080 --interval 60

# Sirf ek dafa live scrape chalane ke liye:
python3 server.py --sync-now

# Unit tests run karne ke liye:
python3 -m unittest test_app.py -v
```

## Project Files

- `config.py` — Pakistani brands ki list aur Shopify collection handles (naya brand yahan add karein).
- `seed_data.py` — Dec 2026 ke verified Pakistani brand sale records (initial dataset).
- `db.py` — SQLite schema, auth hashing, filter queries, saved deals, alerts, sync logs.
- `scraper.py` — Live Shopify JSON adapter aur background scheduler.
- `server.py` — REST API aur static frontend server.
- `static/index.html` — Connected web frontend UI.
- `test_app.py` — End-to-end backend, scraper, auth, aur API tests.

## Important Note About Deployment & Scraping

1. Continuous 24/7 auto-collection ke liye is app ko kisi cloud server/VPS (jaise Railway, Render, Fly.io ya VPS + cron job) par host karna hota hai.
2. Kuch brands Cloudflare/rate-limit lagate hain; `sync_logs` table har brand ki fetch status track karti hai taake ek site fail hone par baqi app band na ho.
3. Har brand ke liye `robots.txt` aur Terms of Service ka khayal rakhein aur polite polling interval (`60+` minutes) use karein.
