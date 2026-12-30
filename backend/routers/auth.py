import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from ..config import settings
from ..core.rate_limiter import make_rate_limit_dependency
from ..database import get_db
from ..models import db_models, schemas
from ..models.db_models import utcnow
from ..services.referral_service import ensure_user_referral_code, apply_referral_code

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login")
oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="auth/login", auto_error=False)

auth_rate_limit = make_rate_limit_dependency(
    "auth", max_requests=settings.AUTH_RATE_LIMIT_PER_MINUTE, window_seconds=60
)


def verify_password(plain_password: str, hashed_password: Optional[str]) -> bool:
    if not hashed_password or not plain_password:
        return False
    try:
        return pwd_context.verify(plain_password, hashed_password)
    except Exception:
        return False


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def get_role_str(role) -> str:
    if hasattr(role, "value"):
        return str(role.value).lower()
    return str(role).lower()


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire, "type": "access"})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


async def issue_token_pair(db: AsyncSession, user: db_models.User) -> dict:
    """Issue a short-lived access JWT plus a persisted, revocable refresh JWT."""
    role_str = get_role_str(user.role)
    access_delta = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.email, "id": user.id, "role": role_str},
        expires_delta=access_delta,
    )

    jti = uuid.uuid4().hex
    refresh_expires_utc = datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    refresh_payload = {
        "sub": user.email,
        "id": user.id,
        "jti": jti,
        "type": "refresh",
        "exp": refresh_expires_utc,
    }
    refresh_token = jwt.encode(refresh_payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)

    db.add(db_models.RefreshToken(
        jti=jti,
        user_id=user.id,
        expires_at=refresh_expires_utc.replace(tzinfo=None),
        revoked=False,
    ))
    await db.commit()

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": int(access_delta.total_seconds()),
    }


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> db_models.User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Session expired or invalid credentials. Please sign in again.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") == "refresh":
            raise credentials_exception
        email: Optional[str] = payload.get("sub")
        if not email:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    result = await db.execute(select(db_models.User).filter(db_models.User.email == email))
    user = result.scalars().first()
    if user is None or not user.is_active:
        raise credentials_exception
    return user


async def get_optional_current_user(
    token: Optional[str] = Depends(oauth2_scheme_optional),
    db: AsyncSession = Depends(get_db),
) -> Optional[db_models.User]:
    if not token:
        return None
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") == "refresh":
            return None
        email: Optional[str] = payload.get("sub")
        if not email:
            return None
        result = await db.execute(select(db_models.User).filter(db_models.User.email == email))
        user = result.scalars().first()
        return user if (user and user.is_active) else None
    except JWTError:
        return None


async def get_current_admin(
    current_user: db_models.User = Depends(get_current_user),
) -> db_models.User:
    if get_role_str(current_user.role) != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied. Administrator privileges required.",
        )
    return current_user


async def get_current_seller_or_admin(
    current_user: db_models.User = Depends(get_current_user),
) -> db_models.User:
    if get_role_str(current_user.role) not in ("seller", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied. Seller or administrator privileges required.",
        )
    return current_user


@router.get("/me", response_model=schemas.UserResponse)
async def get_auth_me(current_user: db_models.User = Depends(get_current_user)):
    return current_user


@router.post("/register", response_model=schemas.UserResponse, dependencies=[Depends(auth_rate_limit)])
async def register(user: schemas.UserCreate, db: AsyncSession = Depends(get_db)):
    clean_email = user.email.strip().lower()
    result = await db.execute(select(db_models.User).filter(db_models.User.email == clean_email))
    if result.scalars().first():
        raise HTTPException(status_code=400, detail="Email already registered")

    # Never allow privilege escalation via public registration payload.
    assigned_role = (
        db_models.UserRole.ADMIN
        if clean_email in settings.admin_emails_list
        else db_models.UserRole.USER
    )
    new_user = db_models.User(
        email=clean_email,
        name=(user.name.strip() if user.name else clean_email.split("@")[0].capitalize()),
        hashed_password=get_password_hash(user.password),
        role=assigned_role,
        is_active=True,
    )
    db.add(new_user)
    await db.flush()
    await ensure_user_referral_code(db, new_user)

    if user.referral_code:
        await apply_referral_code(db, new_user, user.referral_code)

    await db.commit()
    await db.refresh(new_user)
    logger.info("Registered user id=%s email=%s role=%s", new_user.id, new_user.email, get_role_str(new_user.role))
    return new_user


@router.post("/login", response_model=schemas.Token, dependencies=[Depends(auth_rate_limit)])
async def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
):
    clean_email = form_data.username.strip().lower()
    result = await db.execute(select(db_models.User).filter(db_models.User.email == clean_email))
    user = result.scalars().first()
    if not user or not verify_password(form_data.password, user.hashed_password):
        logger.warning("Failed login attempt for email=%s", clean_email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated. Please contact support.",
        )

    if clean_email in settings.admin_emails_list and get_role_str(user.role) != "admin":
        user.role = db_models.UserRole.ADMIN
    await ensure_user_referral_code(db, user)

    return await issue_token_pair(db, user)


@router.post("/refresh", response_model=schemas.Token, dependencies=[Depends(auth_rate_limit)])
async def refresh_session(
    payload: schemas.RefreshTokenRequest,
    db: AsyncSession = Depends(get_db),
):
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired refresh token. Please sign in again.",
    )
    try:
        decoded = jwt.decode(payload.refresh_token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if decoded.get("type") != "refresh":
            raise unauthorized
        jti = decoded.get("jti")
        user_id = decoded.get("id")
        if not jti or not user_id:
            raise unauthorized
    except JWTError:
        raise unauthorized

    rt_res = await db.execute(
        select(db_models.RefreshToken).where(db_models.RefreshToken.jti == jti)
    )
    rt = rt_res.scalars().first()
    if not rt or rt.revoked or rt.expires_at < utcnow():
        raise unauthorized

    user_res = await db.execute(select(db_models.User).where(db_models.User.id == user_id))
    user = user_res.scalars().first()
    if not user or not user.is_active:
        raise unauthorized

    # Rotate refresh token (revoke old one)
    rt.revoked = True
    return await issue_token_pair(db, user)


@router.post("/logout")
async def logout(
    payload: Optional[schemas.LogoutRequest] = None,
    db: AsyncSession = Depends(get_db),
):
    if payload and payload.refresh_token:
        try:
            decoded = jwt.decode(payload.refresh_token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
            jti = decoded.get("jti")
            if jti:
                rt_res = await db.execute(
                    select(db_models.RefreshToken).where(db_models.RefreshToken.jti == jti)
                )
                rt = rt_res.scalars().first()
                if rt:
                    rt.revoked = True
                    await db.commit()
        except JWTError:
            pass
    return {"status": "logged_out"}


@router.post("/google", response_model=schemas.Token, dependencies=[Depends(auth_rate_limit)])
async def google_login(
    request: schemas.GoogleAuthRequest,
    db: AsyncSession = Depends(get_db),
):
    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google Sign-In is not configured on this server. Set GOOGLE_CLIENT_ID in .env and configure Authorized JavaScript Origins in Google Cloud Console.",
        )
    try:
        idinfo = google_id_token.verify_oauth2_token(
            request.id_token, google_requests.Request(), settings.GOOGLE_CLIENT_ID
        )
        email = idinfo.get("email")
        name = idinfo.get("name")
        if not email:
            raise HTTPException(status_code=400, detail="Email not found in Google token")
        clean_email = email.strip().lower()
    except ValueError as exc:
        logger.warning("Google OAuth verification failed: %s", exc)
        raise HTTPException(
            status_code=400,
            detail="Invalid Google token or origin authorization mismatch. Verify GOOGLE_CLIENT_ID and Authorized JavaScript Origins.",
        )

    result = await db.execute(select(db_models.User).filter(db_models.User.email == clean_email))
    user = result.scalars().first()

    if not user:
        role = (
            db_models.UserRole.ADMIN
            if clean_email in settings.admin_emails_list
            else db_models.UserRole.USER
        )
        user = db_models.User(
            email=clean_email,
            name=name or clean_email.split("@")[0].capitalize(),
            hashed_password=None,
            role=role,
            is_active=True,
        )
        db.add(user)
        await db.flush()
    else:
        if not user.is_active:
            raise HTTPException(status_code=403, detail="Account is deactivated.")
        if name and not user.name:
            user.name = name
        if clean_email in settings.admin_emails_list and get_role_str(user.role) != "admin":
            user.role = db_models.UserRole.ADMIN

    await ensure_user_referral_code(db, user)
    return await issue_token_pair(db, user)
