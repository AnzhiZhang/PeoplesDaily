import datetime
import os
import sys

from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.config import load_environment


def create_database(url: str | None = None, direct: bool = False):
    load_environment()
    url = url or os.environ.get('DATABASE_URL')
    if not url:
        raise ValueError('DATABASE_URL is required')
    if url.startswith('postgres://'):
        url = url.replace('postgres://', 'postgresql+psycopg://', 1)
    elif url.startswith('postgresql://'):
        url = url.replace('postgresql://', 'postgresql+psycopg://', 1)
    if direct:
        parsed = make_url(url)
        if parsed.host and parsed.host.endswith('.neon.tech'):
            parsed = parsed.set(host=parsed.host.replace('-pooler.', '.'))
            url = parsed.render_as_string(hide_password=False)
    options = {'pool_pre_ping': True}
    parsed = make_url(url)
    if parsed.get_backend_name() == 'postgresql':
        defaults = {
            'connect_timeout': 10,
            'keepalives': 1,
            'keepalives_idle': 30,
            'keepalives_interval': 10,
            'keepalives_count': 3,
            'application_name': 'peoplesdaily',
        }
        if sys.platform.startswith('linux'):
            defaults['tcp_user_timeout'] = 60000
        options['connect_args'] = {
            name: value
            for name, value in defaults.items()
            if name not in parsed.query
        }
    if url.startswith('sqlite'):
        options['connect_args'] = {'check_same_thread': False}
        if ':memory:' in url:
            options['poolclass'] = StaticPool
    engine = create_engine(url, **options)
    if engine.dialect.name == 'sqlite':

        @event.listens_for(engine, 'connect')
        def enable_foreign_keys(connection, record):
            connection.execute('PRAGMA foreign_keys=ON')

    return engine, sessionmaker(engine, expire_on_commit=False)


def utcnow():
    return datetime.datetime.now(datetime.UTC)
