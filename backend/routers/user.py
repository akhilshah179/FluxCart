import json
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import joinedload, selectinload

from ..database import get_db
from ..models import db_models, schemas
from ..services.recommendation_engine import recommendation_engine
from .auth import get_current_user

router = APIRouter(prefix="/user", tags=["user"])
users_me_router = APIRouter(prefix="/users", tags=["users"])


@router.get("/profile", response_model=schemas.UserResponse)
async def get_profile(user: db_models.User = Depends(get_current_user)):
    return user


@users_me_router.get("/me", response_model=schemas.UserResponse)
async def get_me(user: db_models.User = Depends(get_current_user)):
    return user


@router.get("/recommendations", response_model=List[schemas.ProductResponse])
async def get_recommendations(
    limit: int = 12,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    return await recommendation_engine.get_recommendations(db, user.id, limit=min(max(limit, 1), 30))


@router.get("/orders/{user_id}")
async def get_orders(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    if user.id != user_id and user.role != db_models.UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Access denied")

    orders = (await db.execute(
        select(db_models.Order)
        .options(selectinload(db_models.Order.items).selectinload(db_models.OrderItem.product))
        .where(db_models.Order.user_id == user_id)
        .order_by(db_models.Order.created_at.desc())
    )).scalars().all()

    return [
        {
            "order_id": order.id,
            "order_number": order.order_number,
            "total_amount": order.total_amount,
            "status": order.status.value if order.status else "processing",
            "created_at": order.created_at.isoformat(),
            "items": [
                {
                    "product_id": item.product_id,
                    "product_name": item.product.name if item.product else f"Product #{item.product_id}",
                    "image_url": item.product.image_url if item.product else None,
                    "quantity": item.quantity,
                    "price": item.price_at_time,
                }
                for item in order.items
            ],
        }
        for order in orders
    ]


@router.get("/analytics/{user_id}")
async def get_user_analytics(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    if user.id != user_id and user.role != db_models.UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Access denied")

    summary = await db.execute(
        select(
            func.count(db_models.Order.id),
            func.coalesce(func.sum(db_models.Order.total_amount), 0.0),
        ).where(db_models.Order.user_id == user_id)
    )
    total_orders, total_spent = summary.first()

    items_agg = await db.execute(
        select(func.coalesce(func.sum(db_models.OrderItem.quantity), 0))
        .select_from(db_models.OrderItem)
        .join(db_models.Order, db_models.OrderItem.order_id == db_models.Order.id)
        .where(db_models.Order.user_id == user_id)
    )
    total_items = items_agg.scalar() or 0

    cat_row = await db.execute(
        select(db_models.Product.category, func.sum(db_models.OrderItem.quantity).label("qty"))
        .select_from(db_models.OrderItem)
        .join(db_models.Order, db_models.OrderItem.order_id == db_models.Order.id)
        .join(db_models.Product, db_models.OrderItem.product_id == db_models.Product.id)
        .where(db_models.Order.user_id == user_id)
        .group_by(db_models.Product.category)
        .order_by(func.sum(db_models.OrderItem.quantity).desc())
        .limit(1)
    )
    cat = cat_row.first()

    return {
        "total_orders": int(total_orders),
        "total_spent": round(float(total_spent), 2),
        "total_items_bought": int(total_items),
        "most_bought_category": cat[0] if cat else None,
    }


@router.put("/profile/update")
async def update_profile(
    data: schemas.UserUpdate,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    if data.name is not None:
        user.name = data.name.strip()
    if data.email is not None:
        clean_email = data.email.strip().lower()
        existing = await db.execute(
            select(db_models.User).where(
                and_(db_models.User.email == clean_email, db_models.User.id != user.id)
            )
        )
        if existing.scalars().first():
            raise HTTPException(status_code=400, detail="Email already in use")
        user.email = clean_email
    await db.commit()
    await db.refresh(user)
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role.value if hasattr(user.role, "value") else str(user.role),
        "referral_code": user.referral_code,
        "wallet_balance": round(user.wallet_balance or 0.0, 2),
        "created_at": user.created_at.isoformat(),
    }


@router.get("/order/{order_id}")
async def get_order_detail(
    order_id: int,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    order = (await db.execute(
        select(db_models.Order)
        .options(selectinload(db_models.Order.items).selectinload(db_models.OrderItem.product))
        .where(db_models.Order.id == order_id)
    )).scalars().first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    if order.user_id != user.id and user.role != db_models.UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Access denied")

    return {
        "order_id": order.id,
        "order_number": order.order_number,
        "total_amount": order.total_amount,
        "status": order.status.value if order.status else "processing",
        "delivery_address": json.loads(order.delivery_address) if order.delivery_address else None,
        "created_at": order.created_at.isoformat(),
        "items": [
            {
                "product_id": item.product_id,
                "product_name": item.product.name if item.product else f"Product #{item.product_id}",
                "image_url": item.product.image_url if item.product else None,
                "quantity": item.quantity,
                "price": item.price_at_time,
            }
            for item in order.items
        ],
    }


@router.put("/order/cancel/{order_id}")
async def cancel_order(
    order_id: int,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    from .orders import cancel_order_endpoint
    return await cancel_order_endpoint(order_id, db, user)


# ── Address Management (mounted on existing users_me_router so /users/me is NOT overwritten!) ──

@users_me_router.get("/me/addresses", response_model=List[schemas.AddressResponse])
async def get_my_addresses(
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    result = await db.execute(
        select(db_models.Address)
        .where(db_models.Address.user_id == user.id)
        .order_by(db_models.Address.is_default.desc(), db_models.Address.id.desc())
    )
    return result.scalars().all()


@users_me_router.post("/me/addresses", response_model=schemas.AddressResponse)
async def create_my_address(
    data: schemas.AddressCreate,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    if data.is_default:
        existing = (await db.execute(
            select(db_models.Address).where(
                and_(db_models.Address.user_id == user.id, db_models.Address.is_default == True)
            )
        )).scalars().all()
        for addr in existing:
            addr.is_default = False

    address = db_models.Address(
        user_id=user.id,
        name=data.name,
        phone=data.phone,
        address_line=data.address_line,
        address_line_2=data.address_line_2,
        city=data.city,
        state=data.state,
        pincode=data.pincode,
        country=data.country or "United States",
        address_type=data.address_type or "Home",
        is_default=data.is_default,
    )
    db.add(address)
    await db.commit()
    await db.refresh(address)
    return address


@users_me_router.put("/me/addresses/{address_id}", response_model=schemas.AddressResponse)
async def update_my_address(
    address_id: int,
    data: schemas.AddressUpdate,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    address = (await db.execute(
        select(db_models.Address).where(db_models.Address.id == address_id)
    )).scalars().first()
    if not address:
        raise HTTPException(status_code=404, detail="Address not found")
    if address.user_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied")

    update_data = data.model_dump(exclude_unset=True)
    if update_data.get("is_default"):
        existing = (await db.execute(
            select(db_models.Address).where(
                and_(
                    db_models.Address.user_id == user.id,
                    db_models.Address.is_default == True,
                    db_models.Address.id != address_id,
                )
            )
        )).scalars().all()
        for addr in existing:
            addr.is_default = False

    for key, value in update_data.items():
        setattr(address, key, value)

    await db.commit()
    await db.refresh(address)
    return address


@users_me_router.delete("/me/addresses/{address_id}")
async def delete_my_address(
    address_id: int,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    address = (await db.execute(
        select(db_models.Address).where(db_models.Address.id == address_id)
    )).scalars().first()
    if not address:
        raise HTTPException(status_code=404, detail="Address not found")
    if address.user_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied")

    await db.delete(address)
    await db.commit()
    return {"status": "deleted"}


@router.get("/addresses/{user_id}")
async def get_addresses(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    if user.id != user_id:
        raise HTTPException(status_code=403, detail="Access denied")
    return await get_my_addresses(db, user)


@router.post("/address/add")
async def add_address(
    data: schemas.AddressCreate,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    return await create_my_address(data, db, user)


@router.put("/address/update/{address_id}")
async def update_address(
    address_id: int,
    data: schemas.AddressUpdate,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    return await update_my_address(address_id, data, db, user)


@router.delete("/address/{address_id}")
async def delete_address(
    address_id: int,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    return await delete_my_address(address_id, db, user)


# ── Wishlist ──

@router.get("/wishlist/{user_id}")
async def get_wishlist(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    if user.id != user_id:
        raise HTTPException(status_code=403, detail="Access denied")
    result = await db.execute(
        select(db_models.Wishlist)
        .options(joinedload(db_models.Wishlist.product))
        .where(db_models.Wishlist.user_id == user_id)
        .order_by(db_models.Wishlist.added_at.desc())
    )
    items = result.scalars().all()
    return [
        {
            "id": item.id,
            "product_id": item.product_id,
            "added_at": item.added_at.isoformat() if item.added_at else None,
            "product": {
                "id": item.product.id,
                "name": item.product.name,
                "description": item.product.description,
                "base_price": item.product.base_price,
                "current_price": item.product.current_price,
                "stock": item.product.stock,
                "category": item.product.category,
                "image_url": item.product.image_url,
            }
            if item.product
            else None,
        }
        for item in items
    ]


@router.post("/wishlist/add")
async def add_to_wishlist(
    data: schemas.WishlistAdd,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    target_user_id = data.user_id if data.user_id is not None else user.id
    if user.id != target_user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    existing = (await db.execute(
        select(db_models.Wishlist).where(
            and_(
                db_models.Wishlist.user_id == user.id,
                db_models.Wishlist.product_id == data.product_id,
            )
        )
    )).scalars().first()
    if existing:
        return {"status": "already_exists", "product_id": data.product_id}

    prod = (await db.execute(
        select(db_models.Product).where(db_models.Product.id == data.product_id)
    )).scalars().first()
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found")

    db.add(db_models.Wishlist(user_id=user.id, product_id=data.product_id))
    await db.commit()
    await recommendation_engine.invalidate_user(user.id)
    return {"status": "added", "product_id": data.product_id}


@router.delete("/wishlist/remove/{user_id}/{product_id}")
async def remove_from_wishlist(
    user_id: int,
    product_id: int,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    if user.id != user_id:
        raise HTTPException(status_code=403, detail="Access denied")

    item = (await db.execute(
        select(db_models.Wishlist).where(
            and_(
                db_models.Wishlist.user_id == user_id,
                db_models.Wishlist.product_id == product_id,
            )
        )
    )).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not in wishlist")

    await db.delete(item)
    await db.commit()
    await recommendation_engine.invalidate_user(user.id)
    return {"status": "removed"}


# ── Recently Viewed ──

@router.get("/recently-viewed", response_model=List[schemas.ProductResponse])
async def get_recently_viewed(
    limit: int = 12,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    items = (await db.execute(
        select(db_models.RecentlyViewed)
        .options(selectinload(db_models.RecentlyViewed.product).selectinload(db_models.Product.variants))
        .where(db_models.RecentlyViewed.user_id == user.id)
        .order_by(db_models.RecentlyViewed.viewed_at.desc())
        .limit(limit * 3)
    )).scalars().all()
    seen = set()
    prods = []
    for item in items:
        if item.product and item.product_id not in seen and item.product.status == "approved":
            seen.add(item.product_id)
            prods.append(item.product)
            if len(prods) >= limit:
                break
    return prods


# ── Buy Again ──

@router.get("/buy-again", response_model=List[schemas.ProductResponse])
async def get_buy_again(
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    order_items = (await db.execute(
        select(db_models.OrderItem)
        .options(selectinload(db_models.OrderItem.product).selectinload(db_models.Product.variants))
        .join(db_models.Order, db_models.OrderItem.order_id == db_models.Order.id)
        .where(db_models.Order.user_id == user.id)
        .order_by(db_models.Order.created_at.desc())
    )).scalars().all()
    seen = set()
    buy_again_products = []
    for item in order_items:
        if item.product and item.product_id not in seen:
            seen.add(item.product_id)
            buy_again_products.append(item.product)
    return buy_again_products
