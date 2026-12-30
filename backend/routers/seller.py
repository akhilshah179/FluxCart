import json
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import joinedload, selectinload

from ..database import get_db
from ..models import db_models, schemas
from .auth import get_current_seller_or_admin, get_current_user

router = APIRouter(prefix="/seller", tags=["seller"])


@router.post("/register", response_model=schemas.SellerProfileResponse)
async def register_seller(
    data: schemas.SellerRegister,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    profile = (await db.execute(
        select(db_models.SellerProfile).where(db_models.SellerProfile.user_id == user.id)
    )).scalars().first()
    if profile:
        profile.store_name = data.store_name.strip()
        if data.store_description is not None:
            profile.store_description = data.store_description.strip()
    else:
        profile = db_models.SellerProfile(
            user_id=user.id,
            store_name=data.store_name.strip(),
            store_description=data.store_description.strip() if data.store_description else None,
            status="active",
        )
        db.add(profile)

    # Preserve ADMIN role if an admin registers a store
    if user.role != db_models.UserRole.ADMIN:
        user.role = db_models.UserRole.SELLER
    await db.commit()
    await db.refresh(profile)
    return profile


@router.get("/me", response_model=schemas.SellerProfileResponse)
async def get_seller_profile(
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_seller_or_admin),
):
    profile = (await db.execute(
        select(db_models.SellerProfile).where(db_models.SellerProfile.user_id == user.id)
    )).scalars().first()
    if not profile:
        raise HTTPException(status_code=404, detail="Seller profile not found")
    return profile


@router.get("/products", response_model=List[schemas.ProductResponse])
async def get_seller_products(
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_seller_or_admin),
):
    result = await db.execute(
        select(db_models.Product)
        .options(selectinload(db_models.Product.variants))
        .where(db_models.Product.seller_id == user.id)
        .order_by(db_models.Product.id.desc())
    )
    return result.scalars().all()


@router.post("/products", response_model=schemas.ProductResponse)
async def create_seller_product(
    data: schemas.ProductCreate,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_seller_or_admin),
):
    imgs = (
        [data.image_url]
        if data.image_url
        else ["https://images.unsplash.com/photo-1526738549149-8e07eca6c147?w=500&h=400&fit=crop"]
    )
    if data.images:
        try:
            parsed = json.loads(data.images)
            if isinstance(parsed, list) and parsed:
                imgs = parsed
        except Exception:
            pass

    # Seller-submitted products require admin approval; admin-created products publish immediately
    initial_status = "approved" if user.role == db_models.UserRole.ADMIN else "pending"

    product = db_models.Product(
        name=data.name.strip(),
        description=data.description.strip(),
        base_price=data.base_price,
        current_price=data.base_price,
        stock=data.stock,
        available_stock=data.stock,
        category=data.category.strip(),
        subcategory=data.subcategory.strip() if data.subcategory else None,
        brand=data.brand.strip() if data.brand else None,
        product_type=data.product_type,
        image_url=imgs[0],
        images=json.dumps(imgs),
        specifications=data.specifications,
        rating=0.0,
        review_count=0,
        seller_id=user.id,
        status=initial_status,
    )
    db.add(product)
    await db.commit()
    await db.refresh(product)
    return product


@router.put("/products/{product_id}")
async def update_seller_product(
    product_id: int,
    base_price: Optional[float] = None,
    stock: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_seller_or_admin),
):
    product = (await db.execute(
        select(db_models.Product).where(db_models.Product.id == product_id)
    )).scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    if product.seller_id != user.id and user.role != db_models.UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Not authorized to edit this product")

    if base_price is not None:
        if base_price <= 0:
            raise HTTPException(status_code=400, detail="Price must be greater than zero")
        product.base_price = round(base_price, 2)
        product.current_price = round(base_price, 2)
    if stock is not None:
        if stock < 0:
            raise HTTPException(status_code=400, detail="Stock cannot be negative")
        product.stock = stock
        product.available_stock = stock

    await db.commit()
    return {
        "status": "updated",
        "product_id": product.id,
        "base_price": product.base_price,
        "stock": product.stock,
    }


@router.delete("/products/{product_id}")
async def delete_seller_product(
    product_id: int,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_seller_or_admin),
):
    product = (await db.execute(
        select(db_models.Product).where(db_models.Product.id == product_id)
    )).scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    if product.seller_id != user.id and user.role != db_models.UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Not authorized to delete this product")

    product.status = "rejected"
    product.stock = 0
    product.available_stock = 0
    await db.commit()
    return {"status": "deleted", "product_id": product.id}


@router.get("/orders")
async def get_seller_orders(
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_seller_or_admin),
):
    p_ids = (await db.execute(
        select(db_models.Product.id).where(db_models.Product.seller_id == user.id)
    )).scalars().all()
    if not p_ids:
        return []

    items = (await db.execute(
        select(db_models.OrderItem)
        .options(joinedload(db_models.OrderItem.product), joinedload(db_models.OrderItem.order))
        .where(db_models.OrderItem.product_id.in_(p_ids))
        .order_by(db_models.OrderItem.id.desc())
        .limit(100)
    )).scalars().all()

    return [
        {
            "order_id": item.order_id,
            "order_number": item.order.order_number if item.order else None,
            "product_id": item.product_id,
            "product_name": item.product.name if item.product else f"Product #{item.product_id}",
            "quantity": item.quantity,
            "unit_price": item.price_at_time,
            "total": round(item.quantity * item.price_at_time, 2),
            "status": item.order.status.value if (item.order and item.order.status) else "processing",
            "created_at": item.order.created_at.isoformat() if (item.order and item.order.created_at) else None,
        }
        for item in items
    ]


@router.get("/analytics")
async def get_seller_analytics(
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_seller_or_admin),
):
    product_ids = (await db.execute(
        select(db_models.Product.id).where(db_models.Product.seller_id == user.id)
    )).scalars().all()

    if not product_ids:
        return {
            "total_sales": 0.0,
            "orders_count": 0,
            "products_count": 0,
            "total_units": 0,
            "top_products": [],
        }

    items = (await db.execute(
        select(db_models.OrderItem)
        .options(joinedload(db_models.OrderItem.product))
        .where(db_models.OrderItem.product_id.in_(product_ids))
    )).scalars().all()

    total_sales = sum(item.quantity * item.price_at_time for item in items)
    total_units = sum(item.quantity for item in items)

    return {
        "total_sales": round(total_sales, 2),
        "orders_count": len(items),
        "products_count": len(product_ids),
        "total_units": total_units,
        "top_products": [
            {
                "product_id": item.product_id,
                "name": item.product.name if item.product else f"Product #{item.product_id}",
                "units_sold": item.quantity,
                "revenue": round(item.quantity * item.price_at_time, 2),
            }
            for item in items[:5]
        ],
    }
