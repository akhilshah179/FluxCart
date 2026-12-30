import logging
import random
from datetime import timedelta
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from ..config import settings
from ..database import get_db
from ..models import db_models
from ..models.db_models import utcnow
from ..services.pricing_engine import pricing_engine
from ..services.websocket_manager import manager
from .auth import get_current_admin

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin", tags=["admin"])


async def notify_discord(title: str, description: str, color: int = 0xFF0000):
    webhook_url = settings.DISCORD_WEBHOOK_URL
    if not webhook_url:
        return
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                webhook_url,
                json={"embeds": [{"title": title, "description": description, "color": color}]},
            )
    except Exception as exc:
        logger.warning("Discord webhook failed: %s", exc)


@router.get("/dashboard/stats")
async def get_dashboard_stats(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=500),
    search: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    query = select(db_models.Product)
    if search:
        query = query.where(db_models.Product.name.ilike(f"%{search.strip()}%"))

    total_count = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    products = (await db.execute(query.offset(skip).limit(limit))).scalars().all()

    purchase_rows = (await db.execute(
        select(db_models.Event.product_id, func.count(db_models.Event.id))
        .where(db_models.Event.event_type == db_models.EventType.PURCHASE)
        .group_by(db_models.Event.product_id)
    )).all()
    purchase_counts = {row[0]: row[1] for row in purchase_rows}

    click_rows = (await db.execute(
        select(db_models.Event.product_id, func.count(db_models.Event.id))
        .where(db_models.Event.event_type == db_models.EventType.CLICK)
        .group_by(db_models.Event.product_id)
    )).all()
    db_clicks = {row[0]: row[1] for row in click_rows}

    batch_predictions = await pricing_engine.get_batch_predictions(products)

    stats = []
    for i, product in enumerate(products):
        mult, c_redis, v_redis = batch_predictions[i]
        total_clicks = max(c_redis, db_clicks.get(product.id, 0))
        total_views = max(v_redis, total_clicks)
        total_purchases = purchase_counts.get(product.id, 0)

        scarcity_score = 40 if product.stock == 0 else (30 if product.stock < 5 else (15 if product.stock < 10 else 5))
        activity_score = min(50, int(total_clicks * 4 + total_purchases * 8))
        demand_score = min(100, max(0, activity_score + scarcity_score + int((mult - 1.0) * 50)))

        stats.append({
            "product_id": product.id,
            "name": product.name,
            "category": product.category,
            "status": product.status,
            "clicks": int(total_clicks),
            "views": int(total_views),
            "purchases": int(total_purchases),
            "current_price": product.current_price,
            "base_price": product.base_price,
            "demand_score": demand_score,
            "stock": product.stock,
            "stock_factor": round((mult - 1.0) * 100, 1),
        })

    return {"items": stats, "total": total_count, "skip": skip, "limit": limit}


@router.post("/pricing/recalculate")
async def recalculate_prices(
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    products = (await db.execute(select(db_models.Product))).scalars().all()
    updates = []
    for product in products:
        new_price = await pricing_engine.update_product_price(db, product)
        updates.append({"product_id": product.id, "new_price": new_price})
    await db.commit()

    await manager.broadcast({"type": "price_update", "updates": updates})
    await notify_discord("Prices Recalculated", f"Recalculated prices for {len(updates)} products.", 0x00FF00)
    return {"status": "success", "updates": updates}


@router.get("/analytics/overview")
async def get_analytics_overview(
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    # Real event counts (NO fake hardcoded fallbacks!)
    ev_rows = (await db.execute(
        select(db_models.Event.event_type, func.count(db_models.Event.id))
        .group_by(db_models.Event.event_type)
    )).all()
    event_stats = {row[0]: int(row[1]) for row in ev_rows}

    purchases = event_stats.get(db_models.EventType.PURCHASE, 0)
    clicks = event_stats.get(db_models.EventType.CLICK, 0)
    add_to_cart = event_stats.get(db_models.EventType.ADD_TO_CART, 0)
    conv_rate = round((purchases / clicks) * 100, 2) if clicks > 0 else 0.0

    # Real revenue from non-cancelled Orders table
    revenue = float(
        (await db.execute(
            select(func.coalesce(func.sum(db_models.Order.total_amount), 0.0))
            .where(db_models.Order.status != db_models.OrderStatus.CANCELLED)
        )).scalar() or 0.0
    )
    total_orders = int((await db.execute(select(func.count(db_models.Order.id)))).scalar() or 0)
    total_users = int((await db.execute(select(func.count(db_models.User.id)))).scalar() or 0)
    pending_products = int(
        (await db.execute(
            select(func.count(db_models.Product.id)).where(db_models.Product.status == "pending")
        )).scalar() or 0
    )

    total_products, total_stock = (await db.execute(
        select(func.count(db_models.Product.id), func.coalesce(func.sum(db_models.Product.stock), 0))
    )).first()

    critical_stock_count = int((await db.execute(
        select(func.count(db_models.Product.id)).where(db_models.Product.stock < 5, db_models.Product.stock > 0)
    )).scalar() or 0)
    low_stock_count = int((await db.execute(
        select(func.count(db_models.Product.id)).where(db_models.Product.stock < 10, db_models.Product.stock >= 5)
    )).scalar() or 0)
    oos_count = int((await db.execute(
        select(func.count(db_models.Product.id)).where(db_models.Product.stock == 0)
    )).scalar() or 0)

    return {
        "total_clicks": clicks,
        "total_purchases": purchases,
        "total_add_to_cart": add_to_cart,
        "total_orders": total_orders,
        "total_users": total_users,
        "total_revenue": round(revenue, 2),
        "conversion_rate": conv_rate,
        "total_products": int(total_products or 0),
        "pending_products": pending_products,
        "total_stock": int(total_stock or 0),
        "critical_stock_count": critical_stock_count,
        "low_stock_count": low_stock_count,
        "out_of_stock_count": oos_count,
        "pricing_model": pricing_engine.get_health(),
    }


@router.get("/analytics/trends")
async def get_analytics_trends(
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    return await get_analytics_traffic(db, admin)


@router.get("/analytics/traffic")
async def get_analytics_traffic(
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    now = utcnow()
    traffic_points = []
    for i in range(6, -1, -1):
        slot_time = now - timedelta(minutes=i * 5)
        start_w = slot_time - timedelta(minutes=2, seconds=30)
        end_w = slot_time + timedelta(minutes=2, seconds=30)
        count = int((await db.execute(
            select(func.count(db_models.Event.id))
            .where(db_models.Event.timestamp >= start_w, db_models.Event.timestamp <= end_w)
        )).scalar() or 0)
        traffic_points.append({"time": slot_time.strftime("%H:%M"), "count": count})
    return traffic_points


@router.get("/pricing/explain/{product_id}")
async def explain_pricing(
    product_id: int,
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    product = (await db.execute(
        select(db_models.Product).where(db_models.Product.id == product_id)
    )).scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    multiplier, clicks, views = await pricing_engine.get_ai_prediction(product.id, product.stock, product.base_price)
    ev_rows = (await db.execute(
        select(db_models.Event.event_type, func.count(db_models.Event.id))
        .where(db_models.Event.product_id == product_id)
        .group_by(db_models.Event.event_type)
    )).all()
    event_counts = {row[0]: int(row[1]) for row in ev_rows}

    return {
        "product_id": product.id,
        "name": product.name,
        "base_price": product.base_price,
        "current_price": product.current_price,
        "stock": product.stock,
        "multiplier": round(multiplier, 4),
        "ai_markup_pct": round((multiplier - 1.0) * 100, 1),
        "views": int(views),
        "clicks": int(clicks),
        "add_to_cart": event_counts.get(db_models.EventType.ADD_TO_CART, 0),
        "purchases": event_counts.get(db_models.EventType.PURCHASE, 0),
        "is_ai": pricing_engine.model is not None,
        "model_version": pricing_engine.metadata.get("version", "fallback"),
    }


@router.post("/inventory/restock")
async def restock_inventory(
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    products = (await db.execute(select(db_models.Product))).scalars().all()
    restocked = []
    for product in products:
        added = random.randint(20, 50)
        new_stock = min(product.stock + added, 200)
        product.stock = new_stock
        product.available_stock = new_stock
        restocked.append({"product_id": product.id, "name": product.name, "new_stock": product.stock})
    await db.commit()

    await manager.broadcast({"type": "inventory_update", "restocked": restocked})
    await notify_discord("Mass Restock", f"Restocked {len(restocked)} products.", 0x00FF00)
    return {"status": "success", "restocked_count": len(restocked), "products": restocked}


@router.post("/inventory/restock/{product_id}")
async def restock_single(
    product_id: int,
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    product = (await db.execute(
        select(db_models.Product).where(db_models.Product.id == product_id)
    )).scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    added = random.randint(20, 50)
    new_stock = min(product.stock + added, 200)
    product.stock = new_stock
    product.available_stock = new_stock
    await db.commit()
    await manager.broadcast({"type": "inventory_update", "restocked": [{"product_id": product.id, "name": product.name, "new_stock": new_stock}]})
    return {"status": "success", "product": {"product_id": product.id, "new_stock": new_stock}}


@router.post("/pricing/override/{product_id}")
async def override_price(
    product_id: int,
    new_price: float = Query(..., gt=0),
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    product = (await db.execute(
        select(db_models.Product).where(db_models.Product.id == product_id)
    )).scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    product.current_price = round(new_price, 2)
    await db.commit()
    await manager.broadcast({"type": "price_update", "updates": [{"product_id": product.id, "new_price": product.current_price}]})
    return {"status": "success", "product_id": product.id, "new_price": product.current_price}


@router.get("/inventory/status")
async def get_inventory_status(
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    rows = (await db.execute(
        select(db_models.Product.id, db_models.Product.name, db_models.Product.stock, db_models.Product.category)
        .order_by(db_models.Product.stock.asc())
    )).all()
    return [
        {
            "product_id": r[0],
            "name": r[1],
            "stock": r[2],
            "category": r[3],
            "status": "out_of_stock" if r[2] == 0 else ("critical" if r[2] < 5 else ("low" if r[2] < 10 else "normal")),
        }
        for r in rows
    ]


# ── Seller Product Approval Workflow ──

@router.get("/products/pending")
async def list_pending_products(
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    prods = (await db.execute(
        select(db_models.Product)
        .options(selectinload(db_models.Product.seller))
        .where(db_models.Product.status == "pending")
        .order_by(db_models.Product.id.desc())
    )).scalars().all()
    return [
        {
            "id": p.id,
            "name": p.name,
            "category": p.category,
            "base_price": p.base_price,
            "stock": p.stock,
            "status": p.status,
            "seller_email": p.seller.email if p.seller else None,
            "image_url": p.image_url,
        }
        for p in prods
    ]


@router.put("/products/{product_id}/status")
async def update_product_approval_status(
    product_id: int,
    status_val: str,
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    clean = status_val.strip().lower()
    if clean not in ("approved", "pending", "rejected"):
        raise HTTPException(status_code=400, detail="Status must be 'approved', 'pending', or 'rejected'.")

    product = (await db.execute(
        select(db_models.Product).where(db_models.Product.id == product_id)
    )).scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    product.status = clean
    await db.commit()
    return {"status": "success", "product_id": product.id, "new_status": clean}


# ── User Management ──

@router.get("/users")
async def get_all_users(
    skip: int = 0,
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    users = (await db.execute(
        select(db_models.User).order_by(db_models.User.id.desc()).offset(skip).limit(limit)
    )).scalars().all()

    orders_res = (await db.execute(
        select(
            db_models.Order.user_id,
            func.count(db_models.Order.id),
            func.coalesce(func.sum(db_models.Order.total_amount), 0.0),
        ).group_by(db_models.Order.user_id)
    )).all()
    order_stats = {row[0]: {"count": row[1], "spent": round(float(row[2]), 2)} for row in orders_res}

    return [
        {
            "id": u.id,
            "email": u.email,
            "name": u.name or u.email.split("@")[0].capitalize(),
            "role": u.role.value if hasattr(u.role, "value") else str(u.role).lower(),
            "wallet_balance": round(u.wallet_balance or 0.0, 2),
            "referral_code": u.referral_code,
            "is_active": u.is_active,
            "created_at": u.created_at.isoformat() if u.created_at else None,
            "orders_count": order_stats.get(u.id, {"count": 0, "spent": 0.0})["count"],
            "total_spent": order_stats.get(u.id, {"count": 0, "spent": 0.0})["spent"],
        }
        for u in users
    ]


@router.post("/users/{user_id}/role")
async def update_user_role(
    user_id: int,
    new_role: str,
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    user = (await db.execute(select(db_models.User).where(db_models.User.id == user_id))).scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    clean_role = new_role.strip().lower()
    if clean_role == "admin":
        user.role = db_models.UserRole.ADMIN
    elif clean_role == "seller":
        user.role = db_models.UserRole.SELLER
    elif clean_role == "user":
        user.role = db_models.UserRole.USER
    else:
        raise HTTPException(status_code=400, detail="Role must be 'user', 'seller', or 'admin'.")

    await db.commit()
    return {"status": "success", "user_id": user.id, "new_role": clean_role}


# ── Order Management ──

@router.get("/orders")
async def get_all_orders(
    skip: int = 0,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    orders = (await db.execute(
        select(db_models.Order)
        .options(selectinload(db_models.Order.items).selectinload(db_models.OrderItem.product))
        .order_by(db_models.Order.created_at.desc())
        .offset(skip)
        .limit(limit)
    )).scalars().all()

    user_ids = {o.user_id for o in orders}
    users_map = {}
    if user_ids:
        u_rows = (await db.execute(select(db_models.User).where(db_models.User.id.in_(user_ids)))).scalars().all()
        users_map = {u.id: u for u in u_rows}

    return [
        {
            "id": o.id,
            "order_number": o.order_number,
            "user_id": o.user_id,
            "user_email": users_map[o.user_id].email if o.user_id in users_map else f"User #{o.user_id}",
            "user_name": users_map[o.user_id].name if o.user_id in users_map else "Customer",
            "total_amount": round(o.total_amount, 2),
            "status": o.status.value if hasattr(o.status, "value") else (o.status or "processing"),
            "items": [
                {
                    "product_id": oi.product_id,
                    "product_name": oi.product.name if oi.product else f"Product #{oi.product_id}",
                    "quantity": oi.quantity,
                    "price": oi.price_at_time,
                }
                for oi in o.items
            ],
            "created_at": o.created_at.isoformat() if o.created_at else None,
        }
        for o in orders
    ]


@router.put("/orders/{order_id}/status")
async def update_order_status(
    order_id: int,
    status_val: str,
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    order = (await db.execute(select(db_models.Order).where(db_models.Order.id == order_id))).scalars().first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    clean_status = status_val.strip().lower()
    mapping = {
        "processing": (db_models.OrderStatus.PROCESSING, "PROCESSING"),
        "shipped": (db_models.OrderStatus.SHIPPED, "SHIPPED"),
        "out_for_delivery": (db_models.OrderStatus.OUT_FOR_DELIVERY, "OUT_FOR_DELIVERY"),
        "delivered": (db_models.OrderStatus.DELIVERED, "DELIVERED"),
        "cancelled": (db_models.OrderStatus.CANCELLED, "CANCELLED"),
    }
    if clean_status not in mapping:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status '{status_val}'. Allowed: {', '.join(mapping.keys())}",
        )

    order.status, order.order_status = mapping[clean_status]
    await db.commit()
    return {"status": "success", "order_id": order.id, "new_status": clean_status}
