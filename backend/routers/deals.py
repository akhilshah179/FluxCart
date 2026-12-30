from datetime import timedelta
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from ..database import get_db
from ..models import db_models, schemas
from ..models.db_models import utcnow
from .auth import get_current_admin

router = APIRouter(prefix="/deals", tags=["deals"])


@router.get("/", response_model=List[schemas.DealResponse])
async def list_deals(db: AsyncSession = Depends(get_db)):
    now = utcnow()
    result = await db.execute(
        select(db_models.Deal)
        .options(selectinload(db_models.Deal.product).selectinload(db_models.Product.variants))
        .where(db_models.Deal.is_active == True)
        .where(db_models.Deal.end_time > now)
    )
    deals = [d for d in result.scalars().all() if d.product and d.product.status == "approved"]

    if not deals:
        prods_res = await db.execute(
            select(db_models.Product)
            .where(
                db_models.Product.status == "approved",
                db_models.Product.current_price < db_models.Product.base_price,
            )
            .limit(12)
        )
        products = prods_res.scalars().all()
        end_time = now + timedelta(hours=24)
        for p in products:
            disc_pct = round(((p.base_price - p.current_price) / p.base_price) * 100, 1)
            db.add(db_models.Deal(
                product_id=p.id,
                discount_percentage=disc_pct,
                deal_price=p.current_price,
                start_time=now,
                end_time=end_time,
                is_active=True,
            ))
        if products:
            await db.commit()
            result = await db.execute(
                select(db_models.Deal)
                .options(selectinload(db_models.Deal.product).selectinload(db_models.Product.variants))
                .where(db_models.Deal.is_active == True)
                .where(db_models.Deal.end_time > now)
            )
            deals = [d for d in result.scalars().all() if d.product and d.product.status == "approved"]

    return deals


@router.post("/create", response_model=schemas.DealResponse)
async def create_deal(
    req: schemas.DealCreateRequest,
    db: AsyncSession = Depends(get_db),
    admin: db_models.User = Depends(get_current_admin),
):
    product = (await db.execute(
        select(db_models.Product).where(db_models.Product.id == req.product_id)
    )).scalars().first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    now = utcnow()
    end_time = now + timedelta(hours=req.duration_hours)
    deal_price = round(product.base_price * (1 - (req.discount_percentage / 100)), 2)

    deal = db_models.Deal(
        product_id=product.id,
        discount_percentage=req.discount_percentage,
        deal_price=deal_price,
        start_time=now,
        end_time=end_time,
        is_active=True,
    )
    db.add(deal)
    await db.commit()

    res = await db.execute(
        select(db_models.Deal)
        .options(selectinload(db_models.Deal.product).selectinload(db_models.Product.variants))
        .where(db_models.Deal.id == deal.id)
    )
    return res.scalars().first()
