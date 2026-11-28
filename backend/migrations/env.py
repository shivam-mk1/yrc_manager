from alembic import context
from sqlalchemy import create_engine, pool

from yrc.core.config import Settings


def run_migrations_online():
    supplied = context.config.attributes.get("connection")
    if supplied is not None:
        context.configure(connection=supplied, transactional_ddl=True)
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = create_engine(Settings().database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, transactional_ddl=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    raise RuntimeError("Use a PostgreSQL connection: baseline includes multi-statement SQL")
else:
    run_migrations_online()
