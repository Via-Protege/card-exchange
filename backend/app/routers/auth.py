from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_session
from ..deps import current_user
from ..models import User
from ..security import COOKIE, hash_password, make_session_token, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    confirm_adult: bool

    @field_validator("confirm_adult")
    @classmethod
    def _adult(cls, v: bool) -> bool:
        if not v:
            raise ValueError("You must be 18 or older to use the exchange")
        return v


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: str
    email: str
    is_admin: bool
    has_payment_method: bool
    seller_account: bool


def user_out(u: User) -> UserOut:
    return UserOut(id=u.id, email=u.email, is_admin=u.is_admin,
                   has_payment_method=bool(u.stripe_payment_method), seller_account=bool(u.stripe_account_id))


def _set_cookie(resp: Response, user: User) -> None:
    resp.set_cookie(COOKIE, make_session_token(user.id), max_age=settings.session_ttl_seconds,
                    httponly=True, samesite="lax", secure=settings.session_cookie_secure)


@router.post("/signup", response_model=UserOut)
async def signup(body: SignupIn, resp: Response, session: AsyncSession = Depends(get_session)):
    email = body.email.lower()
    if await session.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "An account with that email already exists")
    user = User(email=email, password_hash=hash_password(body.password))
    session.add(user)
    await session.commit()
    _set_cookie(resp, user)
    return user_out(user)


@router.post("/login", response_model=UserOut)
async def login(body: LoginIn, resp: Response, session: AsyncSession = Depends(get_session)):
    user = await session.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password")
    _set_cookie(resp, user)
    return user_out(user)


@router.post("/logout")
async def logout(resp: Response):
    resp.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(current_user)):
    return user_out(user)
