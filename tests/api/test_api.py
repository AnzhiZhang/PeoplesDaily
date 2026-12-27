import datetime
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from backend.app import create_app
from backend.config import Config as BusinessConfig
from backend.db.models import (
    AccessLog,
    Base,
    EmailToken,
    File,
    Issue,
    Session,
    User,
)
from backend.db.session import create_database, load_environment
from backend.services.accounts import passwords, token_hash
from tests.helpers import isolate_config


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        isolate_config(self)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        url = 'sqlite:///' + str(Path(self.directory.name) / 'archive.sqlite')
        self.app = create_app(
            database_url=url,
            cdn_url='https://cdn.example.test',
        )
        Base.metadata.create_all(self.app.state.engine)
        self.client = TestClient(self.app, client=('127.0.0.1', 50000))
        self.client.headers['x-archive-request'] = '1'
        config = BusinessConfig()
        config.oss.access_key_id = 'test-access-key'
        config.oss.access_key_secret = 'test-access-secret'
        config.oss.bucket_name = 'archive'
        config.oss.region = 'cn-hongkong'
        config.email.smtp_server = 'smtp.example.com'
        config.email.sender = 'archive@example.com'
        self.app.state.worker = SimpleNamespace(config=config)
        notification = patch('backend.api.accounts.notify')
        self.mailbox = notification.start()
        self.addCleanup(notification.stop)
        self.addCleanup(self.client.close)
        self.addCleanup(self.app.state.engine.dispose)
        with self.app.state.sessions.begin() as db:
            db.add(
                User(
                    email='reader@example.test',
                    email_verified_at=datetime.datetime.now(datetime.UTC),
                    password_hash=passwords.hash('correct-password-for-tests'),
                )
            )

    def login(self):
        result = self.client.post(
            '/api/auth/login',
            json={
                'email': 'reader@example.test',
                'password': 'correct-password-for-tests',
            },
        )
        self.assertEqual(result.status_code, 200)
        self.assertNotIn('password_hash', result.json())

    def test_login_profile_and_password_revokes_old_cookie(self):
        self.assertEqual(self.client.get('/api/me').status_code, 401)
        self.login()
        old_cookie = self.client.cookies.get('archive_session')
        result = self.client.patch(
            '/api/me',
            json={
                'nickname': '读报人',
                'email_subscribed': True,
            },
        )
        self.assertEqual(result.json()['nickname'], '读报人')
        self.assertTrue(self.client.get('/api/me').json()['email_subscribed'])
        result = self.client.post(
            '/api/me/password',
            json={
                'current_password': 'correct-password-for-tests',
                'new_password': 'a-new-password-for-testing',
            },
        )
        self.assertEqual(result.status_code, 200)
        self.client.cookies.set('archive_session', old_cookie)
        self.assertEqual(self.client.get('/api/me').status_code, 401)

    def test_unsubscribe_requires_login_and_only_changes_own_subscription(self):
        with self.app.state.sessions.begin() as db:
            user = db.scalar(select(User))
            user.nickname = '读报人'
            user.email_subscribed = True
            db.add(
                User(
                    email='another@example.test',
                    email_subscribed=True,
                    password_hash=user.password_hash,
                )
            )
        self.assertEqual(
            self.client.post('/api/me/unsubscribe').status_code, 401
        )
        self.login()
        self.assertEqual(
            self.client.get('/api/me/unsubscribe').status_code, 404
        )
        self.assertTrue(self.client.get('/api/me').json()['email_subscribed'])
        for _ in range(2):
            response = self.client.post('/api/me/unsubscribe')
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.json()['email_subscribed'])
            self.assertEqual(response.json()['nickname'], '读报人')
        with self.app.state.sessions() as db:
            user = db.scalar(
                select(User).where(User.email == 'reader@example.test')
            )
            self.assertFalse(user.email_subscribed)
            self.assertTrue(user.is_active)
            self.assertIsNotNone(user.email_verified_at)
            other = db.scalar(
                select(User).where(User.email == 'another@example.test')
            )
            self.assertTrue(other.email_subscribed)

    def test_registration_validates_credentials_and_creates_regular_user(self):
        values = {
            'email': 'NewReader@EXAMPLE.com',
            'password': 'a-registration-password',
            'is_admin': True,
            'email_subscribed': True,
        }
        response = self.client.post('/api/auth/register', json=values)
        self.assertEqual(response.status_code, 201)
        self.assertNotIn('password_hash', response.json())
        with self.app.state.sessions() as db:
            user = db.scalar(
                select(User).where(User.email == 'newreader@example.com')
            )
            self.assertFalse(user.is_admin)
            self.assertFalse(user.email_subscribed)
            self.assertNotEqual(user.password_hash, values['password'])
        duplicate = self.client.post('/api/auth/register', json=values)
        self.assertEqual(duplicate.status_code, 409)
        for invalid in (
            {**values, 'email': 'invalid-email'},
            {**values, 'password': 'too-short'},
        ):
            self.assertEqual(
                self.client.post(
                    '/api/auth/register', json=invalid
                ).status_code,
                422,
            )
        response = self.client.post('/api/auth/login', json=values)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['email'], 'newreader@example.com')

    def test_database_sessions_are_hashed_and_logout_revokes_one_session(self):
        self.login()
        first = self.client.cookies.get('archive_session')
        self.login()
        second = self.client.cookies.get('archive_session')
        self.assertNotEqual(first, second)
        with self.app.state.sessions() as db:
            records = db.scalars(select(Session)).all()
            self.assertEqual(len(records), 2)
            self.assertEqual(
                {row.token_hash for row in records},
                {token_hash(first), token_hash(second)},
            )
            self.assertTrue(
                all(row.token_hash not in (first, second) for row in records)
            )
        self.client.post('/api/auth/logout')
        self.client.cookies.set('archive_session', second)
        self.assertEqual(self.client.get('/api/me').status_code, 401)
        self.client.cookies.set('archive_session', first)
        self.assertEqual(self.client.get('/api/me').status_code, 200)
        restarted = create_app(
            database_url=self.app.state.engine.url.render_as_string()
        )
        self.addCleanup(restarted.state.engine.dispose)
        client = TestClient(restarted)
        self.addCleanup(client.close)
        client.cookies.set('archive_session', first)
        self.assertEqual(client.get('/api/me').status_code, 200)
        with self.app.state.sessions.begin() as db:
            db.execute(
                update(Session).values(
                    expires_at=datetime.datetime.now(datetime.UTC)
                    - datetime.timedelta(seconds=1)
                )
            )
        self.assertEqual(client.get('/api/me').status_code, 401)

    def signup(self):
        response = self.client.post(
            '/api/auth/register',
            json={
                'email': 'new-reader@example.com',
                'password': 'new-reader-test-password',
            },
        )
        self.assertEqual(response.status_code, 201)
        return self.mailbox.call_args.args[-1].split('token=')[1]

    def test_verification_is_single_use_and_required_for_subscription(
        self,
    ):
        token = self.signup()
        with self.app.state.sessions() as db:
            record = db.scalar(select(EmailToken))
            self.assertEqual(record.purpose, 'verify')
            self.assertEqual(record.token_hash, token_hash(token))
            self.assertNotEqual(record.token_hash, token)
            self.assertIsNone(record.used_at)
        self.client.post(
            '/api/auth/login',
            json={
                'email': 'new-reader@example.com',
                'password': 'new-reader-test-password',
            },
        )
        self.assertFalse(self.client.get('/api/me').json()['email_verified'])
        self.assertEqual(
            self.client.patch(
                '/api/me', json={'email_subscribed': True}
            ).status_code,
            403,
        )
        response = self.client.post(
            '/api/auth/verify-email', json={'token': token}
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['email_verified'])
        self.assertEqual(
            self.client.post(
                '/api/auth/verify-email', json={'token': token}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.patch(
                '/api/me', json={'email_subscribed': True}
            ).status_code,
            200,
        )
        with self.app.state.sessions() as db:
            self.assertIsNotNone(db.scalar(select(EmailToken)).used_at)

    def test_resend_revokes_old_link_and_tokens_cannot_cross_purposes(self):
        first = self.signup()
        response = self.client.post(
            '/api/auth/resend-verification',
            json={'email': 'new-reader@example.com'},
        )
        self.assertEqual(response.status_code, 200)
        second = self.mailbox.call_args.args[-1].split('token=')[1]
        self.assertNotEqual(first, second)
        self.assertEqual(
            self.client.post(
                '/api/auth/verify-email', json={'token': first}
            ).status_code,
            400,
        )
        response = self.client.post(
            '/api/auth/password-reset/confirm',
            json={
                'token': second,
                'new_password': 'another-reader-test-password',
            },
        )
        self.assertEqual(response.status_code, 400)
        with self.app.state.sessions.begin() as db:
            db.execute(
                update(EmailToken)
                .where(EmailToken.token_hash == token_hash(second))
                .values(
                    expires_at=datetime.datetime.now(datetime.UTC)
                    - datetime.timedelta(seconds=1)
                )
            )
        self.assertEqual(
            self.client.post(
                '/api/auth/verify-email', json={'token': second}
            ).status_code,
            400,
        )
        self.mailbox.reset_mock()
        self.assertEqual(
            self.client.post(
                '/api/auth/resend-verification',
                json={'email': 'missing@example.com'},
            ).status_code,
            200,
        )
        self.mailbox.assert_not_called()

    def test_cookie_actions_require_csrf_header(self):
        self.client.headers.pop('x-archive-request')
        self.assertEqual(self.client.post('/api/auth/logout').status_code, 403)

    def test_missing_credentials_and_wrong_password_have_same_error(self):
        responses = [
            self.client.post(
                '/api/auth/login',
                json={
                    'email': email,
                    'password': 'wrong',
                },
            )
            for email in ('reader@example.test', 'missing@example.test')
        ]
        self.assertEqual([r.status_code for r in responses], [401, 401])
        self.assertEqual(responses[0].json(), responses[1].json())

    def test_historical_issue_without_images_and_logged_redirect(self):
        with self.app.state.sessions.begin() as db:
            issue = Issue(
                date=datetime.date(2021, 7, 1),
                page_count=20,
                html_url='https://paper.example.test/2021-07-01',
            )
            db.add(issue)
            db.flush()
            file = File(
                issue_id=issue.id,
                object_key='2021/07/01/paper.pdf',
                size_bytes=4096,
                storage_class='IA',
            )
            db.add(file)
            db.flush()
            issue.pdf_file_id = file.id
        self.assertEqual(self.client.get('/api/issues').json()['total'], 1)
        detail = self.client.get('/api/issues/2021-07-01').json()
        self.assertIsNone(detail['digest'])
        self.assertEqual(
            self.client.get('/api/issues/2021-07-01/images').json(), []
        )
        self.assertEqual(
            self.client.get('/api/issues/2021-07-01/pdf').status_code, 401
        )
        self.login()
        result = self.client.get(
            '/api/issues/2021-07-01/pdf', follow_redirects=False
        )
        self.assertEqual(result.status_code, 302)
        self.assertEqual(result.headers['cache-control'], 'no-store')
        self.assertTrue(
            result.headers['location'].startswith(
                'https://cdn.example.test/2021/07/01/paper.pdf?'
            )
        )
        self.assertIn('x-oss-expires=604800', result.headers['location'])
        with self.app.state.sessions() as db:
            log = db.scalar(select(AccessLog))
            self.assertEqual(log.storage_class, 'IA')
            self.assertIsNotNone(log.user_id)
        self.assertEqual(
            self.client.get('/api/issues/2021-07-01/zip').status_code, 404
        )

    def test_env_file_supplies_defaults_without_overriding_process(self):
        path = Path(self.directory.name) / '.env'
        path.write_text(
            'DATABASE_URL=sqlite:///:memory:\n'
            'SITE_ORIGIN=http://localhost:8000\n'
        )
        with patch.dict(
            os.environ,
            {
                'SITE_ORIGIN': 'https://archive.example.test',
            },
            clear=True,
        ):
            load_environment(path)
            self.assertEqual(os.environ['DATABASE_URL'], 'sqlite:///:memory:')
            self.assertEqual(
                os.environ['SITE_ORIGIN'], 'https://archive.example.test'
            )
            engine, _ = create_database()
            self.assertEqual(engine.url.database, ':memory:')
            engine.dispose()

    def test_initial_migration_upgrade_and_downgrade(self):
        url = 'sqlite:///' + str(Path(self.directory.name) / 'migration.sqlite')
        with patch.dict(os.environ, {'DATABASE_URL': url}):
            command.upgrade(Config('alembic.ini'), 'head')
            engine, _ = create_database(url)
            inspector = inspect(engine)
            self.assertEqual(len(inspector.get_table_names()), 14)
            for name, table in Base.metadata.tables.items():
                columns = [
                    column['name'] for column in inspector.get_columns(name)
                ]
                expected = list(table.columns.keys())
                if name == 'files':
                    for field in ('signed_url', 'signed_url_expires_at'):
                        expected.remove(field)
                        expected.append(field)
                self.assertEqual(columns, expected)
                self.assertEqual(columns[0], 'id')
                timestamps = [
                    field for field in columns
                    if field not in ('signed_url', 'signed_url_expires_at')
                ]
                if 'updated_at' in columns:
                    self.assertEqual(
                        timestamps[-2:], ['created_at', 'updated_at']
                    )
                elif 'created_at' in columns:
                    self.assertEqual(columns[-1], 'created_at')
            engine.dispose()
            command.downgrade(Config('alembic.ini'), 'base')
            engine, _ = create_database(url)
            self.assertEqual(
                inspect(engine).get_table_names(), ['alembic_version']
            )
            engine.dispose()
        sql = str(
            CreateTable(Base.metadata.tables['digests']).compile(
                dialect=postgresql.dialect()
            )
        )
        self.assertIn('JSONB', sql)
