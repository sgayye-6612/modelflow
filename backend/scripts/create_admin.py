"""
Create (or reset the password of) a dashboard admin.
Run from the backend folder:   python -m scripts.create_admin you@example.com

The password is read from the ADMIN_PASSWORD environment variable if set
(useful when pasting into a hidden prompt doesn't work), otherwise asked for (hidden).
"""
import asyncio
import getpass
import os
import sys

from sqlalchemy import select

from app.admin.security import hash_password
from app.db.models import AdminUser
from app.db.session import SessionLocal, engine


async def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m scripts.create_admin <email>")
    email = sys.argv[1].lower().strip()
    password = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Admin password (hidden, min 10 chars): ")
    if len(password) < 10:
        raise SystemExit("Password must be at least 10 characters - nothing saved.")
    try:
        async with SessionLocal() as db:
            admin = await db.scalar(select(AdminUser).where(AdminUser.email == email))
            if admin:
                admin.password_hash = hash_password(password)
                admin.is_active = True
                print(f"Password reset for {email}")
            else:
                db.add(AdminUser(email=email, password_hash=hash_password(password)))
                print(f"Admin created: {email}")
            await db.commit()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
