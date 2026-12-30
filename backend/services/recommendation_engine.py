import json
import logging
from typing import List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from ..core.redis_client import redis_client
from ..models import db_models

logger = logging.getLogger(__name__)


class RecommendationEngine:
    """
    Hybrid recommendation engine using real user interactions (events, wishlist, purchases),
    category affinity, and safe top-rated fallback for new users.
    Caches ranked product IDs per user in Redis when available.
    """

    CACHE_TTL_SECONDS = 300

    async def invalidate_user(self, user_id: int) -> None:
        await redis_client.delete(f"recs:user:{user_id}")

    async def get_recommendations(
        self,
        db: AsyncSession,
        user_id: int,
        limit: int = 12,
    ) -> List[db_models.Product]:
        cache_key = f"recs:user:{user_id}"
        cached = await redis_client.get(cache_key)
        if cached:
            try:
                ids = json.loads(cached)
                if isinstance(ids, list) and ids:
                    res = await db.execute(
                        select(db_models.Product)
                        .options(selectinload(db_models.Product.variants))
                        .where(
                            db_models.Product.id.in_(ids[:limit]),
                            db_models.Product.status == "approved",
                        )
                    )
                    by_id = {p.id: p for p in res.scalars().all()}
                    ordered = [by_id[i] for i in ids if i in by_id]
                    if ordered:
                        return ordered[:limit]
            except Exception:
                pass

        # 1. Gather user's recent events
        ev_res = await db.execute(
            select(db_models.Event)
            .where(db_models.Event.user_id == user_id)
            .order_by(db_models.Event.timestamp.desc())
            .limit(25)
        )
        recent_events = ev_res.scalars().all()

        # 2. Gather user's wishlist product IDs
        wl_res = await db.execute(
            select(db_models.Wishlist.product_id).where(db_models.Wishlist.user_id == user_id)
        )
        wishlist_ids = set(wl_res.scalars().all())

        interacted_ids = list({e.product_id for e in recent_events} | wishlist_ids)
        recommended: List[db_models.Product] = []
        seen_ids = set(interacted_ids)

        if interacted_ids:
            cat_res = await db.execute(
                select(db_models.Product.category)
                .where(db_models.Product.id.in_(interacted_ids))
                .distinct()
            )
            categories = [c for c in cat_res.scalars().all() if c]

            if categories:
                affinity_res = await db.execute(
                    select(db_models.Product)
                    .options(selectinload(db_models.Product.variants))
                    .where(
                        db_models.Product.status == "approved",
                        db_models.Product.category.in_(categories),
                        ~db_models.Product.id.in_(interacted_ids),
                    )
                    .order_by(db_models.Product.rating.desc(), db_models.Product.review_count.desc())
                    .limit(limit)
                )
                for p in affinity_res.scalars().all():
                    recommended.append(p)
                    seen_ids.add(p.id)

        # 3. Fill remaining slots with top-rated & popular approved products
        if len(recommended) < limit:
            remaining = limit - len(recommended)
            query = (
                select(db_models.Product)
                .options(selectinload(db_models.Product.variants))
                .where(db_models.Product.status == "approved")
            )
            if seen_ids:
                query = query.where(~db_models.Product.id.in_(list(seen_ids)))
            fallback_res = await db.execute(
                query.order_by(
                    db_models.Product.rating.desc(),
                    db_models.Product.sold_stock.desc(),
                    db_models.Product.review_count.desc(),
                ).limit(remaining)
            )
            recommended.extend(fallback_res.scalars().all())

        # Cache ID list briefly
        if recommended:
            await redis_client.set(
                cache_key,
                json.dumps([p.id for p in recommended]),
                ex=self.CACHE_TTL_SECONDS,
            )

        return recommended[:limit]


recommendation_engine = RecommendationEngine()
