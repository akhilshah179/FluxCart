import json
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import joinedload, selectinload

from ..database import get_db
from ..models import db_models, schemas
from ..services.pricing_engine import pricing_engine
from ..services.recommendation_engine import recommendation_engine
from ..services.referral_service import process_referral_reward_for_order
from ..services.websocket_manager import manager
from .auth import get_current_user

router = APIRouter(prefix="/orders", tags=["orders"])


def _effective_stock(product: db_models.Product, variant: Optional[db_models.ProductVariant]) -> int:
    if variant:
        return int(variant.stock or 0)
    if product.available_stock is not None:
        return int(product.available_stock)
    return int(product.stock or 0)


async def _load_order_full(db: AsyncSession, order_id: int) -> db_models.Order:
    res = await db.execute(
        select(db_models.Order)
        .options(
            selectinload(db_models.Order.items)
            .selectinload(db_models.OrderItem.product)
            .selectinload(db_models.Product.variants),
            selectinload(db_models.Order.items).selectinload(db_models.OrderItem.variant),
        )
        .where(db_models.Order.id == order_id)
    )
    return res.scalars().first()


@router.post("/buy-now", response_model=schemas.OrderResponse)
async def buy_now_order(
    req: schemas.OrderBuyNowRequest,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    """
    Direct instant purchase flow (Buy Now).
    Revalidates product, variant, dynamic price on the server, stock, and address.
    Supports idempotency_key to prevent duplicate orders on retries/double-clicks.
    """
    if req.idempotency_key:
        existing_res = await db.execute(
            select(db_models.Order).where(
                db_models.Order.user_id == user.id,
                db_models.Order.idempotency_key == req.idempotency_key,
            )
        )
        existing_order = existing_res.scalars().first()
        if existing_order:
            return await _load_order_full(db, existing_order.id)

    product = (await db.execute(
        select(db_models.Product).where(db_models.Product.id == req.product_id)
    )).scalars().first()
    if not product or product.status != "approved":
        raise HTTPException(status_code=404, detail="Product not found or unavailable")

    variant = None
    if req.variant_id:
        variant = (await db.execute(
            select(db_models.ProductVariant).where(
                db_models.ProductVariant.id == req.variant_id,
                db_models.ProductVariant.product_id == req.product_id,
                db_models.ProductVariant.is_active == True,
            )
        )).scalars().first()
        if not variant:
            raise HTTPException(status_code=400, detail="Invalid or inactive product variant selected")

    available_stock = _effective_stock(product, variant)
    if available_stock < req.quantity:
        raise HTTPException(
            status_code=400,
            detail=f"Requested quantity ({req.quantity}) exceeds available stock ({available_stock})",
        )

    # Server-side dynamic price authority
    mult, _, _ = await pricing_engine.get_ai_prediction(product.id, product.stock, product.base_price)
    calc_price = max(
        round(product.base_price * 0.23, 2),
        min(round(product.base_price * 2.00, 2), round(product.base_price * mult, 2)),
    )
    unit_price = round(calc_price + float(variant.price_modifier or 0.0 if variant else 0.0), 2)
    delivery_fee = 0.0
    total_amount = round((unit_price * req.quantity) + delivery_fee, 2)

    address = (await db.execute(
        select(db_models.Address).where(
            db_models.Address.id == req.address_id,
            db_models.Address.user_id == user.id,
        )
    )).scalars().first()
    if not address:
        raise HTTPException(status_code=404, detail="Selected delivery address not found")

    delivery_address_json = json.dumps({
        "id": address.id,
        "name": address.name,
        "phone": address.phone,
        "address_line": address.address_line,
        "address_line_2": address.address_line_2,
        "city": address.city,
        "state": address.state,
        "pincode": address.pincode,
        "country": address.country or "United States",
        "address_type": address.address_type or "Home",
    })

    order_number = f"ORD-{uuid.uuid4().hex[:8].upper()}"
    order = db_models.Order(
        order_number=order_number,
        user_id=user.id,
        seller_id=product.seller_id,
        total_amount=total_amount,
        delivery_charges=delivery_fee,
        order_status="PLACED",
        payment_status="PENDING",
        idempotency_key=req.idempotency_key,
        status=db_models.OrderStatus.PROCESSING,
        delivery_address=delivery_address_json,
    )
    db.add(order)
    await db.flush()

    db.add(db_models.OrderItem(
        order_id=order.id,
        product_id=product.id,
        variant_id=variant.id if variant else None,
        seller_id=product.seller_id,
        quantity=req.quantity,
        price_at_time=unit_price,
    ))

    if variant:
        variant.stock = max(0, variant.stock - req.quantity)
        variant.sold_stock = (variant.sold_stock or 0) + req.quantity

    product.available_stock = max(0, _effective_stock(product, None) - req.quantity)
    product.stock = max(0, product.stock - req.quantity)
    product.sold_stock = (product.sold_stock or 0) + req.quantity

    db.add(db_models.Event(
        user_id=user.id,
        product_id=product.id,
        event_type=db_models.EventType.PURCHASE,
    ))

    await process_referral_reward_for_order(db, order)
    await db.commit()
    await recommendation_engine.invalidate_user(user.id)

    await manager.broadcast({
        "type": "purchase_completed",
        "user_id": user.id,
        "order_id": order.id,
        "order_number": order_number,
    })

    return await _load_order_full(db, order.id)


@router.post("/", response_model=schemas.OrderResponse)
async def create_order_from_cart(
    req: schemas.OrderCreateRequest,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    """Checkout all items in the authenticated user's cart atomically."""
    if req.idempotency_key:
        existing_order = (await db.execute(
            select(db_models.Order).where(
                db_models.Order.user_id == user.id,
                db_models.Order.idempotency_key == req.idempotency_key,
            )
        )).scalars().first()
        if existing_order:
            return await _load_order_full(db, existing_order.id)

    cart_items = (await db.execute(
        select(db_models.CartItem)
        .options(
            joinedload(db_models.CartItem.product),
            joinedload(db_models.CartItem.variant),
        )
        .where(db_models.CartItem.user_id == user.id)
    )).scalars().all()
    if not cart_items:
        raise HTTPException(status_code=400, detail="Your cart is empty")

    address = (await db.execute(
        select(db_models.Address).where(
            db_models.Address.id == req.address_id,
            db_models.Address.user_id == user.id,
        )
    )).scalars().first()
    if not address:
        raise HTTPException(status_code=404, detail="Selected delivery address not found")

    delivery_address_json = json.dumps({
        "id": address.id,
        "name": address.name,
        "phone": address.phone,
        "address_line": address.address_line,
        "address_line_2": address.address_line_2,
        "city": address.city,
        "state": address.state,
        "pincode": address.pincode,
        "country": address.country or "United States",
        "address_type": address.address_type or "Home",
    })

    order_items_data = []
    grand_total = 0.0

    for citem in cart_items:
        product = citem.product
        variant = citem.variant

        if not product or product.status != "approved":
            raise HTTPException(status_code=400, detail=f"Product #{citem.product_id} is unavailable")

        available_stock = _effective_stock(product, variant)
        if available_stock < citem.quantity:
            raise HTTPException(
                status_code=400,
                detail=f"Item {product.name} out of stock. Available: {available_stock}",
            )

        mult, _, _ = await pricing_engine.get_ai_prediction(product.id, product.stock, product.base_price)
        calc_price = max(
            round(product.base_price * 0.23, 2),
            min(round(product.base_price * 2.00, 2), round(product.base_price * mult, 2)),
        )
        unit_price = round(calc_price + float(variant.price_modifier or 0.0 if variant else 0.0), 2)
        grand_total += round(unit_price * citem.quantity, 2)
        order_items_data.append((citem, product, variant, citem.quantity, unit_price))

    order_number = f"ORD-{uuid.uuid4().hex[:8].upper()}"
    order = db_models.Order(
        order_number=order_number,
        user_id=user.id,
        seller_id=order_items_data[0][1].seller_id if order_items_data else None,
        total_amount=round(grand_total, 2),
        delivery_charges=0.0,
        order_status="PLACED",
        payment_status="PENDING",
        idempotency_key=req.idempotency_key,
        status=db_models.OrderStatus.PROCESSING,
        delivery_address=delivery_address_json,
    )
    db.add(order)
    await db.flush()

    for citem, product, variant, qty, price in order_items_data:
        db.add(db_models.OrderItem(
            order_id=order.id,
            product_id=product.id,
            variant_id=variant.id if variant else None,
            seller_id=product.seller_id,
            quantity=qty,
            price_at_time=price,
        ))
        db.add(db_models.Event(
            user_id=user.id,
            product_id=product.id,
            event_type=db_models.EventType.PURCHASE,
        ))

        if variant:
            variant.stock = max(0, variant.stock - qty)
            variant.sold_stock = (variant.sold_stock or 0) + qty

        product.available_stock = max(0, _effective_stock(product, None) - qty)
        product.stock = max(0, product.stock - qty)
        product.sold_stock = (product.sold_stock or 0) + qty

        # FIXED: delete the actual cart item for each row, not just the last loop variable!
        await db.delete(citem)

    await process_referral_reward_for_order(db, order)
    await db.commit()
    await recommendation_engine.invalidate_user(user.id)

    await manager.broadcast({
        "type": "purchase_completed",
        "user_id": user.id,
        "order_id": order.id,
        "order_number": order_number,
    })

    return await _load_order_full(db, order.id)


@router.get("/", response_model=List[schemas.OrderResponse])
async def list_user_orders(
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    result = await db.execute(
        select(db_models.Order)
        .options(
            selectinload(db_models.Order.items)
            .selectinload(db_models.OrderItem.product)
            .selectinload(db_models.Product.variants),
            selectinload(db_models.Order.items).selectinload(db_models.OrderItem.variant),
        )
        .where(db_models.Order.user_id == user.id)
        .order_by(db_models.Order.created_at.desc())
    )
    return result.scalars().all()


@router.get("/{order_id}", response_model=schemas.OrderResponse)
async def get_order_by_id(
    order_id: int,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    order = await _load_order_full(db, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    if order.user_id != user.id and user.role != db_models.UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Access denied")
    return order


@router.put("/{order_id}/cancel")
async def cancel_order_endpoint(
    order_id: int,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    order = (await db.execute(
        select(db_models.Order).where(db_models.Order.id == order_id)
    )).scalars().first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    if order.user_id != user.id and user.role != db_models.UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Access denied")

    current_status = order.status.value if hasattr(order.status, "value") else (order.status or "processing")
    if current_status != "processing":
        raise HTTPException(
            status_code=400,
            detail=f"Cannot cancel order with status '{current_status}'. Only 'processing' orders can be cancelled.",
        )

    order.status = db_models.OrderStatus.CANCELLED
    order.order_status = "CANCELLED"

    items = (await db.execute(
        select(db_models.OrderItem).where(db_models.OrderItem.order_id == order.id)
    )).scalars().all()
    for item in items:
        product = (await db.execute(
            select(db_models.Product).where(db_models.Product.id == item.product_id)
        )).scalars().first()
        if product:
            product.stock += item.quantity
            product.available_stock = (product.available_stock or 0) + item.quantity
            product.sold_stock = max(0, (product.sold_stock or 0) - item.quantity)
        if item.variant_id:
            variant = (await db.execute(
                select(db_models.ProductVariant).where(db_models.ProductVariant.id == item.variant_id)
            )).scalars().first()
            if variant:
                variant.stock += item.quantity
                variant.sold_stock = max(0, (variant.sold_stock or 0) - item.quantity)

    await db.commit()
    return {"status": "cancelled", "order_id": order.id}
