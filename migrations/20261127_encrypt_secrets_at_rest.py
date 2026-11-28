"""Rewrite legacy plaintext secrets so EncryptedText stores Fernet tokens.

Not invoked on startup. See migrations/README.md.

    QUICKLY_ENCRYPTION_KEY=... DATABASE_URL=... \\
        python migrations/20261127_encrypt_secrets_at_rest.py --apply
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

# Allow `python migrations/...` from the repository root.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _needs_encryption(value: str | None) -> bool:
    if not value:
        return False
    return not str(value).startswith("gAAAAA")


async def _rewrite(apply: bool) -> int:
    from sqlalchemy import select
    from sqlalchemy.orm.attributes import flag_modified

    from app.database import AsyncSessionLocal
    from app.models import AppSetting, GmailAccount, Office365Account, User
    from app.security import init_encryption

    key = (os.getenv("QUICKLY_ENCRYPTION_KEY") or "").strip()
    if not key:
        raise SystemExit("QUICKLY_ENCRYPTION_KEY is required")
    init_encryption(key)

    changed = 0
    async with AsyncSessionLocal() as db:
        gmail = (await db.execute(select(GmailAccount))).scalars().all()
        for row in gmail:
            dirty = False
            if _needs_encryption(row.access_token):
                flag_modified(row, "access_token")
                dirty = True
            if _needs_encryption(row.refresh_token):
                flag_modified(row, "refresh_token")
                dirty = True
            if dirty:
                changed += 1

        office = (await db.execute(select(Office365Account))).scalars().all()
        for row in office:
            dirty = False
            if _needs_encryption(row.access_token):
                flag_modified(row, "access_token")
                dirty = True
            if _needs_encryption(row.refresh_token):
                flag_modified(row, "refresh_token")
                dirty = True
            if dirty:
                changed += 1

        users = (await db.execute(select(User))).scalars().all()
        for row in users:
            dirty = False
            if _needs_encryption(row.notif_access_token):
                flag_modified(row, "notif_access_token")
                dirty = True
            if _needs_encryption(row.notif_refresh_token):
                flag_modified(row, "notif_refresh_token")
                dirty = True
            if dirty:
                changed += 1

        settings = (await db.execute(select(AppSetting))).scalars().all()
        for row in settings:
            # The passphrase has to stay readable before Fernet is loaded.
            if row.key == "quickly_encryption_key":
                continue
            if _needs_encryption(row.value):
                flag_modified(row, "value")
                changed += 1

        if apply:
            await db.commit()
        else:
            await db.rollback()
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write the encrypted values. Without this flag the script only counts rows.",
    )
    args = parser.parse_args()
    count = asyncio.run(_rewrite(args.apply))
    action = "encrypted" if args.apply else "would encrypt"
    print(f"{action} {count} row(s). Secret values were not printed.")


if __name__ == "__main__":
    main()
