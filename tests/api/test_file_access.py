import datetime
import tempfile
import unittest
from email.utils import parsedate_to_datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from alembic import command
from alembic.config import Config as MigrationConfig
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text

from backend.app import create_app
from backend.config import Config
from backend.db.models import (
    AccessLog,
    Base,
    File,
    Images,
    Issue,
    Session,
    User,
)
from backend.services.accounts import SESSION_COOKIE, token_hash
from tests.helpers import isolate_config

UTC = datetime.UTC
NOW = datetime.datetime(2026, 12, 27, 16, 10, tzinfo=UTC)


class FileAccessTests(unittest.TestCase):
    def setUp(self):
        isolate_config(self)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.url = 'sqlite:///' + str(Path(directory.name) / 'files.sqlite')
        self.config = Config()
        self.config.oss.access_key_id = 'test-key'
        self.config.oss.access_key_secret = 'test-secret'
        self.config.oss.bucket_name = 'archive'
        self.config.oss.region = 'cn-hongkong'
        self.config.oss.pretty_endpoint = 'https://files.example.test'
        self.app = self.make_app()
        Base.metadata.create_all(self.app.state.engine)
        self.client = TestClient(self.app, client=('127.0.0.1', 50000))
        self.addCleanup(self.client.close)
        self.clock = self.enterContext(patch('backend.api.issues.utcnow'))
        self.sign_clock = self.enterContext(patch('oss2.auth.datetime'))
        self.set_time(NOW)

    def make_app(self):
        app = create_app(database_url=self.url)
        app.state.worker = SimpleNamespace(config=self.config)
        self.addCleanup(app.state.engine.dispose)
        return app

    def set_time(self, now):
        self.clock.return_value = now
        self.sign_clock.utcnow.return_value = now.replace(tzinfo=None)

    def issue(self, date, images=False):
        with self.app.state.sessions.begin() as db:
            issue = Issue(
                date=date, page_count=8, html_url='https://paper.test'
            )
            db.add(issue)
            db.flush()
            pdf = File(
                issue_id=issue.id,
                object_key=f'{date:%Y/%m/%d}/test paper.pdf',
                size_bytes=4096,
                storage_class='Archive',
            )
            db.add(pdf)
            db.flush()
            issue.pdf_file_id = pdf.id
            if images:
                image = File(
                    issue_id=issue.id,
                    object_key=f'{date:%Y/%m/%d}/images/01-frontpage.png',
                    size_bytes=1024,
                    storage_class='Standard',
                )
                db.add(image)
                db.flush()
                db.add(
                    Images(
                        issue_id=issue.id,
                        intro='导读',
                        content={},
                        frontpage_file_id=image.id,
                    )
                )
            return pdf.id

    def get(self, date, client=None, **kwargs):
        return (client or self.client).get(
            f'/api/issues/{date}/pdf', follow_redirects=False, **kwargs
        )

    def login(self):
        with self.app.state.sessions.begin() as db:
            user = User(email='reader@example.test', password_hash='unused')
            db.add(user)
            db.flush()
            db.add(
                Session(
                    user_id=user.id,
                    token_hash=token_hash('test-session'),
                    expires_at=NOW + datetime.timedelta(days=30),
                )
            )
        self.client.cookies.set(SESSION_COOKIE, 'test-session')

    def test_guest_beijing_date_boundary_and_old_pdf_login(self):
        # NOW is already December 28 in Beijing, but still December 27 UTC.
        for date, allowed in (
            (datetime.date(2026, 12, 28), True),
            (datetime.date(2026, 11, 29), True),
            (datetime.date(2026, 11, 28), False),
            (datetime.date(2026, 12, 29), False),
        ):
            self.issue(date)
            response = self.get(date)
            self.assertEqual(response.status_code, 302 if allowed else 401)
            detail = self.client.get(f'/api/issues/{date}').json()
            self.assertEqual(detail['public_pdf'], allowed)
        with self.app.state.sessions() as db:
            self.assertEqual(len(db.scalars(select(AccessLog)).all()), 2)
        self.login()
        self.assertEqual(self.get('2026-11-28').status_code, 302)
        with self.app.state.sessions() as db:
            log = db.scalars(select(AccessLog).order_by(AccessLog.id)).all()[-1]
            self.assertIsNotNone(log.user_id)

    def test_shared_url_survives_restart_and_get_range_requests(self):
        date = datetime.date(2026, 12, 27)
        file_id = self.issue(date)
        first = self.get(date)
        target = first.headers['location']
        params = parse_qs(urlsplit(target).query)
        self.assertEqual(first.headers['cache-control'], 'no-store')
        self.assertEqual(params['x-oss-expires'], ['604800'])
        self.assertEqual(params['x-oss-additional-headers'], ['host'])
        self.assertEqual(
            params['response-cache-control'], ['public, must-revalidate']
        )
        self.assertIn('test%20paper.pdf?', target)
        self.assertEqual(
            parsedate_to_datetime(params['response-expires'][0]),
            NOW + datetime.timedelta(days=7, minutes=-5),
        )
        self.login()
        self.assertEqual(self.get(date).headers['location'], target)
        self.set_time(NOW + datetime.timedelta(days=6))
        app = self.make_app()
        client = TestClient(app, client=('127.0.0.1', 50001))
        self.addCleanup(client.close)
        second = self.get(date, client, headers={'Range': 'bytes=0-1023'})
        self.assertEqual(second.headers['location'], target)
        with app.state.sessions() as db:
            file = db.get(File, file_id)
            self.assertEqual(file.signed_url, target)
            self.assertEqual(len(db.scalars(select(AccessLog)).all()), 3)

    def test_expiring_link_rotates_and_cached_link_does_not_bypass_access(self):
        date = datetime.date(2026, 11, 29)
        file_id = self.issue(date)
        first = self.get(date).headers['location']
        self.set_time(NOW + datetime.timedelta(days=1))
        self.assertEqual(self.get(date).status_code, 401)
        self.login()
        self.set_time(NOW + datetime.timedelta(days=6, hours=23, minutes=1))
        second = self.get(date).headers['location']
        self.assertNotEqual(first, second)
        with self.app.state.sessions() as db:
            file = db.get(File, file_id)
            self.assertEqual(file.signed_url, second)
            self.assertGreater(
                file.signed_url_expires_at.replace(tzinfo=UTC),
                NOW + datetime.timedelta(days=13),
            )

    def test_old_images_are_public_and_zip_has_no_route(self):
        date = datetime.date(2021, 7, 1)
        self.issue(date, images=True)
        self.assertEqual(self.get(date).status_code, 401)
        response = self.client.get(
            f'/api/issues/{date}/images/frontpage', follow_redirects=False
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn('/images/01-frontpage.png?', response.headers['location'])
        self.assertEqual(
            self.client.get(f'/api/issues/{date}/zip').status_code, 404
        )
        with self.app.state.sessions() as db:
            log = db.scalar(select(AccessLog))
            self.assertIsNone(log.user_id)
            self.assertEqual(log.storage_class, 'Standard')
        for endpoint in ('', '/images'):
            body = self.client.get(f'/api/issues/{date}{endpoint}').text
            self.assertNotIn('x-oss-signature', body)
            self.assertNotIn('signed_url', body)

    def test_head_uses_metadata_without_redirecting_to_get_signature(self):
        date = datetime.date(2026, 12, 27)
        file_id = self.issue(date)
        response = self.client.head(f'/api/issues/{date}/pdf')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['content-length'], '4096')
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertNotIn('location', response.headers)
        self.assertEqual(response.content, b'')
        with self.app.state.sessions() as db:
            self.assertIsNone(db.get(File, file_id).signed_url)
            self.assertEqual(db.scalar(select(AccessLog)).method, 'HEAD')
        old = datetime.date(2021, 7, 1)
        self.issue(old)
        self.assertEqual(
            self.client.head(f'/api/issues/{old}/pdf').status_code, 401
        )

    def test_domain_and_access_key_changes_invalidate_shared_url(self):
        date = datetime.date(2026, 12, 27)
        self.issue(date)
        first = self.get(date).headers['location']
        self.config.oss.pretty_endpoint = 'https://new-files.example.test'
        second = self.get(date).headers['location']
        self.assertNotEqual(first, second)
        self.assertEqual(urlsplit(second).hostname, 'new-files.example.test')
        self.config.oss.access_key_id = 'rotated-key'
        third = self.get(date).headers['location']
        self.assertNotEqual(second, third)
        self.assertTrue(
            parse_qs(urlsplit(third).query)['x-oss-credential'][0].startswith(
                'rotated-key/'
            )
        )
        self.config.oss.access_key_secret = ''
        self.assertEqual(self.get(date).status_code, 503)

    def test_file_replacement_clears_link_but_metadata_refresh_keeps_it(self):
        from backend.db.repository import Repository

        date = datetime.date(2026, 12, 27)
        file_id = self.issue(date)
        target = self.get(date).headers['location']
        repository = Repository(self.app.state.sessions)
        path = self.directory / 'paper.pdf'
        path.write_bytes(b'pdf')
        daily = SimpleNamespace(date=date)
        key = f'{date:%Y/%m/%d}/test paper.pdf'
        repository.file(daily, 'pdf', path, key, 'Archive')
        with self.app.state.sessions() as db:
            self.assertEqual(db.get(File, file_id).signed_url, target)
        repository.file(daily, 'pdf', path, key, 'Archive', replaced=True)
        with self.app.state.sessions() as db:
            file = db.get(File, file_id)
            self.assertIsNone(file.signed_url)
            self.assertIsNone(file.signed_url_expires_at)

    def test_incremental_migration_preserves_existing_file(self):
        url = 'sqlite:///' + str(self.directory / 'old.sqlite')
        from backend.db.session import create_database

        with patch.dict('os.environ', {'DATABASE_URL': url}):
            migration = MigrationConfig('alembic.ini')
            command.upgrade(migration, '3e91b0452e3a')
            engine, sessions = create_database(url)
            with engine.begin() as connection:
                connection.execute(
                    text(
                        'INSERT INTO issues (id, date, page_count, html_url) '
                        "VALUES (1, '2021-07-01', 8, 'https://paper.test')"
                    )
                )
                connection.execute(
                    text(
                        'INSERT INTO files '
                        '(id, issue_id, object_key, size_bytes, storage_class) '
                        "VALUES (1, 1, 'old.pdf', 4096, 'Archive')"
                    )
                )
            command.upgrade(migration, 'head')
            with sessions() as db:
                file = db.get(File, 1)
                self.assertEqual(file.object_key, 'old.pdf')
                self.assertEqual(file.size_bytes, 4096)
                self.assertIsNone(file.signed_url)
                self.assertIsNone(file.signed_url_expires_at)
            command.downgrade(migration, '3e91b0452e3a')
            self.assertNotIn(
                'signed_url',
                [
                    field['name']
                    for field in inspect(engine).get_columns('files')
                ],
            )
            with engine.connect() as connection:
                self.assertEqual(
                    connection.scalar(text('SELECT size_bytes FROM files')),
                    4096,
                )
            engine.dispose()

    def test_permanent_pdf_link_checks_access_and_logs_only_file_requests(self):
        recent = datetime.date(2026, 12, 27)
        old = datetime.date(2021, 7, 1)
        self.issue(recent)
        old_id = self.issue(old)
        response = self.client.get(
            f'/archive/{old}/pdf', follow_redirects=False
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.headers['location'], f'/login?next=/archive/{old}/pdf'
        )
        self.assertEqual(response.headers['cache-control'], 'no-store')
        with self.app.state.sessions() as db:
            self.assertEqual(len(db.scalars(select(AccessLog)).all()), 0)
            self.assertIsNone(db.get(File, old_id).signed_url)
        recent_response = self.client.get(
            f'/archive/{recent}/pdf', follow_redirects=False
        )
        self.assertEqual(recent_response.status_code, 302)
        self.assertTrue(
            recent_response.headers['location'].startswith(
                'https://files.example.test/'
            )
        )
        self.login()
        old_response = self.client.get(
            f'/archive/{old}/pdf', follow_redirects=False
        )
        self.assertEqual(old_response.status_code, 302)
        self.assertTrue(
            old_response.headers['location'].startswith(
                'https://files.example.test/'
            )
        )
        with self.app.state.sessions() as db:
            logs = db.scalars(select(AccessLog).order_by(AccessLog.id)).all()
            self.assertEqual(len(logs), 2)
            self.assertIsNone(logs[0].user_id)
            self.assertIsNotNone(logs[1].user_id)
        # The API continues returning 401 rather than an HTML login redirect.
        self.client.cookies.clear()
        self.assertEqual(self.get(old).status_code, 401)
        self.assertEqual(
            self.client.get('/archive/2020-01-01/pdf').status_code, 404
        )
