"""
Secure Administrator Password Reset CLI Utility.

This script NEVER runs automatically, contains zero hardcoded passwords,
and never prints plaintext credentials. Run interactively when an administrator
needs to rotate their local password directly against SQLite.

Usage (from backend/):
    .\\venv\\Scripts\\python.exe scripts/reset_admin_password.py --username admin
"""

import argparse
import asyncio
import getpass
import sys
from pathlib import Path

from sqlalchemy.future import select

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.core.security import hash_password  # noqa: E402
from app.database import async_session_maker  # noqa: E402
from app.models.models import User  # noqa: E402

MIN_PASSWORD_LENGTH = 10


async def _reset_password(username: str, new_password: str) -> None:
    async with async_session_maker() as db:
        result = await db.execute(select(User).where(User.username == username))
        user = result.scalars().first()
        if not user:
            raise SystemExit(f"Error: User '{username}' not found.")
        if user.role != "admin":
            raise SystemExit(f"Error: User '{username}' does not hold role='admin'.")
        user.password_hash = hash_password(new_password)
        await db.commit()
        print(f"Password updated cleanly for admin user '{username}'.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset an administrator password securely via interactive prompt.")
    parser.add_argument("--username", required=True, help="Target administrator username")
    args = parser.parse_args()

    pw1 = getpass.getpass(f"Enter new password for '{args.username}' (min {MIN_PASSWORD_LENGTH} chars): ")
    if len(pw1) < MIN_PASSWORD_LENGTH:
        raise SystemExit(f"Error: Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    pw2 = getpass.getpass("Confirm new password: ")
    if pw1 != pw2:
        raise SystemExit("Error: Passwords do not match.")

    asyncio.run(_reset_password(args.username, pw1))


if __name__ == "__main__":
    main()
