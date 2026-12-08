"""Server-console admin commands.

python -m app.cli create-user <username>
python -m app.cli reset-2fa <username>
"""

import argparse
import getpass
import sys

from sqlalchemy import select

from app.db import get_sessionmaker
from app.models import User
from app.services import auth as auth_service
from app.services.auth import AuthError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-user", help="Create the owner account")
    p.add_argument("username")
    p = sub.add_parser("reset-2fa", help="Clear two-factor so it is set up again at next login")
    p.add_argument("username")
    args = parser.parse_args(argv)

    with get_sessionmaker()() as db:
        try:
            if args.command == "create-user":
                password = getpass.getpass("Password (min 12 characters): ")
                if password != getpass.getpass("Repeat password: "):
                    print("Passwords do not match.", file=sys.stderr)
                    return 1
                auth_service.create_user(db, args.username, password)
                print(f"Created user {args.username!r}. Sign in to set up two-factor auth.")
            elif args.command == "reset-2fa":
                user = db.scalar(select(User).where(User.username == args.username.lower()))
                if user is None:
                    print(f"No user {args.username!r}.", file=sys.stderr)
                    return 1
                auth_service.reset_2fa(db, user)
                print(f"Two-factor reset for {args.username!r}; all sessions signed out.")
            db.commit()
        except AuthError as e:
            print(str(e), file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
