"""Create the vault admin account (and optionally demo testers).

Usage: python -m app.seed admin@example.com 'a-strong-password' [tester1@example.com ...]
Testers get the same password; share it privately and have them change nothing else in demo mode.
"""
import asyncio
import sys

from sqlalchemy import select

from . import db
from .models import User
from .security import hash_password


async def main(admin_email: str, password: str, testers: list[str]) -> None:
    await db.configure()
    async with db.sessionmaker()() as s:
        for email, admin in [(admin_email, True), *[(t, False) for t in testers]]:
            email = email.lower()
            user = await s.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(email=email, password_hash=hash_password(password))
                s.add(user)
            user.is_admin = admin
            print(f"{'admin ' if admin else 'tester'} {email}")
        await s.commit()
    await db.dispose()


if __name__ == "__main__":
    if len(sys.argv) < 3 or len(sys.argv[2]) < 10:
        sys.exit("usage: python -m app.seed ADMIN_EMAIL PASSWORD(10+ chars) [TESTER_EMAIL ...]")
    asyncio.run(main(sys.argv[1], sys.argv[2], sys.argv[3:]))
