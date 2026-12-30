import argparse
import datetime
from getpass import getpass

import uvicorn
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select

from backend.config import Config
from backend.db.models import Run, User
from backend.db.session import create_database, utcnow
from backend.services.accounts import passwords
from backend.tasks.scheduler import create_run, task_steps
from backend.tasks.worker import Worker


def main():
    parser = argparse.ArgumentParser(description="People's Daily archive")
    commands = parser.add_subparsers(dest='command', required=True)
    serve = commands.add_parser('serve')
    serve.add_argument('--host', default='127.0.0.1')
    serve.add_argument('--port', default=8000, type=int)
    run = commands.add_parser('run')
    run.add_argument('date', type=datetime.date.fromisoformat)
    run.add_argument(
        '--publish', choices=['email', 'telegram', 'x'], nargs='*', default=[]
    )
    run.add_argument('--steps', choices=['digest', 'images', 'oss'], nargs='*')
    run.add_argument('--replace', action='store_true')
    run.add_argument('--confirm', action='store_true')
    create = commands.add_parser('create-user')
    create.add_argument('email')
    create.add_argument('--admin', action='store_true')
    create.add_argument('--subscribe', action='store_true')
    backup = commands.add_parser('backup')
    backup.add_argument('path')
    restore = commands.add_parser('restore')
    restore.add_argument('path')
    restore.add_argument('--confirm', action='store_true')
    args = parser.parse_args()
    if args.command == 'serve':
        uvicorn.run(
            'backend.app:create_app',
            factory=True,
            host=args.host,
            port=args.port,
            workers=1,
        )
        return
    if args.command == 'create-user':
        create_user(args, parser)
        return
    if args.command == 'backup':
        from backend.storage.backup import backup_database

        backup_database(args.path)
        print('Backup created')
        return
    if args.command == 'restore':
        if not args.confirm:
            parser.error('restore requires --confirm and an empty database')
        from backend.storage.backup import restore_database

        restore_database(args.path)
        print('Backup restored')
        return
    if args.replace and not args.confirm:
        parser.error('--replace requires --confirm')
    engine, sessions = create_database()
    config = Config.load()
    config.cron_enabled = False
    try:
        task_steps(config, {'steps': args.steps})
    except ValueError as error:
        parser.error(str(error))
    worker = Worker(engine, sessions, config=config)
    try:
        worker.start(background=False)
        identifier = create_run(
            sessions,
            args.date,
            mode='replace' if args.replace else 'missing',
            options={'publish': args.publish, 'steps': args.steps},
            max_attempts=1,
        )
        print(f'Run {identifier} queued')
        worker.tick(identifier)
        with sessions() as db:
            record = db.get(Run, identifier)
            print(f'Run {identifier}: {record.status}')
            if record.error:
                print(record.error)
            if record.status != 'completed':
                raise SystemExit(1)
        worker.cleanup_finished_tasks()
    finally:
        worker.close()
        engine.dispose()


def create_user(args, parser):
    try:
        email = str(TypeAdapter(EmailStr).validate_python(args.email)).lower()
    except ValidationError:
        parser.error('Invalid email')
    password = getpass('Password (at least 15 characters): ')
    if not 15 <= len(password) <= 256:
        parser.error('Password must contain 15 to 256 characters')
    if password != getpass('Confirm password: '):
        parser.error('Passwords do not match')
    engine, sessions = create_database()
    try:
        with sessions.begin() as database:
            if database.scalar(select(User.id).where(User.email == email)):
                parser.error('Account already exists')
            database.add(
                User(
                    email=email,
                    email_verified_at=utcnow(),
                    password_hash=passwords.hash(password),
                    is_admin=args.admin,
                    email_subscribed=args.subscribe,
                )
            )
        print('Account created')
    finally:
        engine.dispose()


if __name__ == '__main__':
    main()
