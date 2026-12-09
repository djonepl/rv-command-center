"""Command-line helpers: python -m rvcc.cli <command>."""

import argparse
import asyncio
import getpass
import sys

from sqlalchemy import select

from rvcc.config import get_settings
from rvcc.core import audit
from rvcc.core.models import Role, User
from rvcc.core.security import hash_password
from rvcc.db import db

# Generic placeholder people for demo mode only. Real family members are added in the app.
DEMO_USERS = [
    ("demo-adult-1", "Demo Adult 1", Role.adult, "#4f8fd6"),
    ("demo-adult-2", "Demo Adult 2", Role.adult, "#d6844f"),
    ("demo-kid-1", "Demo Kid 1", Role.member, "#72c5b3"),
    ("demo-kid-2", "Demo Kid 2", Role.member, "#b38bd6"),
]


async def create_admin(username: str, display_name: str, password: str) -> None:
    async with db.session() as s:
        if (await s.execute(select(User).where(User.username == username.lower()))).scalar_one_or_none():
            sys.exit(f"User {username} already exists")
        user = User(username=username.lower(), display_name=display_name, role=Role.admin.value,
                    password_hash=hash_password(password))
        s.add(user)
        await s.flush()
        audit.record(s, "user.created", target=f"user:{user.id}", detail={"role": "admin", "via": "cli"})
        await s.commit()
    print(f"Created admin {username}")


async def seed_demo(password: str) -> None:
    if not get_settings().demo_mode:
        sys.exit("Refusing to seed: RVCC_DEMO_MODE is false")
    async with db.session() as s:
        for username, name, role, color in DEMO_USERS:
            if (await s.execute(select(User).where(User.username == username))).scalar_one_or_none():
                continue
            s.add(User(username=username, display_name=name, role=role.value, color=color,
                       password_hash=hash_password(password)))
            print(f"Added {username}")
        await s.commit()


def main() -> None:
    parser = argparse.ArgumentParser(prog="rvcc")
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("create-admin", help="Create an admin user (for recovery or scripted setup)")
    a.add_argument("username")
    a.add_argument("--name", default=None)
    d = sub.add_parser("seed-demo", help="Add placeholder demo users (demo mode only)")
    d.add_argument("--password", default="demo-pass-1")
    args = parser.parse_args()

    db.init(get_settings().database_url)

    async def run() -> None:
        try:
            if args.cmd == "create-admin":
                password = getpass.getpass("Password: ")
                if len(password) < 8:
                    sys.exit("Password must be at least 8 characters")
                await create_admin(args.username, args.name or args.username, password)
            elif args.cmd == "seed-demo":
                await seed_demo(args.password)
        finally:
            await db.dispose()

    asyncio.run(run())


if __name__ == "__main__":
    main()
