from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from .db_models import UserRole, EventType


class UserBase(BaseModel):
    email: EmailStr


class UserCreate(UserBase):
    password: str = Field(..., min_length=6, max_length=128)
    name: Optional[str] = Field(default=None, max_length=100)
    referral_code: Optional[str] = Field(default=None, max_length=32)
    # Note: self-registration never grants elevated roles regardless of payload


class UserResponse(UserBase):
    id: int
    name: Optional[str] = None
    role: UserRole
    referral_code: Optional[str] = None
    wallet_balance: float = 0.0
    is_active: bool = True
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class UserUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    email: Optional[EmailStr] = None


class Token(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
    expires_in: Optional[int] = None


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: Optional[str] = None


class TokenData(BaseModel):
    email: Optional[str] = None
    role: Optional[UserRole] = None


class CategoryBase(BaseModel):
    name: str
    slug: Optional[str] = None
    description: Optional[str] = None
    parent_id: Optional[int] = None
    image_url: Optional[str] = None


class CategoryResponse(CategoryBase):
    id: int
    subcategories: Optional[List["CategoryResponse"]] = []
    model_config = ConfigDict(from_attributes=True)


# ── Product Variant Schemas ──
class ProductVariantBase(BaseModel):
    sku: str
    name: str
    attributes: Optional[str] = None
    price_modifier: Optional[float] = 0.0
    base_price: float
    current_price: float
    stock: int
    reserved_stock: Optional[int] = 0
    sold_stock: Optional[int] = 0
    images: Optional[str] = None
    is_active: Optional[bool] = True


class ProductVariantCreate(ProductVariantBase):
    product_id: int


class ProductVariantResponse(ProductVariantBase):
    id: int
    product_id: int
    model_config = ConfigDict(from_attributes=True)


class ProductBase(BaseModel):
    name: str
    description: str
    base_price: float
    current_price: float
    stock: int
    available_stock: Optional[int] = 100
    reserved_stock: Optional[int] = 0
    sold_stock: Optional[int] = 0
    returned_stock: Optional[int] = 0
    category: str
    subcategory: Optional[str] = None
    brand: Optional[str] = None
    product_type: Optional[str] = None
    image_url: Optional[str] = None
    images: Optional[str] = None
    specifications: Optional[str] = None
    rating: Optional[float] = 4.5
    review_count: Optional[int] = 12
    seller_id: Optional[int] = None
    status: Optional[str] = "approved"


class ProductCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    description: str = Field(..., min_length=5, max_length=2000)
    base_price: float = Field(..., gt=0)
    stock: int = Field(..., ge=0)
    category: str = Field(..., min_length=2, max_length=100)
    subcategory: Optional[str] = None
    brand: Optional[str] = None
    product_type: Optional[str] = None
    image_url: Optional[str] = None
    images: Optional[str] = None
    specifications: Optional[str] = None


class ProductResponse(ProductBase):
    id: int
    variants: Optional[List[ProductVariantResponse]] = []
    model_config = ConfigDict(from_attributes=True)


class EventBase(BaseModel):
    product_id: int
    event_type: EventType


class EventResponse(EventBase):
    id: int
    user_id: int
    timestamp: datetime
    model_config = ConfigDict(from_attributes=True)


class CartItemBase(BaseModel):
    product_id: int
    variant_id: Optional[int] = None
    quantity: int = Field(default=1, ge=1, le=50)


class CartItemCreate(CartItemBase):
    pass


class CartItemResponse(CartItemBase):
    id: int
    product: ProductResponse
    variant: Optional[ProductVariantResponse] = None
    price_at_time: float
    model_config = ConfigDict(from_attributes=True)


class CartResponse(BaseModel):
    items: List[CartItemResponse]
    grand_total: float


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


# ── Deal schemas ──
class DealResponse(BaseModel):
    id: int
    product_id: int
    discount_percentage: float
    deal_price: float
    start_time: datetime
    end_time: datetime
    is_active: bool
    product: Optional[ProductResponse] = None
    model_config = ConfigDict(from_attributes=True)


class DealCreateRequest(BaseModel):
    product_id: int
    discount_percentage: float = Field(default=20.0, gt=0, le=90)
    duration_hours: int = Field(default=24, ge=1, le=720)


# ── Seller schemas ──
class SellerRegister(BaseModel):
    store_name: str = Field(..., min_length=2, max_length=120)
    store_description: Optional[str] = Field(default=None, max_length=1000)


class SellerProfileResponse(BaseModel):
    id: int
    user_id: int
    store_name: str
    store_description: Optional[str] = None
    status: str
    rating: float
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


# ── Review schemas ──
class ReviewCreate(BaseModel):
    product_id: Optional[int] = None
    rating: int = Field(..., ge=1, le=5)
    title: Optional[str] = Field(default=None, max_length=150)
    comment: Optional[str] = Field(default=None, max_length=2000)


class ReviewResponse(BaseModel):
    id: int
    product_id: int
    user_id: int
    rating: int
    title: Optional[str] = None
    comment: Optional[str] = None
    created_at: datetime
    user_name: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)


# ── Support schemas ──
class SupportTicketCreate(BaseModel):
    subject: str = Field(..., min_length=3, max_length=200)
    category: str = Field(..., min_length=2, max_length=100)
    message: str = Field(..., min_length=5, max_length=4000)


class SupportTicketResponse(BaseModel):
    id: int
    user_id: int
    subject: str
    category: str
    message: str
    status: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


# ── Address schemas ──
class AddressBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    phone: str = Field(..., min_length=5, max_length=25)
    address_line: str = Field(..., min_length=3, max_length=250)
    address_line_2: Optional[str] = Field(default=None, max_length=250)
    city: str = Field(..., min_length=1, max_length=100)
    state: str = Field(..., min_length=1, max_length=100)
    pincode: str = Field(..., min_length=3, max_length=20)
    country: Optional[str] = "United States"
    address_type: Optional[str] = "Home"
    is_default: bool = False


class AddressCreate(AddressBase):
    pass


class AddressUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    address_line: Optional[str] = None
    address_line_2: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None
    country: Optional[str] = None
    address_type: Optional[str] = None
    is_default: Optional[bool] = None


class AddressResponse(AddressBase):
    id: int
    user_id: int
    model_config = ConfigDict(from_attributes=True)


# ── Order schemas ──
class OrderBuyNowRequest(BaseModel):
    product_id: int
    variant_id: Optional[int] = None
    quantity: int = Field(default=1, ge=1, le=50)
    address_id: int
    idempotency_key: Optional[str] = Field(default=None, max_length=64)


class OrderCreateRequest(BaseModel):
    address_id: int
    idempotency_key: Optional[str] = Field(default=None, max_length=64)


class OrderItemResponse(BaseModel):
    id: int
    product_id: int
    variant_id: Optional[int] = None
    quantity: int
    price_at_time: float
    product: Optional[ProductResponse] = None
    variant: Optional[ProductVariantResponse] = None
    model_config = ConfigDict(from_attributes=True)


class OrderResponse(BaseModel):
    id: int
    order_number: Optional[str] = None
    user_id: int
    seller_id: Optional[int] = None
    total_amount: float
    discount_amount: float = 0.0
    delivery_charges: float = 0.0
    order_status: str
    payment_status: str
    status: Optional[str] = None
    delivery_address: Optional[str] = None
    created_at: datetime
    items: List[OrderItemResponse] = []
    model_config = ConfigDict(from_attributes=True)


# ── Wishlist schemas ──
class WishlistAdd(BaseModel):
    user_id: Optional[int] = None
    product_id: int


class WishlistRemove(BaseModel):
    user_id: Optional[int] = None
    product_id: int


class GoogleAuthRequest(BaseModel):
    id_token: str


# ── Referral schemas ──
class ApplyReferralRequest(BaseModel):
    referral_code: str = Field(..., min_length=4, max_length=32)


class ReferralRecordResponse(BaseModel):
    id: int
    referee_email: str
    status: str
    reward_amount: float
    qualifying_order_id: Optional[int] = None
    created_at: datetime
    rewarded_at: Optional[datetime] = None


class ReferralTransactionResponse(BaseModel):
    id: int
    amount: float
    tx_type: str
    description: Optional[str] = None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class ReferralSummaryResponse(BaseModel):
    referral_code: str
    referral_link: str
    wallet_balance: float
    total_referrals: int
    rewarded_referrals: int
    pending_referrals: int
    total_earned: float
    reward_per_referral: float
    qualifying_order_min: float
    referrals: List[ReferralRecordResponse] = []
    transactions: List[ReferralTransactionResponse] = []
