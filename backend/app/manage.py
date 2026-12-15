"""Controlled admin management. Run on the server, by someone with access to it (not through the web app):

    cd backend
    .venv\\Scripts\\python -m app.manage list-admins
    .venv\\Scripts\\python -m app.manage create-admin --email you@company.com --name "You"
    .venv\\Scripts\\python -m app.manage promote --email existing@company.com
    .venv\\Scripts\\python -m app.manage demote --email someone@company.com
    .venv\\Scripts\\python -m app.manage reset-password --email you@company.com
    .venv\\Scripts\\python -m app.manage backup [--to D:\\Backups] [--keep 14]

Passwords are typed at a hidden prompt (or read from MINDALGI_ADMIN_PASSWORD for unattended setup) and never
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
    env = os.environ.get("MINDALGI_ADMIN_PASSWORD") or os.environ.get("VIRALMIND_ADMIN_PASSWORD")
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


def _backup(to: str | None, keep: int, if_older_than: float | None = None) -> int:
    """Online SQLite backup (consistent even while the server is writing), checked before old copies are pruned."""
    import sqlite3
    import time
    from datetime import datetime
    from pathlib import Path

    from .config import DATA_DIR, get_settings

    url = get_settings().database_url
    if not url.startswith("sqlite:///"):
        print("This database isn't SQLite: back it up with your database's own tool (e.g. pg_dump).", file=sys.stderr)
        return 1
    src = Path(url.removeprefix("sqlite:///"))
    folder = Path(to) if to else DATA_DIR / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    if if_older_than:
        newest = max((f.stat().st_mtime for f in folder.glob("mindalgi-*.db")), default=0)
        if time.time() - newest < if_older_than * 3600:
            return 0  # a recent backup exists: nothing to do (called every few minutes by the start script)
    dest = folder / f"mindalgi-{datetime.now():%Y%m%d-%H%M%S}.db"
    n = 1
    while dest.exists():  # never overwrite an existing backup
        dest = folder / f"mindalgi-{datetime.now():%Y%m%d-%H%M%S}-{n}.db"
        n += 1
    s, d = sqlite3.connect(src), sqlite3.connect(dest)
    try:
        s.backup(d)
        ok = d.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        d.close()
        s.close()
    if not ok:
        dest.unlink(missing_ok=True)
        print("Backup failed its integrity check and was deleted. Older backups were kept.", file=sys.stderr)
        return 1
    # newest last; includes copies made before the rename (viralmind-*.db)
    copies = sorted([*folder.glob("mindalgi-*.db"), *folder.glob("viralmind-*.db")], key=lambda f: f.stat().st_mtime)
    old = copies[:-max(1, keep)]
    for f in old:
        f.unlink()
    print(f"{datetime.now():%Y-%m-%d %H:%M}  Backed up to {dest} ({dest.stat().st_size // 1024} KB). "
          f"Removed {len(old)} older backup(s).")
    print("The encryption key is NOT in this backup, on purpose: keep a copy of backend/data/.master_key "
          "(or MINDALGI_MASTER_KEY) somewhere separate, e.g. a password manager, or saved API keys can't be read "
          "after a restore.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.manage", description="Manage Mindalgi platform admins.")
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
    b = sub.add_parser("backup", help="Copy the database safely while the app runs; keeps the newest N copies")
    b.add_argument("--to", default=None, help="Folder for backups (default backend/data/backups)")
    b.add_argument("--keep", type=int, default=14, help="How many backups to keep (default 14)")
    b.add_argument("--if-older-than", type=float, default=None, metavar="HOURS",
                   help="Only back up if the newest backup is older than this (for frequent scheduled runs)")
    args = ap.parse_args(argv)
    if args.cmd == "backup":
        return _backup(args.to, args.keep, args.if_older_than)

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
