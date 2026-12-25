from alembic import context

from backend.db.models import Base
from backend.db.session import create_database, load_environment

load_environment()

if context.is_offline_mode():
    import os

    context.configure(
        url=os.environ['DATABASE_URL'],
        target_metadata=Base.metadata,
        literal_binds=True,
        dialect_opts={'paramstyle': 'named'},
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    engine, _ = create_database(direct=True)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
