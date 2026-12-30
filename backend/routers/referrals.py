from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from ..config import settings
from ..database import get_db
from ..models import db_models, schemas
from ..services.referral_service import ensure_user_referral_code, apply_referral_code
from .auth import get_current_user

router = APIRouter(prefix="/referrals", tags=["referrals"])


@router.get("/me", response_model=schemas.ReferralSummaryResponse)
async def get_my_referrals(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    code = await ensure_user_referral_code(db, user)
    await db.commit()

    # Build shareable frontend URL using origin header when present
    origin = request.headers.get("origin") or "http://localhost:3000"
    referral_link = f"{origin.rstrip('/')}/login?mode=register&ref={code}"

    # Load referrals created by this user
    ref_res = await db.execute(
        select(db_models.Referral, db_models.User.email)
        .join(db_models.User, db_models.Referral.referee_id == db_models.User.id)
        .where(db_models.Referral.referrer_id == user.id)
        .order_by(db_models.Referral.created_at.desc())
    )
    rows = ref_res.all()

    referral_records = []
    rewarded_count = 0
    pending_count = 0
    total_earned = 0.0

    for ref, referee_email in rows:
        # Mask referee email slightly for privacy
        parts = referee_email.split("@")
        masked = f"{parts[0][:2]}***@{parts[1]}" if len(parts) == 2 else "***"
        if ref.status == db_models.ReferralStatus.REWARDED.value:
            rewarded_count += 1
            total_earned += ref.reward_amount or 0.0
        elif ref.status == db_models.ReferralStatus.PENDING.value:
            pending_count += 1
        referral_records.append(
            schemas.ReferralRecordResponse(
                id=ref.id,
                referee_email=masked,
                status=ref.status,
                reward_amount=round(ref.reward_amount or 0.0, 2),
                qualifying_order_id=ref.qualifying_order_id,
                created_at=ref.created_at,
                rewarded_at=ref.rewarded_at,
            )
        )

    tx_res = await db.execute(
        select(db_models.ReferralTransaction)
        .where(db_models.ReferralTransaction.user_id == user.id)
        .order_by(db_models.ReferralTransaction.created_at.desc())
        .limit(50)
    )
    transactions = tx_res.scalars().all()

    return schemas.ReferralSummaryResponse(
        referral_code=code,
        referral_link=referral_link,
        wallet_balance=round(user.wallet_balance or 0.0, 2),
        total_referrals=len(rows),
        rewarded_referrals=rewarded_count,
        pending_referrals=pending_count,
        total_earned=round(total_earned, 2),
        reward_per_referral=round(settings.REFERRAL_REWARD_AMOUNT, 2),
        qualifying_order_min=round(settings.REFERRAL_QUALIFYING_ORDER_MIN, 2),
        referrals=referral_records,
        transactions=transactions,
    )


@router.post("/apply")
async def apply_referral(
    payload: schemas.ApplyReferralRequest,
    db: AsyncSession = Depends(get_db),
    user: db_models.User = Depends(get_current_user),
):
    code = payload.referral_code.strip().upper()
    if user.referral_code and code == user.referral_code.upper():
        raise HTTPException(status_code=400, detail="You cannot use your own referral code.")
    if user.referred_by_id is not None:
        raise HTTPException(status_code=400, detail="A referral code has already been applied to your account.")

    # Verify referrer exists
    res = await db.execute(select(db_models.User).where(db_models.User.referral_code == code))
    referrer = res.scalars().first()
    if not referrer:
        raise HTTPException(status_code=404, detail="Invalid referral code.")

    referral = await apply_referral_code(db, user, code)
    if not referral:
        raise HTTPException(status_code=400, detail="Unable to apply referral code (already used or ineligible).")

    await db.commit()
    return {
        "status": "applied",
        "referral_code": code,
        "message": f"Referral applied! Complete an order of ${settings.REFERRAL_QUALIFYING_ORDER_MIN:.2f}+ to unlock bonuses.",
    }
