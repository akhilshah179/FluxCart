"""
FluxCart Automated Regression, Security & End-to-End API Test Suite.

Runs against an isolated temporary SQLite database so development/production
data is NEVER touched. Uses Python stdlib unittest + httpx (no extra deps).
"""

import asyncio
import math
import os
import sys
import tempfile
import unittest

# Configure isolated test environment BEFORE importing backend modules
_TMP_DIR = tempfile.TemporaryDirectory(prefix="fluxcart_test_")
_TEST_DB_PATH = os.path.join(_TMP_DIR.name, "fluxcart_test.db").replace("\\", "/")

os.environ["ENVIRONMENT"] = "testing"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DB_PATH}"
os.environ["REDIS_ENABLED"] = "false"
os.environ["PRICING_TICKER_ENABLED"] = "false"
os.environ["GOOGLE_CLIENT_ID"] = ""
os.environ["AUTH_RATE_LIMIT_PER_MINUTE"] = "1000"
os.environ["SECRET_KEY"] = "test-secret-key-for-automated-suite-only-1234567890"
os.environ["ADMIN_EMAILS"] = "admin@fluxcart.com"

sys.path.insert(0, os.getcwd())

import httpx
from backend.main import app
from backend.migrations import run_schema_migrations
from backend.database import AsyncSessionLocal
from backend.models import db_models
from backend.routers.auth import get_password_hash
from backend.services.pricing_engine import pricing_engine
from backend.services.referral_service import ensure_user_referral_code


class FluxCartIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await run_schema_migrations()
        self.transport = httpx.ASGITransport(app=app)
        self.client = httpx.AsyncClient(transport=self.transport, base_url="http://testserver")

        # Seed minimal baseline admin + 2 approved products if not yet present
        async with AsyncSessionLocal() as db:
            from sqlalchemy.future import select
            admin = (await db.execute(
                select(db_models.User).where(db_models.User.email == "admin@fluxcart.com")
            )).scalars().first()
            if not admin:
                admin = db_models.User(
                    email="admin@fluxcart.com",
                    name="Admin User",
                    hashed_password=get_password_hash("AdminPass123!"),
                    role=db_models.UserRole.ADMIN,
                    is_active=True,
                )
                db.add(admin)
                await db.flush()
                await ensure_user_referral_code(db, admin)

            p1 = (await db.execute(
                select(db_models.Product).where(db_models.Product.name == "Test Laptop Pro")
            )).scalars().first()
            if not p1:
                p1 = db_models.Product(
                    name="Test Laptop Pro",
                    description="Fast test laptop",
                    base_price=1000.0,
                    current_price=900.0,
                    stock=20,
                    available_stock=20,
                    category="Laptops",
                    subcategory="Ultrabooks",
                    brand="FluxTech",
                    image_url="https://example.com/laptop.jpg",
                    status="approved",
                )
                db.add(p1)
                await db.flush()
                db.add(db_models.ProductVariant(
                    product_id=p1.id,
                    sku="FT-LAP-STD",
                    name="Standard",
                    price_modifier=0.0,
                    base_price=1000.0,
                    current_price=900.0,
                    stock=10,
                    is_active=True,
                ))

            p2 = (await db.execute(
                select(db_models.Product).where(db_models.Product.name == "Test Wireless Mouse")
            )).scalars().first()
            if not p2:
                p2 = db_models.Product(
                    name="Test Wireless Mouse",
                    description="Ergonomic mouse",
                    base_price=50.0,
                    current_price=40.0,
                    stock=30,
                    available_stock=30,
                    category="Accessories",
                    subcategory="Mice",
                    brand="FluxTech",
                    image_url="https://example.com/mouse.jpg",
                    status="approved",
                )
                db.add(p2)
            await db.commit()

            self.product1_id = p1.id
            self.product2_id = p2.id

    async def asyncTearDown(self):
        await self.client.aclose()

    async def _login(self, email: str, password: str) -> dict:
        r = await self.client.post(
            "/auth/login",
            data={"username": email, "password": password},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    async def _register(self, email: str, password: str = "Pass1234!", name: str = "Tester", ref: str = None, extra: dict = None) -> dict:
        payload = {"email": email, "password": password, "name": name}
        if ref:
            payload["referral_code"] = ref
        if extra:
            payload.update(extra)
        r = await self.client.post("/auth/register", json=payload)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    async def test_01_health_and_ml_safety(self):
        r = await self.client.get("/health")
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["status"], "healthy")
        self.assertEqual(body["components"]["database"], "up")
        self.assertEqual(body["components"]["redis"], "degraded_fallback")
        self.assertTrue(body["components"]["pricing_engine"]["model_loaded"])

        r_ready = await self.client.get("/health/ready")
        self.assertEqual(r_ready.status_code, 200)

        # ML boundary & invalid input validation
        m1 = pricing_engine._predict_multiplier(-100, -50, -10, -500)
        self.assertTrue(math.isfinite(m1) and 0.23 <= m1 <= 2.0)
        m2 = pricing_engine._predict_multiplier(float("nan"), 100, 5, 100)
        self.assertTrue(math.isfinite(m2) and 0.23 <= m2 <= 2.0)

    async def test_02_auth_security_and_token_lifecycle(self):
        # Attempt privilege escalation via role='admin' in public registration
        user = await self._register("alice@test.com", extra={"role": "admin"})
        self.assertEqual(user["role"], "user")
        self.assertTrue(user["referral_code"])

        # Duplicate registration rejected
        dup = await self.client.post("/auth/register", json={"email": "alice@test.com", "password": "Password1!"})
        self.assertEqual(dup.status_code, 400)

        # Bad password rejected
        bad = await self.client.post("/auth/login", data={"username": "alice@test.com", "password": "wrong"})
        self.assertEqual(bad.status_code, 401)

        # Login returns access & refresh tokens
        tokens = await self._login("alice@test.com", "Pass1234!")
        self.assertIn("access_token", tokens)
        self.assertIn("refresh_token", tokens)
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}

        # Both /auth/me AND /users/me work (regression test for overwritten router!)
        self.assertEqual((await self.client.get("/auth/me", headers=headers)).status_code, 200)
        self.assertEqual((await self.client.get("/users/me", headers=headers)).status_code, 200)

        # Refresh token rotation works & old token becomes invalid
        r_ref = await self.client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        self.assertEqual(r_ref.status_code, 200, r_ref.text)
        new_tokens = r_ref.json()
        r_reuse = await self.client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        self.assertEqual(r_reuse.status_code, 401)

        # Logout revokes the new refresh token
        self.assertEqual((await self.client.post("/auth/logout", json={"refresh_token": new_tokens["refresh_token"]})).status_code, 200)
        self.assertEqual((await self.client.post("/auth/refresh", json={"refresh_token": new_tokens["refresh_token"]})).status_code, 401)

        # Unconfigured Google OAuth returns clear 503
        g = await self.client.post("/auth/google", json={"id_token": "fake"})
        self.assertEqual(g.status_code, 503)
        self.assertIn("GOOGLE_CLIENT_ID", g.json()["detail"])

    async def test_03_rbac_and_data_isolation(self):
        await self._register("bob@test.com")
        await self._register("carol@test.com")
        bob_t = await self._login("bob@test.com", "Pass1234!")
        carol_t = await self._login("carol@test.com", "Pass1234!")
        bob_h = {"Authorization": f"Bearer {bob_t['access_token']}"}
        carol_h = {"Authorization": f"Bearer {carol_t['access_token']}"}

        bob_me = (await self.client.get("/auth/me", headers=bob_h)).json()

        # Non-admin blocked from admin endpoints
        self.assertEqual((await self.client.get("/admin/analytics/overview", headers=bob_h)).status_code, 403)
        self.assertEqual((await self.client.get("/admin/users", headers=bob_h)).status_code, 403)

        # Carol cannot access Bob's cart, wishlist, or addresses
        self.assertEqual((await self.client.get(f"/cart/{bob_me['id']}", headers=carol_h)).status_code, 403)
        self.assertEqual((await self.client.get(f"/user/wishlist/{bob_me['id']}", headers=carol_h)).status_code, 403)
        self.assertEqual((await self.client.get(f"/user/addresses/{bob_me['id']}", headers=carol_h)).status_code, 403)

    async def test_04_catalog_cart_checkout_cancel_and_referrals(self):
        referrer = await self._register("ref_owner@test.com")
        ref_code = referrer["referral_code"]
        ref_t = await self._login("ref_owner@test.com", "Pass1234!")
        ref_h = {"Authorization": f"Bearer {ref_t['access_token']}"}

        # Self-referral rejected
        self.assertEqual((await self.client.post("/referrals/apply", json={"referral_code": ref_code}, headers=ref_h)).status_code, 400)

        # New buyer registers with referral code
        buyer = await self._register("buyer@test.com", ref=ref_code)
        buy_t = await self._login("buyer@test.com", "Pass1234!")
        buy_h = {"Authorization": f"Bearer {buy_t['access_token']}"}

        # Duplicate referral apply rejected
        self.assertEqual((await self.client.post("/referrals/apply", json={"referral_code": ref_code}, headers=buy_h)).status_code, 400)

        # Catalog routes work (including /products/category/{name} & click without Redis)
        self.assertEqual((await self.client.get("/products/")).status_code, 200)
        self.assertEqual((await self.client.get("/products/category/Laptops")).status_code, 200)
        self.assertEqual((await self.client.get(f"/products/{self.product1_id}/related")).status_code, 200)
        self.assertEqual((await self.client.get(f"/products/{self.product1_id}", headers=buy_h)).status_code, 200)
        self.assertEqual((await self.client.post(f"/products/{self.product1_id}/click", headers=buy_h)).status_code, 200)

        # Invalid review rating rejected (422), valid review accepted
        self.assertEqual((await self.client.post(f"/products/{self.product1_id}/reviews", json={"rating": 6, "comment": "bad"}, headers=buy_h)).status_code, 422)
        self.assertEqual((await self.client.post(f"/products/{self.product1_id}/reviews", json={"rating": 5, "title": "Great", "comment": "Loved it"}, headers=buy_h)).status_code, 200)

        # Recently viewed works (regression test for selectinload NameError!)
        rv = await self.client.get("/user/recently-viewed", headers=buy_h)
        self.assertEqual(rv.status_code, 200, rv.text)
        self.assertTrue(len(rv.json()) >= 1)

        # Add TWO DIFFERENT items to cart
        r_a = await self.client.post("/cart/items", json={"product_id": self.product1_id, "quantity": 1}, headers=buy_h)
        r_b = await self.client.post("/cart/items", json={"product_id": self.product2_id, "quantity": 2}, headers=buy_h)
        self.assertEqual(r_a.status_code, 200)
        self.assertEqual(r_b.status_code, 200)

        # Create address & checkout with idempotency key
        addr = (await self.client.post("/users/me/addresses", json={
            "name": "Buyer One",
            "phone": "5551234567",
            "address_line": "123 Market St",
            "city": "Austin",
            "state": "TX",
            "pincode": "78701",
            "is_default": True,
        }, headers=buy_h)).json()

        order_r1 = await self.client.post("/orders/", json={"address_id": addr["id"], "idempotency_key": "idem-key-001"}, headers=buy_h)
        self.assertEqual(order_r1.status_code, 200, order_r1.text)
        order = order_r1.json()
        self.assertEqual(len(order["items"]), 2)

        # Idempotent retry returns the exact same order
        order_r2 = await self.client.post("/orders/", json={"address_id": addr["id"], "idempotency_key": "idem-key-001"}, headers=buy_h)
        self.assertEqual(order_r2.status_code, 200)
        self.assertEqual(order_r2.json()["id"], order["id"])

        # CRITICAL REGRESSION CHECK: BOTH cart items were deleted!
        cart_after = (await self.client.get("/cart/", headers=buy_h)).json()
        self.assertEqual(len(cart_after["items"]), 0)

        # Buy again works
        ba = await self.client.get("/user/buy-again", headers=buy_h)
        self.assertEqual(ba.status_code, 200, ba.text)
        self.assertEqual(len(ba.json()), 2)

        # Referral reward was credited automatically to referrer!
        ref_summary = (await self.client.get("/referrals/me", headers=ref_h)).json()
        self.assertEqual(ref_summary["rewarded_referrals"], 1)
        self.assertGreater(ref_summary["wallet_balance"], 0.0)

        # Cancel order restores stock
        p2_before = (await self.client.get(f"/products/{self.product2_id}")).json()["stock"]
        cancel_r = await self.client.put(f"/orders/{order['id']}/cancel", headers=buy_h)
        self.assertEqual(cancel_r.status_code, 200, cancel_r.text)
        p2_after = (await self.client.get(f"/products/{self.product2_id}")).json()["stock"]
        self.assertEqual(p2_after, p2_before + 2)

    async def test_05_seller_approval_and_admin_endpoints(self):
        await self._register("seller_test@test.com")
        s_t = await self._login("seller_test@test.com", "Pass1234!")
        s_h = {"Authorization": f"Bearer {s_t['access_token']}"}

        # Non-seller cannot list seller products yet
        self.assertEqual((await self.client.get("/seller/products", headers=s_h)).status_code, 403)

        # Register as seller & submit product (must start as 'pending')
        reg_s = await self.client.post("/seller/register", json={"store_name": "Acme Gadgets", "store_description": "Quality gear"}, headers=s_h)
        self.assertEqual(reg_s.status_code, 200)
        created = (await self.client.post("/seller/products", json={
            "name": "Pending Seller Gadget",
            "description": "Awaiting admin approval",
            "base_price": 75.0,
            "stock": 15,
            "category": "Accessories",
        }, headers=s_h)).json()
        self.assertEqual(created["status"], "pending")

        # Admin login & approve product
        admin_t = await self._login("admin@fluxcart.com", "AdminPass123!")
        admin_h = {"Authorization": f"Bearer {admin_t['access_token']}"}

        pending = (await self.client.get("/admin/products/pending", headers=admin_h)).json()
        self.assertTrue(any(p["id"] == created["id"] for p in pending))

        approve = await self.client.put(f"/admin/products/{created['id']}/status?status_val=approved", headers=admin_h)
        self.assertEqual(approve.status_code, 200)
        self.assertEqual(approve.json()["new_status"], "approved")

        # Admin overview returns real DB metrics
        ov = (await self.client.get("/admin/analytics/overview", headers=admin_h)).json()
        self.assertIn("total_revenue", ov)
        self.assertIn("pricing_model", ov)

        # Admin update order status to 'processing' does NOT crash (regression for OrderStatus.PENDING bug!)
        orders = (await self.client.get("/admin/orders", headers=admin_h)).json()
        if orders:
            oid = orders[0]["id"]
            st = await self.client.put(f"/admin/orders/{oid}/status?status_val=processing", headers=admin_h)
            self.assertEqual(st.status_code, 200, st.text)

        # Recommendations return approved products
        recs = await self.client.get("/user/recommendations", headers=s_h)
        self.assertEqual(recs.status_code, 200)
        self.assertTrue(len(recs.json()) >= 1)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(FluxCartIntegrationTests)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    from backend.database import engine
    asyncio.run(engine.dispose())
    try:
        _TMP_DIR.cleanup()
    except Exception:
        pass
    sys.exit(0 if result.wasSuccessful() else 1)
