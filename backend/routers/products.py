from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from ..core.redis_client import redis_client
from ..database import get_db
from ..models import db_models, schemas
from ..services.recommendation_engine import recommendation_engine
from ..services.websocket_manager import manager
from .auth import get_current_user, get_optional_current_user

router = APIRouter(prefix="/products", tags=["products"])
categories_router = APIRouter(prefix="/categories", tags=["categories"])


@router.get("/", response_model=List[schemas.ProductResponse])
async def list_products(
    category: Optional[str] = None,
    subcategory: Optional[str] = None,
    brand: Optional[str] = None,
    search: Optional[str] = None,
    min_price: Optional[float] = Query(default=None, ge=0),
    max_price: Optional[float] = Query(default=None, ge=0),
    sort: Optional[str] = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=150, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    query = (
        select(db_models.Product)
        .options(selectinload(db_models.Product.variants))
        .where(db_models.Product.status == "approved")
    )
    if category:
        query = query.filter(db_models.Product.category.ilike(category.strip()))
    if subcategory:
        query = query.filter(db_models.Product.subcategory.ilike(subcategory.strip()))
    if brand:
        query = query.filter(db_models.Product.brand.ilike(brand.strip()))
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            (db_models.Product.name.ilike(term))
            | (db_models.Product.brand.ilike(term))
            | (db_models.Product.category.ilike(term))
            | (db_models.Product.subcategory.ilike(term))
            | (db_models.Product.description.ilike(term))
        )
    if min_price is not None:
        query = query.filter(db_models.Product.current_price >= min_price)
    if max_price is not None:
        query = query.filter(db_models.Product.current_price <= max_price)

    if sort == "price_asc":
        query = query.order_by(db_models.Product.current_price.asc())
    elif sort == "price_desc":
        query = query.order_by(db_models.Product.current_price.desc())
    elif sort == "rating":
        query = query.order_by(db_models.Product.rating.desc(), db_models.Product.review_count.desc())
    elif sort == "newest":
        query = query.order_by(db_models.Product.id.desc())
    elif sort == "popularity":
        event_count = (
            select(
                db_models.Event.product_id,
                func.count(db_models.Event.id).label("event_count"),
            )
            .group_by(db_models.Event.product_id)
            .subquery()
        )
        query = (
            query.outerjoin(event_count, db_models.Product.id == event_count.c.product_id)
            .order_by(
                func.coalesce(event_count.c.event_count, 0).desc(),
                db_models.Product.sold_stock.desc(),
                db_models.Product.rating.desc(),
            )
        )
    else:
        query = query.order_by(db_models.Product.id.asc())

    result = await db.execute(query.offset(offset).limit(limit))
    return result.scalars().all()


@router.get("/categories")
async def get_categories(db: AsyncSession = Depends(get_db)):
    cat_result = await db.execute(select(db_models.Category).order_by(db_models.Category.id.asc()))
    categories_db = cat_result.scalars().all()

    prod_cats = await db.execute(
        select(db_models.Product.category, db_models.Product.subcategory)
        .where(db_models.Product.status == "approved")
        .distinct()
    )

    cat_map = {}
    for c in categories_db:
        cat_map[c.name] = {
            "id": c.id,
            "name": c.name,
            "slug": c.slug,
            "description": c.description,
            "image_url": c.image_url,
            "subcategories": [],
        }

    for c_name, sub_name in prod_cats.all():
        if c_name and c_name not in cat_map:
            cat_map[c_name] = {
                "id": len(cat_map) + 1000,
                "name": c_name,
                "slug": c_name.lower().replace(" & ", "-").replace(" ", "-"),
                "description": f"Browse top {c_name} products",
                "image_url": None,
                "subcategories": [],
            }
        if sub_name and c_name in cat_map:
            if sub_name not in cat_map[c_name]["subcategories"]:
                cat_map[c_name]["subcategories"].append(sub_name)

    return list(cat_map.values())


@router.get("/category/{category_name}", response_model=List[schemas.ProductResponse])
async def get_products_by_category_name(
    category_name: str,
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    return await list_products(
        category=category_name,
        min_price=None,
        max_price=None,
        offset=0,
        limit=limit,
        db=db,
    )


@categories_router.get("/")
async def list_categories_root(db: AsyncSession = Depends(get_db)):
    return await get_categories(db)


@categories_router.get("/{category_id}/products", response_model=List[schemas.ProductResponse])
async def get_products_by_category_id(
    category_id: int,
    db: AsyncSession = Depends(get_db),
):
    cat_res = await db.execute(select(db_models.Category).where(db_models.Category.id == category_id))
    cat = cat_res.scalars().first()
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")

    query = (
        select(db_models.Product)
        .options(selectinload(db_models.Product.variants))
        .where(
            (db_models.Product.category.ilike(cat.name))
            | (db_models.Product.subcategory.ilike(cat.name))
        )
        .where(db_models.Product.status == "approved")
    )
    result = await db.execute(query)
    return result.scalars().all()


@router.get("/suggestions")
async def product_suggestions(
    q: str = "",
    limit: int = Query(default=8, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
):
    clean = q.strip()
    if len(clean) < 2:
        return []
    term = f"%{clean}%"
    query = (
        select(
            db_models.Product.id,
            db_models.Product.name,
            db_models.Product.category,
            db_models.Product.current_price,
            db_models.Product.image_url,
        )
        .where(db_models.Product.status == "approved")
        .filter(
            (db_models.Product.name.ilike(term))
            | (db_models.Product.brand.ilike(term))
            | (db_models.Product.category.ilike(term))
        )
        .limit(limit)
    )
    result = await db.execute(query)
    return [
        {
            "id": row.id,
            "name": row.name,
            "category": row.category,
            "current_price": row.current_price,
            "image_url": row.image_url,
        }
        for row in result.all()
    ]


@router.get("/{product_id}/variants", response_model=List[schemas.ProductVariantResponse])
async def get_product_variants(
    product_id: int,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(db_models.ProductVariant)
        .where(db_models.ProductVariant.product_id == product_id)
        .where(db_models.ProductVariant.is_active == True)
    )
    return result.scalars().all()


@router.get("/{product_id}/related", response_model=List[schemas.ProductResponse])
async def get_related_products(
    product_id: int,
    limit: int = Query(default=8, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
):
    prod_res = await db.execute(select(db_models.Product).where(db_models.Product.id == product_id))
    product = prod_res.scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    res = await db.execute(
        select(db_models.Product)
        .options(selectinload(db_models.Product.variants))
        .where(
            db_models.Product.status == "approved",
            db_models.Product.category == product.category,
            db_models.Product.id != product_id,
        )
        .order_by(db_models.Product.rating.desc(), db_models.Product.review_count.desc())
        .limit(limit)
    )
    return res.scalars().all()


@router.get("/{product_id}", response_model=schemas.ProductResponse)
async def get_product(
    product_id: int,
    db: AsyncSession = Depends(get_db),
    user: Optional[db_models.User] = Depends(get_optional_current_user),
):
    result = await db.execute(
        select(db_models.Product)
        .options(selectinload(db_models.Product.variants))
        .filter(db_models.Product.id == product_id)
    )
    product = result.scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    # 1. Increment Redis view counter (graceful no-op if Redis is offline)
    await redis_client.incr(f"product:{product_id}:views")

    # 2. Record Event & Recently Viewed for authenticated users
    if user:
        db.add(db_models.Event(
            user_id=user.id,
            product_id=product_id,
            event_type=db_models.EventType.VIEW,
        ))
        db.add(db_models.RecentlyViewed(user_id=user.id, product_id=product_id))
        await db.commit()
        await redis_client.lpush_trim(f"user:{user.id}:recently_viewed", str(product_id), max_len=20)
        await recommendation_engine.invalidate_user(user.id)

    return product


@router.post("/{product_id}/click")
async def record_click(
    product_id: int,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    prod_res = await db.execute(select(db_models.Product.id).where(db_models.Product.id == product_id))
    if not prod_res.scalars().first():
        raise HTTPException(status_code=404, detail="Product not found")

    clicks = await redis_client.incr(f"product:{product_id}:clicks")

    db.add(db_models.Event(
        user_id=user.id,
        product_id=product_id,
        event_type=db_models.EventType.CLICK,
    ))
    await db.commit()
    await recommendation_engine.invalidate_user(user.id)

    if clicks is not None:
        await manager.broadcast({
            "type": "product_click",
            "product_id": product_id,
            "clicks": int(clicks),
        })

    return {"status": "success", "clicks": int(clicks) if clicks is not None else None}


@router.get("/{product_id}/reviews", response_model=List[schemas.ReviewResponse])
async def get_reviews(
    product_id: int,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(db_models.Review, db_models.User)
        .outerjoin(db_models.User, db_models.Review.user_id == db_models.User.id)
        .where(db_models.Review.product_id == product_id)
        .order_by(db_models.Review.created_at.desc())
    )
    output = []
    for r, u in result.all():
        output.append({
            "id": r.id,
            "product_id": r.product_id,
            "user_id": r.user_id,
            "rating": r.rating,
            "title": r.title,
            "comment": r.comment,
            "created_at": r.created_at,
            "user_name": u.name if (u and u.name) else (u.email.split("@")[0] if u else "Verified Buyer"),
        })
    return output


@router.post("/{product_id}/reviews")
async def create_review(
    product_id: int,
    rev: schemas.ReviewCreate,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    prod_res = await db.execute(select(db_models.Product).where(db_models.Product.id == product_id))
    product = prod_res.scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    review = db_models.Review(
        product_id=product_id,
        user_id=user.id,
        rating=rev.rating,
        title=rev.title,
        comment=rev.comment,
    )
    db.add(review)
    await db.flush()

    agg_res = await db.execute(
        select(func.avg(db_models.Review.rating), func.count(db_models.Review.id))
        .where(db_models.Review.product_id == product_id)
    )
    avg_rating, rev_count = agg_res.first()
    product.rating = round(float(avg_rating or rev.rating), 1)
    product.review_count = int(rev_count or 1)

    await db.commit()
    return {"status": "success", "rating": product.rating, "review_count": product.review_count}
