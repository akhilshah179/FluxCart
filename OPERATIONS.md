# FluxCart — Operations, Reliability & Maintenance Guide

This guide enables any engineer to clone, run, test, back up, recover, and maintain FluxCart long term without undocumented manual steps.

## 1. Architecture Overview

- **Frontend:** React 18 + Vite 5 (`frontend/`) with centralized Axios client (`frontend/src/services/api.js`), single-flight refresh token rotation, `ErrorBoundary`, and resilient WebSocket auto-reconnect (`WebSocketContext`).
- **Backend:** FastAPI (`backend/main.py`) with async SQLAlchemy 2.0, centralized exception handling with request IDs (`backend/core/exceptions.py`), structured logging (`backend/core/logging_config.py`), rate limiting (`backend/core/rate_limiter.py`), and additive non-destructive migrations (`backend/migrations.py`).
- **Database:** SQLite (WAL mode + `foreign_keys=ON`) for local dev, PostgreSQL (`pool_pre_ping=True`, `pool_recycle=300`) supported for production via `DATABASE_URL`.
- **Cache & Real-Time:** Optional Redis via `backend/core/redis_client.py` with timeouts, cooldown circuit-breaker, and graceful degradation. WebSocket endpoint at `/ws` handles live price updates and cart notifications.
- **Dynamic Pricing ML Engine:** `scikit-learn` `RandomForestRegressor` (`backend/services/pricing_model.joblib`) paired with version metadata (`pricing_model_meta.json`). Input features are sanitized, output multipliers are clamped to `[0.23, 2.00]`, and an algorithmic fallback activates automatically if the model is unavailable.
- **Referral System:** Unique per-user referral codes, shareable links (`/login?mode=register&ref=CODE`), anti-fraud protection (no self-referrals or duplicate claims), and automatic wallet reward ledger upon qualifying orders.

## 2. Quick Start (Local Development)

### Prerequisites
- Python 3.13+
- Node.js 20+ (tested on Node 24)
- Optional: Redis 7 (for caching and live demand counters)

### Setup
```bash
# 1. Copy environment template
cp .env.example .env

# 2. Create virtualenv & install pinned Python dependencies
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
# source .venv/bin/activate
pip install -r requirements.txt

# 3. Seed 100+ marketplace products idempotently (safe to run repeatedly)
python seed_products.py

# 4. Start backend API
uvicorn backend.main:app --reload --port 8000

# 5. In a second terminal, install frontend dependencies & start Vite dev server
cd frontend
npm ci
npm run dev
```

Frontend runs at `http://localhost:3000`, backend at `http://localhost:8000`, OpenAPI docs at `http://localhost:8000/docs`.

### Default Development Accounts (seeded if absent)
| Role | Email | Password |
|------|-------|----------|
| Admin | `admin@fluxcart.com` | `admin123` |
| Seller | `seller@fluxcart.com` | `seller123` |
| Customer | `user0@example.com` | `password123` |

## 3. Environment Variables

See `.env.example` for the full list. Key variables:
- `ENVIRONMENT`: `development` | `testing` | `production`
- `SECRET_KEY`: Strong random string (`>= 32` chars required when `ENVIRONMENT=production`)
- `DATABASE_URL`: `sqlite+aiosqlite:///./test.db` or `postgresql+asyncpg://...`
- `REDIS_URL` / `REDIS_ENABLED`: Redis connection settings (app runs safely if Redis is down)
- `CORS_ORIGINS`: Comma-separated allowed frontend origins
- `GOOGLE_CLIENT_ID`: Google OAuth 2.0 Client ID (and `VITE_GOOGLE_CLIENT_ID` in `frontend/.env`). Leave blank to disable Google Sign-In cleanly.
- `ADMIN_EMAILS`: Comma-separated emails automatically granted Admin privileges on login/register
- `REFERRAL_REWARD_AMOUNT`, `REFERRAL_REFEREE_DISCOUNT`, `REFERRAL_QUALIFYING_ORDER_MIN`

## 4. Database Migrations, Backup & Recovery

- **Additive Startup Migrations:** `backend/migrations.py` automatically creates missing tables and adds newly introduced columns/indexes without ever dropping or overwriting existing user, product, order, or payment data.
- **Backup (SQLite Online Backup + Integrity Check):**
  ```bash
  python scripts/backup_db.py backup test.db backups
  ```
- **Restore:**
  ```bash
  python scripts/backup_db.py restore backups/fluxcart_backup_<timestamp>.db test.db
  ```
- **Recommendation:** Run a backup before any major deployment or schema update.

## 5. Automated Testing & CI

Run the full isolated integration/regression suite (uses a temporary SQLite DB, never touches `test.db`):
```bash
python tests/run_tests.py
```

Build verification for frontend:
```bash
cd frontend && npm run build
```

GitHub Actions (`.github/workflows/ci.yml`) runs model verification, backend integration tests, and frontend production builds on every push/PR to `main`.

## 6. Health Checks & Monitoring

- `GET /health` — Reports DB connectivity, Redis status (`up` or `degraded_fallback`), ML pricing model status (`model_loaded`, `model_version`, `prediction_count`, `fallback_count`, `error_count`), connected WebSocket clients, uptime, and Google OAuth configuration status.
- `GET /health/ready` — Lightweight readiness probe (returns `503` if database is unreachable).
- Every HTTP response includes an `X-Request-ID` header for correlating client errors with structured backend logs.

## 7. Updating the Dynamic Pricing ML Model

Retrain cleanly against your current `scikit-learn` version (eliminates `InconsistentVersionWarning`):
```bash
python -m backend.services.ml_trainer
```
This regenerates both `backend/services/pricing_model.joblib` and `backend/services/pricing_model_meta.json` with holdout `R^2`, `MAE`, feature schema, and version info.

## 8. Third-Party Integration Maintenance (Google OAuth)

1. In Google Cloud Console → APIs & Services → Credentials → OAuth 2.0 Client IDs:
   - Add every frontend origin (e.g., `http://localhost:3000`, `https://your-domain.com`) to **Authorized JavaScript Origins**.
2. Set `GOOGLE_CLIENT_ID` in backend `.env` and `VITE_GOOGLE_CLIENT_ID` in `frontend/.env`.
3. Restart both servers. If credentials are rotated or missing, `/auth/google` returns a clear `503` message instead of silently failing.

## 9. Dependency Upgrades

1. Never blindly run `pip install -U` on all packages.
2. `requirements.txt` pins exact tested versions (deprecated `aioredis` has been removed).
3. `frontend/package-lock.json` locks exact npm dependency versions (`npm ci`).
4. Before upgrading, upgrade one package at a time in a branch, retrain the ML model if `scikit-learn`/`numpy`/`pandas` changes, run `python tests/run_tests.py` and `npm --prefix frontend run build`, and verify `/health`.

## 10. Docker Deployment

```bash
docker compose up --build -d
docker compose ps
```
All services (`redis`, `backend`, `frontend`) include restart policies and healthchecks (`backend` waits for `redis` to be healthy and persists its database in the `backend_data` volume).
