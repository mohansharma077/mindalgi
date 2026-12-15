from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings

settings = get_settings()
_is_sqlite = settings.database_url.startswith("sqlite")

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False, "timeout": 30} if _is_sqlite else {},
    pool_pre_ping=True,
)

if _is_sqlite:

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _):  # pragma: no cover - driver hook
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    from . import models  # noqa: F401  (register tables)

    from . import tenancy  # noqa: F401  (register workspace isolation hooks)

    Base.metadata.create_all(engine)
    _add_missing_columns()
    _backfill_payment_mode()
    from .services import plans

    plans.seed_defaults()


def _backfill_payment_mode() -> None:
    """Older payments don't record their Stripe mode; their ids and invoice links do (cs_test_…, …/test_…)."""
    from sqlalchemy import text

    with engine.begin() as con:
        con.execute(text("UPDATE payments SET livemode = 0 WHERE livemode IS NULL AND (stripe_id LIKE 'cs#_test#_%' "
                         "ESCAPE '#' OR instr(coalesce(invoice_url, ''), '/test_') > 0)"))
        con.execute(text("UPDATE payments SET livemode = 1 WHERE livemode IS NULL AND (stripe_id LIKE 'cs#_live#_%' "
                         "ESCAPE '#' OR instr(coalesce(invoice_url, ''), '/live_') > 0)"))


# Lightweight additive migrations (new nullable/defaulted columns on existing databases).
_NEW_COLUMNS = {
    "scripts": {"storyboard": "JSON"},
    "videos": {"video_mode": "VARCHAR(20) DEFAULT 'free'", "edit_profile": "JSON",
               "source": "VARCHAR(20) DEFAULT 'script'", "clip_id": "INTEGER"},
    "usage_records": {"credits_charged": "FLOAT DEFAULT 0"},
    "jobs": {"priority": "INTEGER DEFAULT 0"},
    "credit_ledger": {"workspace_id": "INTEGER", "allocations": "JSON", "provider_cost_usd": "FLOAT",
                      "user_id": "INTEGER"},
    "users": {"role": "VARCHAR(20) DEFAULT 'USER'", "deleted_at": "DATETIME", "email_verified_at": "DATETIME"},
    "plans": {"entitlements": "JSON", "limits": "JSON"},
    "clip_projects": {"live": "JSON", "preview": "VARCHAR(500)"},
    "payments": {"livemode": "BOOLEAN"},
    "publications": {"disable_duet": "BOOLEAN DEFAULT 1", "disable_stitch": "BOOLEAN DEFAULT 1",
                     "brand_organic": "BOOLEAN DEFAULT 0", "brand_content": "BOOLEAN DEFAULT 0"},
}
# Tables that became workspace-owned (multi-account SaaS). Existing rows are adopted by the first account.
TENANT_TABLES = ["audit_logs", "notifications", "usage_records", "jobs", "research_cycles", "trend_signals", "ideas",
                 "scripts", "assets", "videos", "tiktok_accounts", "oauth_states", "publications", "video_metrics",
                 "account_snapshots", "strategy_lessons", "comments", "clip_projects", "clips"]
for _t in TENANT_TABLES:
    _NEW_COLUMNS.setdefault(_t, {})["workspace_id"] = "INTEGER"
# Columns that used to be NOT NULL and must now accept NULL (clip videos have no script/idea).
_NOW_NULLABLE = {"videos": ["script_id", "idea_id"]}


def _add_missing_columns() -> None:
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    with engine.begin() as conn:
        for table, cols in _NEW_COLUMNS.items():
            if not insp.has_table(table):
                continue
            have = {c["name"] for c in insp.get_columns(table)}
            for name, ddl in cols.items():
                if name not in have:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
                    if (table, name) == ("users", "email_verified_at"):
                        # Accounts that existed before verification was required keep working: they're
                        # treated as verified once, at upgrade time. Every new account must verify.
                        conn.execute(text("UPDATE users SET email_verified_at = COALESCE(last_login_at, created_at) "
                                          "WHERE deleted_at IS NULL"))
                if name == "workspace_id":
                    conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table}_workspace_id ON {table} (workspace_id)"))
        if insp.has_table("users"):  # role became explicit: carry over existing platform admins
            # Idempotent: set_role() keeps is_admin in step, so a later demotion is never undone here.
            conn.execute(text("UPDATE users SET role = 'ADMIN' WHERE is_admin = 1 AND (role IS NULL OR role = 'USER')"))
            conn.execute(text("UPDATE users SET role = 'USER' WHERE role IS NULL"))
    if _is_sqlite:
        _relax_not_null()


def _relax_not_null() -> None:
    """SQLite cannot ALTER a column's nullability, so rebuild the table (data, indexes and FKs preserved)."""
    from sqlalchemy import inspect, text

    for table, cols in _NOW_NULLABLE.items():
        insp = inspect(engine)
        if not insp.has_table(table):
            continue
        info = {c["name"]: c for c in insp.get_columns(table)}
        if not any(c in info and not info[c]["nullable"] for c in cols):
            continue
        model_table = Base.metadata.tables[table]
        names = [c.name for c in model_table.columns if c.name in info]
        col_list = ", ".join(f'"{n}"' for n in names)
        with engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
            conn.exec_driver_sql("PRAGMA legacy_alter_table=ON")  # keep other tables' FKs pointing at the name
            conn.commit()  # pragmas must be outside the rebuild transaction
            try:
                with conn.begin():
                    for (idx,) in conn.execute(text("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=:t "
                                                    "AND sql IS NOT NULL"), {"t": table}).all():
                        conn.exec_driver_sql(f'DROP INDEX "{idx}"')
                    conn.exec_driver_sql(f'ALTER TABLE "{table}" RENAME TO "{table}__old"')
                    model_table.create(conn)
                    conn.exec_driver_sql(f'INSERT INTO "{table}" ({col_list}) SELECT {col_list} FROM "{table}__old"')
                    conn.exec_driver_sql(f'DROP TABLE "{table}__old"')
            finally:
                conn.exec_driver_sql("PRAGMA legacy_alter_table=OFF")
                conn.exec_driver_sql("PRAGMA foreign_keys=ON")
                conn.commit()
