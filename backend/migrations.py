"""
Non-destructive, idempotent schema migrations for FluxCart.

Creates any missing tables and adds newly introduced columns/indexes to existing
tables without ever dropping or overwriting user, product, order, or payment data.
"""

import logging
from sqlalchemy import inspect, text
from .database import engine, Base

logger = logging.getLogger(__name__)


async def _get_existing_columns(conn, table_name: str) -> set:
    def _inspect(sync_conn):
        insp = inspect(sync_conn)
        if not insp.has_table(table_name):
            return set()
        return {col["name"] for col in insp.get_columns(table_name)}

    return await conn.run_sync(_inspect)


async def _add_column_if_missing(conn, table: str, column: str, ddl_type: str) -> None:
    cols = await _get_existing_columns(conn, table)
    if cols and column not in cols:
        logger.info("Schema migration: adding column %s.%s (%s)", table, column, ddl_type)
        await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}"))


async def run_schema_migrations() -> None:
    """Apply safe, additive schema migrations at startup or from CLI."""
    async with engine.begin() as conn:
        # 1. Create any tables that don't exist yet (never drops existing tables)
        await conn.run_sync(Base.metadata.create_all)

        # 2. Additive column upgrades for older databases
        await _add_column_if_missing(conn, "users", "referral_code", "VARCHAR(32)")
        await _add_column_if_missing(conn, "users", "referred_by_id", "INTEGER")
        await _add_column_if_missing(conn, "users", "wallet_balance", "FLOAT DEFAULT 0.0")
        await _add_column_if_missing(conn, "users", "is_active", "BOOLEAN DEFAULT 1")
        await _add_column_if_missing(conn, "users", "updated_at", "DATETIME")

        await _add_column_if_missing(conn, "products", "available_stock", "INTEGER DEFAULT 100")
        await _add_column_if_missing(conn, "products", "reserved_stock", "INTEGER DEFAULT 0")
        await _add_column_if_missing(conn, "products", "sold_stock", "INTEGER DEFAULT 0")
        await _add_column_if_missing(conn, "products", "returned_stock", "INTEGER DEFAULT 0")
        await _add_column_if_missing(conn, "products", "subcategory", "VARCHAR")
        await _add_column_if_missing(conn, "products", "brand", "VARCHAR")
        await _add_column_if_missing(conn, "products", "product_type", "VARCHAR")
        await _add_column_if_missing(conn, "products", "images", "TEXT")
        await _add_column_if_missing(conn, "products", "specifications", "TEXT")
        await _add_column_if_missing(conn, "products", "rating", "FLOAT DEFAULT 4.5")
        await _add_column_if_missing(conn, "products", "review_count", "INTEGER DEFAULT 12")
        await _add_column_if_missing(conn, "products", "seller_id", "INTEGER")
        await _add_column_if_missing(conn, "products", "status", "VARCHAR DEFAULT 'approved'")

        await _add_column_if_missing(conn, "orders", "order_number", "VARCHAR")
        await _add_column_if_missing(conn, "orders", "seller_id", "INTEGER")
        await _add_column_if_missing(conn, "orders", "delivery_charges", "FLOAT DEFAULT 0.0")
        await _add_column_if_missing(conn, "orders", "order_status", "VARCHAR DEFAULT 'PLACED'")
        await _add_column_if_missing(conn, "orders", "payment_status", "VARCHAR DEFAULT 'PENDING'")
        await _add_column_if_missing(conn, "orders", "idempotency_key", "VARCHAR(64)")
        await _add_column_if_missing(conn, "orders", "discount_amount", "FLOAT DEFAULT 0.0")

        await _add_column_if_missing(conn, "cart_items", "variant_id", "INTEGER")
        await _add_column_if_missing(conn, "order_items", "variant_id", "INTEGER")
        await _add_column_if_missing(conn, "order_items", "seller_id", "INTEGER")

        # 3. Create helpful non-unique/unique indexes safely
        indexes = [
            "CREATE INDEX IF NOT EXISTS ix_users_referral_code ON users (referral_code)",
            "CREATE INDEX IF NOT EXISTS ix_orders_user_id ON orders (user_id)",
            "CREATE INDEX IF NOT EXISTS ix_orders_idempotency_key ON orders (idempotency_key)",
            "CREATE INDEX IF NOT EXISTS ix_events_user_product ON events (user_id, product_id)",
            "CREATE INDEX IF NOT EXISTS ix_events_type_time ON events (event_type, timestamp)",
            "CREATE INDEX IF NOT EXISTS ix_wishlists_user_product ON wishlists (user_id, product_id)",
            "CREATE INDEX IF NOT EXISTS ix_recently_viewed_user ON recently_viewed (user_id, viewed_at)",
        ]
        for ddl in indexes:
            try:
                await conn.execute(text(ddl))
            except Exception as exc:
                logger.debug("Skipping index DDL (%s): %s", ddl, exc)

    logger.info("Schema migrations completed safely.")
