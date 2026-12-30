from datetime import datetime, timezone
import enum
from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    DateTime,
    ForeignKey,
    Enum as SQLEnum,
    Boolean,
    Text,
    UniqueConstraint,
    Index,
)
from sqlalchemy.orm import relationship
from ..database import Base


def utcnow() -> datetime:
    """Return a naive UTC datetime compatible with SQLite & Postgres DateTime columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class UserRole(str, enum.Enum):
    ADMIN = "admin"
    USER = "user"
    SELLER = "seller"


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=True)
    hashed_password = Column(String, nullable=True)
    role = Column(SQLEnum(UserRole), default=UserRole.USER, nullable=False)
    referral_code = Column(String(32), unique=True, index=True, nullable=True)
    referred_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    wallet_balance = Column(Float, default=0.0, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    id = Column(Integer, primary_key=True, index=True)
    jti = Column(String(64), unique=True, index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False)
    revoked = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=utcnow)


class Category(Base):
    __tablename__ = "categories"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True, index=True, nullable=False)
    slug = Column(String, unique=True, index=True, nullable=False)
    description = Column(String, nullable=True)
    parent_id = Column(Integer, ForeignKey("categories.id"), nullable=True)
    image_url = Column(String, nullable=True)

    parent = relationship("Category", remote_side=[id], backref="subcategories")


class Product(Base):
    __tablename__ = "products"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, index=True, nullable=False)
    description = Column(String)
    base_price = Column(Float, nullable=False)
    current_price = Column(Float, nullable=False)
    stock = Column(Integer, default=100, nullable=False)
    available_stock = Column(Integer, default=100)
    reserved_stock = Column(Integer, default=0)
    sold_stock = Column(Integer, default=0)
    returned_stock = Column(Integer, default=0)
    category = Column(String, index=True)
    subcategory = Column(String, nullable=True, index=True)
    brand = Column(String, nullable=True, index=True)
    product_type = Column(String, nullable=True)
    image_url = Column(String)
    images = Column(Text, nullable=True)  # JSON array of URLs
    specifications = Column(Text, nullable=True)  # JSON dict of specs
    rating = Column(Float, default=4.5)
    review_count = Column(Integer, default=12)
    seller_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    status = Column(String, default="approved", index=True)  # approved, pending, rejected
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    seller = relationship("User", foreign_keys=[seller_id])
    variants = relationship(
        "ProductVariant",
        back_populates="product",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class ProductVariant(Base):
    __tablename__ = "product_variants"
    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    sku = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=False)
    attributes = Column(Text, nullable=True)  # JSON dict
    price_modifier = Column(Float, default=0.0)
    base_price = Column(Float, nullable=False)
    current_price = Column(Float, nullable=False)
    stock = Column(Integer, default=50, nullable=False)
    reserved_stock = Column(Integer, default=0)
    sold_stock = Column(Integer, default=0)
    images = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)

    product = relationship("Product", back_populates="variants")


class EventType(str, enum.Enum):
    CLICK = "click"
    VIEW = "view"
    ADD_TO_CART = "add_to_cart"
    PURCHASE = "purchase"


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        Index("ix_events_user_product", "user_id", "product_id"),
        Index("ix_events_type_time", "event_type", "timestamp"),
    )
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    event_type = Column(SQLEnum(EventType), nullable=False)
    timestamp = Column(DateTime, default=utcnow)


class OrderStatus(str, enum.Enum):
    PROCESSING = "processing"
    SHIPPED = "shipped"
    OUT_FOR_DELIVERY = "out_for_delivery"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class Address(Base):
    __tablename__ = "addresses"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    phone = Column(String, nullable=False)
    address_line = Column(String, nullable=False)
    address_line_2 = Column(String, nullable=True)
    city = Column(String, nullable=False)
    state = Column(String, nullable=False)
    pincode = Column(String, nullable=False)
    country = Column(String, default="United States")
    address_type = Column(String, default="Home")
    is_default = Column(Boolean, default=False)


class Wishlist(Base):
    __tablename__ = "wishlists"
    __table_args__ = (
        UniqueConstraint("user_id", "product_id", name="uq_wishlist_user_product"),
    )
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    added_at = Column(DateTime, default=utcnow)

    product = relationship("Product")


class CartItem(Base):
    __tablename__ = "cart_items"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    variant_id = Column(Integer, ForeignKey("product_variants.id"), nullable=True)
    quantity = Column(Integer, default=1, nullable=False)
    price_at_time = Column(Float, nullable=False)

    product = relationship("Product")
    variant = relationship("ProductVariant")


class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True, index=True)
    order_number = Column(String, unique=True, index=True, nullable=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    seller_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    total_amount = Column(Float, default=0.0, nullable=False)
    discount_amount = Column(Float, default=0.0)
    delivery_charges = Column(Float, default=0.0)
    order_status = Column(String, default="PLACED")
    payment_status = Column(String, default="PENDING")
    idempotency_key = Column(String(64), nullable=True, index=True)
    status = Column(SQLEnum(OrderStatus), default=OrderStatus.PROCESSING)
    delivery_address = Column(String, nullable=True)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")


class OrderItem(Base):
    __tablename__ = "order_items"
    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    variant_id = Column(Integer, ForeignKey("product_variants.id"), nullable=True)
    seller_id = Column(Integer, nullable=True)
    quantity = Column(Integer, default=1, nullable=False)
    price_at_time = Column(Float, nullable=False)

    order = relationship("Order", back_populates="items")
    product = relationship("Product")
    variant = relationship("ProductVariant")


class Deal(Base):
    __tablename__ = "deals"
    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    discount_percentage = Column(Float, default=15.0)
    deal_price = Column(Float, nullable=False)
    start_time = Column(DateTime, default=utcnow)
    end_time = Column(DateTime, nullable=False)
    is_active = Column(Boolean, default=True)

    product = relationship("Product")


class SellerProfile(Base):
    __tablename__ = "seller_profiles"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    store_name = Column(String, index=True, nullable=False)
    store_description = Column(String, nullable=True)
    status = Column(String, default="active")
    rating = Column(Float, default=4.8)
    created_at = Column(DateTime, default=utcnow)

    user = relationship("User")


class Review(Base):
    __tablename__ = "reviews"
    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    rating = Column(Integer, nullable=False)
    title = Column(String, nullable=True)
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow)

    user = relationship("User")
    product = relationship("Product")


class RecentlyViewed(Base):
    __tablename__ = "recently_viewed"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    viewed_at = Column(DateTime, default=utcnow)

    product = relationship("Product")


class SupportTicket(Base):
    __tablename__ = "support_tickets"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    subject = Column(String, nullable=False)
    category = Column(String, nullable=False)
    message = Column(Text, nullable=False)
    status = Column(String, default="Open")
    created_at = Column(DateTime, default=utcnow)

    user = relationship("User")


class ReferralStatus(str, enum.Enum):
    PENDING = "pending"
    QUALIFIED = "qualified"
    REWARDED = "rewarded"
    REJECTED = "rejected"


class Referral(Base):
    __tablename__ = "referrals"
    __table_args__ = (
        UniqueConstraint("referee_id", name="uq_referral_referee"),
    )
    id = Column(Integer, primary_key=True, index=True)
    referrer_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    referee_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    referral_code = Column(String(32), nullable=False, index=True)
    status = Column(String(20), default=ReferralStatus.PENDING.value, nullable=False)
    reward_amount = Column(Float, default=0.0, nullable=False)
    qualifying_order_id = Column(Integer, ForeignKey("orders.id"), nullable=True)
    created_at = Column(DateTime, default=utcnow)
    rewarded_at = Column(DateTime, nullable=True)


class ReferralTransaction(Base):
    __tablename__ = "referral_transactions"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    referral_id = Column(Integer, ForeignKey("referrals.id"), nullable=True)
    amount = Column(Float, nullable=False)
    tx_type = Column(String(32), nullable=False)  # referral_bonus | welcome_bonus | adjustment
    description = Column(String, nullable=True)
    created_at = Column(DateTime, default=utcnow)
