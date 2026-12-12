"""
Create the first dashboard admin from environment variables (used on Render at startup).
If ADMIN_EMAIL and ADMIN_PASSWORD are set and that admin doesn't exist yet, it is created.
"""
import asyncio
import os

from sqlalchemy import select

from app.admin.security import hash_password
from app.db.models import AdminUser
from app.db.session import SessionLocal, engine


async def main() -> None:
    email = os.environ.get("ADMIN_EMAIL", "").lower().strip()
    password = os.environ.get("ADMIN_PASSWORD", "")
    if not email or not password:
        print("bootstrap_admin: ADMIN_EMAIL / ADMIN_PASSWORD not set - skipped")
        return
    if len(password) < 10:
        print("bootstrap_admin: ADMIN_PASSWORD must be at least 10 characters - skipped")
        return
    try:
        async with SessionLocal() as db:
            if await db.scalar(select(AdminUser).where(AdminUser.email == email)):
                print(f"bootstrap_admin: {email} already exists - nothing to do")
                return
            db.add(AdminUser(email=email, password_hash=hash_password(password)))
            await db.commit()
            print(f"bootstrap_admin: created admin {email}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
