"""Controlled admin management. Run on the server, by someone with access to it (not through the web app):

    cd backend
    .venv\\Scripts\\python -m app.manage list-admins
    .venv\\Scripts\\python -m app.manage create-admin --email you@company.com --name "You"
    .venv\\Scripts\\python -m app.manage promote --email existing@company.com
    .venv\\Scripts\\python -m app.manage demote --email someone@company.com
    .venv\\Scripts\\python -m app.manage reset-password --email you@company.com

Passwords are typed at a hidden prompt (or read from VIRALMIND_ADMIN_PASSWORD for unattended setup) and never
passed as a command-line argument, so they don't end up in shell history. Every change is audit-logged.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys

from .db import SessionLocal, init_db
from .models import AuthSession, User
from .security import audit
from .services import accounts


def _password() -> str:
    env = os.environ.get("VIRALMIND_ADMIN_PASSWORD")
    if env:
        return env
    first = getpass.getpass("New password (min 10 characters, hidden as you type): ")
    if getpass.getpass("Repeat the password: ") != first:
        sys.exit("Passwords don't match.")
    return first


def _find(db, email: str) -> User:
    u = db.query(User).filter_by(email=accounts.normalise_email(email)).one_or_none()
    if u is None:
        sys.exit(f"No account with that email. Use create-admin to make one.")
    return u


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.manage", description="Manage ViralMind platform admins.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-admin", help="Create a new ADMIN account (with its own workspace)")
    c.add_argument("--email", required=True)
    c.add_argument("--name", default="")
    c.add_argument("--adopt-legacy", action="store_true",
                   help="Give this admin's workspace any content created before accounts existed")
    for name in ("promote", "demote"):
        sub.add_parser(name, help=f"{name.title()} an existing account").add_argument("--email", required=True)
    sub.add_parser("list-admins", help="List ADMIN accounts")
    sub.add_parser("reset-password", help="Set a new password for an account (signs it out everywhere)") \
        .add_argument("--email", required=True)
    args = ap.parse_args(argv)

    init_db()
    db = SessionLocal()
    try:
        if args.cmd == "list-admins":
            for u in db.query(User).filter(User.role == "ADMIN").order_by(User.id):
                print(f"{u.id}\t{u.email}\t{'active' if u.is_active else 'disabled'}")
            return 0
        if args.cmd == "reset-password":
            u = _find(db, args.email)
            pw = _password()
            accounts.check_password_strength(pw, u.email)
            u.password_hash = accounts.hash_password(pw)
            u.failed_logins, u.locked_until = 0, None  # also clears a lockout from wrong guesses
            db.query(AuthSession).filter_by(user_id=u.id).delete()
            audit(db, "admin.password_reset", "user", u.id, actor="cli")
            db.commit()
            print(f"Password changed for account {u.id} ({u.role}). Sign in at /login.")
            return 0
        if args.cmd == "create-admin":
            u = accounts.create_account(db, email=args.email, password=_password(), name=args.name, role="ADMIN",
                                        actor="cli", verified=True)  # the server operator vouches for it
            if args.adopt_legacy:
                accounts.adopt_existing_data(db, u.active_workspace_id)
            print(f"Created admin account {u.id}. Sign in at /login.")
            return 0
        u = _find(db, args.email)
        accounts.set_platform_role(db, u, "ADMIN" if args.cmd == "promote" else "USER", actor="cli")
        print(f"Account {u.id} is now {u.role}.")
        return 0
    except accounts.AuthError as e:
        print(f"Refused: {e}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
