
from logging.config import fileConfig

from alembic import context
from app.database import engine
from app.dbmodel import models  # noqa: F401
from app.dbmodel.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Connect SQLAlchemy models metadata to Alembic
target_metadata = Base.metadata

# Get database URL from app engine
config.set_main_option(
    "sqlalchemy.url",
    str(engine.url).replace("%", "%%")
)


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")

    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
