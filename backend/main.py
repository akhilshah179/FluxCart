import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.future import select

from .config import settings
from .core.exceptions import register_exception_handlers
from .core.logging_config import configure_logging
from .core.redis_client import redis_client
from .database import AsyncSessionLocal, check_db_connection
from .migrations import run_schema_migrations
from .models import db_models
from .routers import admin, auth, cart, deals, invoice, orders, products, referrals, seller, support, user
from .services.pricing_engine import pricing_engine
from .services.websocket_manager import manager

configure_logging()
logger = logging.getLogger(__name__)
APP_START_TIME = time.monotonic()


async def run_periodic_pricing_update():
    interval = max(10, int(settings.PRICING_TICKER_INTERVAL_SECONDS))
    while True:
        try:
            await asyncio.sleep(interval)
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(db_models.Product).where(db_models.Product.status == "approved")
                )
                all_products = result.scalars().all()
                updates = []
                for product in all_products:
                    old_price = product.current_price
                    new_price = await pricing_engine.update_product_price(db, product)
                    if new_price != old_price:
                        updates.append({"product_id": product.id, "new_price": new_price})

                try:
                    await db.commit()
                    if updates:
                        await manager.broadcast({"type": "price_update", "updates": updates})
                except Exception as exc:
                    await db.rollback()
                    logger.warning("Pricing ticker commit failed: %s", exc)
        except asyncio.CancelledError:
            logger.info("Pricing ticker shutting down cleanly.")
            break
        except Exception as exc:
            logger.warning("Background pricing task error: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate_runtime()
    await run_schema_migrations()

    db_ok = await check_db_connection()
    redis_ok = await redis_client.ping()
    logger.info(
        "FluxCart startup | env=%s db=%s redis=%s ml_model=%s",
        settings.ENVIRONMENT,
        "ok" if db_ok else "down",
        "ok" if redis_ok else "unavailable (fallback active)",
        "loaded" if pricing_engine.model is not None else "fallback",
    )

    task = None
    if settings.PRICING_TICKER_ENABLED:
        task = asyncio.create_task(run_periodic_pricing_update())

    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await redis_client.close()
        logger.info("FluxCart shutdown complete.")


app = FastAPI(
    title="FluxCart API",
    description="Production-hardened e-commerce marketplace & dynamic pricing API",
    version="2.0.0",
    lifespan=lifespan,
)

register_exception_handlers(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register API routers
app.include_router(auth.router)
app.include_router(products.router)
app.include_router(products.categories_router)
app.include_router(admin.router)
app.include_router(user.router)
app.include_router(user.users_me_router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(invoice.router)
app.include_router(deals.router)
app.include_router(seller.router)
app.include_router(support.router)
app.include_router(referrals.router)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)


@app.get("/")
async def root():
    return {"service": "FluxCart API", "version": "2.0.0", "status": "ok"}


@app.get("/health")
async def health_check():
    db_ok = await check_db_connection()
    redis_ok = await redis_client.ping()
    payload = {
        "status": "healthy" if db_ok else "unhealthy",
        "version": "2.0.0",
        "environment": settings.ENVIRONMENT,
        "uptime_seconds": round(time.monotonic() - APP_START_TIME, 1),
        "components": {
            "database": "up" if db_ok else "down",
            "redis": "up" if redis_ok else "degraded_fallback",
            "pricing_engine": pricing_engine.get_health(),
            "websockets_connected": len(manager.active_connections),
            "google_oauth_configured": bool(settings.GOOGLE_CLIENT_ID),
        },
    }
    return JSONResponse(status_code=200 if db_ok else 503, content=payload)


@app.get("/health/ready")
async def readiness_check():
    db_ok = await check_db_connection()
    if not db_ok:
        return JSONResponse(status_code=503, content={"ready": False, "database": "down"})
    return {"ready": True, "database": "up"}
