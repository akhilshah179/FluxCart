import logging
import secrets
import string
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from ..config import settings
from ..models import db_models
from ..models.db_models import utcnow

logger = logging.getLogger(__name__)

_ALPHABET = string.ascii_uppercase + string.digits


def generate_referral_code(prefix: str = "FX", length: int = 6) -> str:
    suffix = "".join(secrets.choice(_ALPHABET) for _ in range(length))
    return f"{prefix}{suffix}"


async def ensure_user_referral_code(db: AsyncSession, user: db_models.User) -> str:
    """Guarantee a user has a unique referral code persisted in the DB."""
    if user.referral_code:
        return user.referral_code
    for _ in range(12):
        code = generate_referral_code()
        existing = await db.execute(
            select(db_models.User.id).where(db_models.User.referral_code == code)
        )
        if not existing.scalars().first():
            user.referral_code = code
            await db.flush()
            return code
    # Extremely unlikely fallback
    code = f"FX{user.id}{secrets.token_hex(2).upper()}"
    user.referral_code = code
    await db.flush()
    return code


async def apply_referral_code(
    db: AsyncSession,
    referee: db_models.User,
    code: str,
) -> Optional[db_models.Referral]:
    """
    Link a newly referred user to their referrer.
    Enforces:
      - Valid existing active referrer
      - No self-referral
      - Each referee can only be referred once
    """
    clean_code = (code or "").strip().upper()
    if not clean_code:
        return None

    # Already referred?
    if referee.referred_by_id is not None:
        return None
    existing_ref = await db.execute(
        select(db_models.Referral).where(db_models.Referral.referee_id == referee.id)
    )
    if existing_ref.scalars().first():
        return None

    # Lookup referrer
    res = await db.execute(
        select(db_models.User).where(db_models.User.referral_code == clean_code)
    )
    referrer = res.scalars().first()
    if not referrer or not referrer.is_active:
        return None

    # Prevent self-referral (by id or email)
    if referrer.id == referee.id or referrer.email.lower() == referee.email.lower():
        return None

    referee.referred_by_id = referrer.id
    referral = db_models.Referral(
        referrer_id=referrer.id,
        referee_id=referee.id,
        referral_code=clean_code,
        status=db_models.ReferralStatus.PENDING.value,
        reward_amount=0.0,
    )
    db.add(referral)
    await db.flush()
    logger.info("Referral created: referrer=%s -> referee=%s (code=%s)", referrer.id, referee.id, clean_code)
    return referral


async def process_referral_reward_for_order(
    db: AsyncSession,
    order: db_models.Order,
) -> Optional[db_models.Referral]:
    """
    If the ordering user has a pending referral and the order meets the qualifying
    minimum, reward both referrer and referee exactly once inside the order transaction.
    """
    if order.total_amount < settings.REFERRAL_QUALIFYING_ORDER_MIN:
        return None

    res = await db.execute(
        select(db_models.Referral).where(
            db_models.Referral.referee_id == order.user_id,
            db_models.Referral.status == db_models.ReferralStatus.PENDING.value,
        )
    )
    referral = res.scalars().first()
    if not referral:
        return None

    # Fetch referrer & referee
    referrer_res = await db.execute(select(db_models.User).where(db_models.User.id == referral.referrer_id))
    referee_res = await db.execute(select(db_models.User).where(db_models.User.id == referral.referee_id))
    referrer = referrer_res.scalars().first()
    referee = referee_res.scalars().first()
    if not referrer or not referee:
        return None

    reward = round(float(settings.REFERRAL_REWARD_AMOUNT), 2)
    referee_bonus = round(float(settings.REFERRAL_REFEREE_DISCOUNT), 2)

    referral.status = db_models.ReferralStatus.REWARDED.value
    referral.reward_amount = reward
    referral.qualifying_order_id = order.id
    referral.rewarded_at = utcnow()

    referrer.wallet_balance = round((referrer.wallet_balance or 0.0) + reward, 2)
    db.add(db_models.ReferralTransaction(
        user_id=referrer.id,
        referral_id=referral.id,
        amount=reward,
        tx_type="referral_bonus",
        description=f"Referral reward for qualifying order #{order.order_number or order.id}",
    ))

    if referee_bonus > 0:
        referee.wallet_balance = round((referee.wallet_balance or 0.0) + referee_bonus, 2)
        db.add(db_models.ReferralTransaction(
            user_id=referee.id,
            referral_id=referral.id,
            amount=referee_bonus,
            tx_type="welcome_bonus",
            description=f"Welcome referral bonus on qualifying order #{order.order_number or order.id}",
        ))

    logger.info("Referral rewarded: referrer=%s (+%.2f), referee=%s (+%.2f)", referrer.id, reward, referee.id, referee_bonus)
    return referral
