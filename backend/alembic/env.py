"""Alembic environment — autodiscovers every ORM module so migrations capture
the full schema (MVP tables + all production provider tables).

Non-destructive by design: migrations only ADD tables/columns. The DATABASE_URL
comes from the environment (same as the app)."""
from __future__ import annotations

import importlib
import logging
import os
import pkgutil

from alembic import context
from sqlalchemy import engine_from_config, pool

logger = logging.getLogger("alembic.env")

# Make the app importable.
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import Base  # noqa: E402
import app  # noqa: E402,F401

# Import every module whose name starts with "models" or is a known table-owner
# so Base.metadata is fully populated for autogenerate.
import app.models  # noqa: E402,F401


def _import_all_model_modules() -> None:
    pkg = app
    for mod in pkgutil.iter_modules(pkg.__path__, prefix="app."):
        name = mod.name.rsplit(".", 1)[-1]
        if name.startswith("models") or name in ("models",):
            try:
                importlib.import_module(mod.name)
            except Exception as exc:  # noqa: BLE001
                logger.warning("skip model module %s: %s", mod.name, exc)
    # security models live in a subpackage
    for candidate in ("app.security.models",):
        try:
            importlib.import_module(candidate)
        except Exception as exc:  # noqa: BLE001
            logger.warning("skip %s: %s", candidate, exc)


_import_all_model_modules()

target_metadata = Base.metadata

config = context.config
config.set_main_option(
    "sqlalchemy.url",
    os.getenv("DATABASE_URL", "postgresql+psycopg://amw:amw_secret@postgres:5432/aimediawatch"),
)


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            render_as_batch=False,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
