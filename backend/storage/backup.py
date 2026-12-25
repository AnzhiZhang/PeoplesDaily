import os
import shutil
import subprocess
from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.engine import make_url

from backend.db.session import create_database, load_environment


def environment():
    load_environment()
    url = make_url(os.environ['DATABASE_URL'])
    if not url.drivername.startswith('postgres'):
        raise ValueError('Database backup requires PostgreSQL')
    if url.host and url.host.endswith('.neon.tech'):
        url = url.set(host=url.host.replace('-pooler.', '.'))
    return {
        **os.environ,
        'PGHOST': url.host,
        'PGPORT': str(url.port or 5432),
        'PGUSER': url.username,
        'PGPASSWORD': url.password or '',
        'PGDATABASE': url.database,
        'PGSSLMODE': url.query.get('sslmode', 'require'),
        'PGCHANNELBINDING': url.query.get('channel_binding', 'prefer'),
    }


def executable(name):
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f'Install a PostgreSQL client with {name} first')
    return path


def backup_database(path):
    command = executable('pg_dump')
    credentials = environment()
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise ValueError('Backup destination already exists')
    temporary = target.with_suffix(target.suffix + '.tmp')
    temporary.touch(mode=0o600, exist_ok=False)
    try:
        subprocess.run(
            [
                command,
                '--format=custom',
                '--schema=public',
                '--no-owner',
                '--file',
                str(temporary),
            ],
            env=credentials,
            check=True,
            capture_output=True,
            timeout=3600,
        )
        temporary.replace(target)
    except subprocess.CalledProcessError:
        raise RuntimeError(
            'pg_dump failed; check connectivity and client version'
        ) from None
    finally:
        temporary.unlink(missing_ok=True)


def restore_database(path):
    command = executable('pg_restore')
    credentials = environment()
    source = Path(path)
    if not source.is_file():
        raise ValueError('Backup file does not exist')
    engine, _ = create_database(direct=True)
    try:
        if inspect(engine).get_table_names():
            raise ValueError('Restore requires an empty destination database')
        subprocess.run(
            [
                command,
                '--dbname',
                credentials['PGDATABASE'],
                '--no-owner',
                '--no-acl',
                '--single-transaction',
                '--exit-on-error',
                '--clean',
                '--if-exists',
                str(source),
            ],
            env=credentials,
            check=True,
            capture_output=True,
            timeout=3600,
        )
    except subprocess.CalledProcessError:
        raise RuntimeError(
            'pg_restore failed; destination transaction rolled back'
        ) from None
    finally:
        engine.dispose()
