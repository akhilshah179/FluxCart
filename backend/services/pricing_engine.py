import json
import logging
import math
import os
from typing import Any, Dict, List, Tuple

import joblib
import pandas as pd
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.redis_client import redis_client
from ..models import db_models

logger = logging.getLogger(__name__)

MODEL_PATH = os.path.join(os.path.dirname(__file__), "pricing_model.joblib")
META_PATH = os.path.join(os.path.dirname(__file__), "pricing_model_meta.json")
FEATURE_COLUMNS = ["clicks", "views", "stock", "base_price"]
MIN_MULTIPLIER = 0.23
MAX_MULTIPLIER = 2.00


class PricingEngine:
    def __init__(self):
        self.model = None
        self.metadata: Dict[str, Any] = {}
        self.prediction_count: int = 0
        self.error_count: int = 0
        self.fallback_count: int = 0
        self._load_model()

    def _load_model(self) -> None:
        if os.path.exists(META_PATH):
            try:
                with open(META_PATH, "r", encoding="utf-8") as f:
                    self.metadata = json.load(f)
            except Exception as exc:
                logger.warning("Failed to load pricing model metadata: %s", exc)
                self.metadata = {}

        if not os.path.exists(MODEL_PATH):
            logger.warning("Pricing model file not found at %s; using safe algorithmic fallback.", MODEL_PATH)
            self.model = None
            return

        try:
            self.model = joblib.load(MODEL_PATH)
            logger.info(
                "Loaded pricing model v%s (%s)",
                self.metadata.get("version", "unknown"),
                self.metadata.get("algorithm", type(self.model).__name__),
            )
        except Exception as exc:
            logger.error("Failed to load pricing model (%s); using safe algorithmic fallback.", exc)
            self.model = None

    def get_health(self) -> Dict[str, Any]:
        return {
            "model_loaded": self.model is not None,
            "model_version": self.metadata.get("version", "unversioned"),
            "algorithm": self.metadata.get("algorithm", type(self.model).__name__ if self.model else "fallback"),
            "trained_sklearn_version": self.metadata.get("sklearn_version"),
            "prediction_count": self.prediction_count,
            "fallback_count": self.fallback_count,
            "error_count": self.error_count,
        }

    @staticmethod
    def _sanitize_inputs(clicks: Any, views: Any, stock: Any, base_price: Any) -> Tuple[int, int, int, float]:
        try:
            c = max(0, int(clicks or 0))
        except Exception:
            c = 0
        try:
            v = max(c, int(views or 0))
        except Exception:
            v = c
        try:
            s = max(0, int(stock or 0))
        except Exception:
            s = 0
        try:
            bp = float(base_price)
            if not math.isfinite(bp) or bp <= 0:
                bp = 1.0
        except Exception:
            bp = 1.0
        return c, v, s, bp

    @staticmethod
    def _clamp_multiplier(mult: Any) -> float:
        try:
            val = float(mult)
            if not math.isfinite(val):
                return 1.0
        except Exception:
            return 1.0
        return round(max(MIN_MULTIPLIER, min(MAX_MULTIPLIER, val)), 4)

    def _fallback_multiplier(self, clicks: int, views: int, stock: int) -> float:
        self.fallback_count += 1
        ctr = clicks / (views + 1)
        demand_factor = min(0.5, (clicks * 0.008) + (ctr * 0.15))
        scarcity_factor = 0.0 if stock == 0 else (0.25 if stock < 5 else (0.10 if stock < 15 else 0.0))
        clearance_factor = 0.15 if stock > 150 else (0.05 if stock > 100 else 0.0)
        return self._clamp_multiplier(1.0 + demand_factor + scarcity_factor - clearance_factor)

    def _predict_multiplier(self, clicks: int, views: int, stock: int, base_price: float) -> float:
        c, v, s, bp = self._sanitize_inputs(clicks, views, stock, base_price)
        if self.model is not None:
            try:
                features = pd.DataFrame([{
                    "clicks": c,
                    "views": v,
                    "stock": s,
                    "base_price": bp,
                }])[FEATURE_COLUMNS]
                pred = self.model.predict(features)[0]
                self.prediction_count += 1
                return self._clamp_multiplier(pred)
            except Exception as exc:
                self.error_count += 1
                logger.warning("ML pricing prediction failed; using fallback: %s", exc)
        return self._fallback_multiplier(c, v, s)

    async def get_ai_prediction(self, product_id: int, stock: int, base_price: float):
        keys = [f"product:{product_id}:clicks", f"product:{product_id}:views"]
        vals = await redis_client.mget(keys)
        clicks = int(vals[0] or 0) if vals[0] else 0
        views = int(vals[1] or 0) if vals[1] else 0
        multiplier = self._predict_multiplier(clicks, views, stock, base_price)
        return multiplier, clicks, views

    async def get_batch_predictions(self, products) -> List[Tuple[float, int, int]]:
        """Batch predict pricing multipliers and demand metrics gracefully."""
        if not products:
            return []

        keys: List[str] = []
        for p in products:
            keys.append(f"product:{p.id}:clicks")
            keys.append(f"product:{p.id}:views")

        vals = await redis_client.mget(keys)
        clicks_map: Dict[int, int] = {}
        views_map: Dict[int, int] = {}
        for i, p in enumerate(products):
            c_val = vals[i * 2] if i * 2 < len(vals) else None
            v_val = vals[i * 2 + 1] if i * 2 + 1 < len(vals) else None
            c, v, _, _ = self._sanitize_inputs(c_val, v_val, p.stock, p.base_price)
            clicks_map[p.id] = c
            views_map[p.id] = v

        if self.model is not None:
            try:
                rows = []
                for p in products:
                    c, v, s, bp = self._sanitize_inputs(clicks_map[p.id], views_map[p.id], p.stock, p.base_price)
                    rows.append({"clicks": c, "views": v, "stock": s, "base_price": bp})
                df = pd.DataFrame(rows)[FEATURE_COLUMNS]
                multipliers = self.model.predict(df)
                self.prediction_count += len(products)
                return [
                    (self._clamp_multiplier(multipliers[i]), clicks_map[p.id], views_map[p.id])
                    for i, p in enumerate(products)
                ]
            except Exception as exc:
                self.error_count += 1
                logger.warning("Batch ML pricing prediction failed; using fallback: %s", exc)

        return [
            (
                self._fallback_multiplier(clicks_map[p.id], views_map[p.id], p.stock),
                clicks_map[p.id],
                views_map[p.id],
            )
            for p in products
        ]

    async def update_product_price(self, db: AsyncSession, product: db_models.Product) -> float:
        if not product.base_price or product.base_price <= 0:
            return float(product.current_price or 0.0)
        multiplier, _, _ = await self.get_ai_prediction(product.id, product.stock, product.base_price)
        floor = round(product.base_price * MIN_MULTIPLIER, 2)
        ceil = round(product.base_price * MAX_MULTIPLIER, 2)
        new_price = round(product.base_price * multiplier, 2)
        product.current_price = max(floor, min(ceil, new_price))
        return product.current_price


pricing_engine = PricingEngine()
