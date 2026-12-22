from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from .db import get_session
from .models import User
from .security import COOKIE, read_session_token


async def current_user(request: Request, session: AsyncSession = Depends(get_session)) -> User:
    user_id = read_session_token(request.cookies.get(COOKIE, ""))
    user = await session.get(User, user_id) if user_id else None
    if user is None:
        raise HTTPException(401, "Please log in")
    return user


async def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "Vault staff only")
    return user
