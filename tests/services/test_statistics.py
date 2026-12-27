import datetime
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app import create_app
from backend.db.models import (
    AccessLog,
    Base,
    File,
    Issue,
    Publication,
    Run,
    RunStep,
    User,
)
from backend.services.accounts import passwords
from backend.services.statistics import GIB, report
from tests.helpers import isolate_config

UTC = datetime.UTC
NOW = datetime.datetime(2026, 12, 28, 4, tzinfo=UTC)


class StatisticsTests(unittest.TestCase):
    def setUp(self):
        isolate_config(self)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = create_app(
            database_url='sqlite:///'
            + str(Path(directory.name) / 'test.sqlite'),
            public_url='http://localhost:5173',
        )
        Base.metadata.create_all(self.app.state.engine)
        self.sessions = self.app.state.sessions
        self.addCleanup(self.app.state.engine.dispose)
        self.client = TestClient(self.app)
        self.client.headers['x-archive-request'] = '1'
        self.addCleanup(self.client.close)
        self.clock = self.enterContext(
            patch('backend.services.statistics.utcnow', return_value=NOW)
        )
        with self.sessions.begin() as db:
            user = User(
                email='stats@example.com',
                nickname='统计管理员',
                is_admin=True,
                email_verified_at=NOW,
                email_subscribed=True,
                password_hash=passwords.hash('statistics-test-password'),
            )
            db.add(user)
            db.flush()
            self.user_id = user.id

    def issue(self, date, size, storage_class):
        with self.sessions.begin() as db:
            issue = Issue(
                date=datetime.date.fromisoformat(date),
                page_count=1,
                html_url='https://example.test/' + date,
            )
            db.add(issue)
            db.flush()
            pdf = File(
                issue_id=issue.id,
                object_key=date + '.pdf',
                size_bytes=int(size * GIB),
                storage_class=storage_class,
            )
            zip_file = File(
                issue_id=issue.id,
                object_key=date + '.zip',
                size_bytes=int(size * GIB),
                storage_class=storage_class,
            )
            db.add_all([pdf, zip_file])
            db.flush()
            issue.pdf_file_id = pdf.id
            issue.zip_file_id = zip_file.id
            return issue.id, pdf.id

    def stats(self, **options):
        with self.sessions() as db:
            return report(db, **options)

    def login(self):
        self.assertEqual(
            self.client.post(
                '/api/auth/login',
                json={
                    'email': 'stats@example.com',
                    'password': 'statistics-test-password',
                },
            ).status_code,
            200,
        )

    def test_storage_curve_uses_issue_date_and_zero_fills_gaps(self):
        self.issue('2026-12-25', 0.5, 'Standard')
        self.issue('2026-12-27', 1, 'Archive')
        self.issue('2026-12-28', 0.5, 'IA')
        result = self.stats(days=3)
        self.assertEqual(result['capacity_bytes'], 4 * GIB)
        self.assertEqual(
            [r['capacity_bytes'] for r in result['storage_trend']],
            [GIB, 3 * GIB, 4 * GIB],
        )
        self.assertEqual(
            [r['added_bytes'] for r in result['storage_trend']],
            [0, 2 * GIB, GIB],
        )
        self.assertEqual(result['period_issues'], 2)
        self.assertEqual(result['growth_samples'], 2)
        self.assertEqual(result['daily_growth_bytes'], 1.5 * GIB)
        self.assertEqual(result['cost_estimate']['standard_package_gb'], 0)
        self.assertAlmostEqual(
            result['cost_estimate']['capacity_per_month'], 0.268
        )
        self.assertEqual(
            result['cost_estimate']['capacity_with_package_per_month'], 0.268
        )

    def test_allowances_are_explicit_and_package_cost_is_separate(self):
        self.issue('2026-12-27', 25, 'Standard')
        self.issue('2026-12-28', 5, 'Archive')
        result = self.stats(
            package_gb=40, package_yearly_price=9, free_standard_gb=5
        )
        costs = result['cost_estimate']
        self.assertAlmostEqual(costs['capacity_per_month'], 6.43)
        self.assertAlmostEqual(costs['capacity_with_package_per_month'], 1.74)
        self.assertEqual(costs['package_purchase_per_month'], 0.75)
        self.assertEqual(costs['package_covered_gib'], 40)
        self.assertEqual(costs['package_unused_gib'], 0)
        self.login()
        self.assertEqual(
            self.client.get('/api/admin/analytics?package_gb=-1').status_code,
            422,
        )

    def test_access_counts_use_beijing_days_and_historical_storage_class(self):
        _, file_id = self.issue('2026-12-27', 1, 'Archive')
        with self.sessions.begin() as db:
            for stamp, method, storage_class, ip in (
                ('2026-12-26T15:59:59', 'GET', 'Archive', '192.0.2.1'),
                ('2026-12-26T16:00:00', 'GET', 'IA', '192.0.2.2'),
                ('2026-12-27T15:00:00', 'HEAD', 'Archive', '192.0.2.3'),
                ('2026-12-27T16:00:00', 'GET', 'Archive', '192.0.2.4'),
            ):
                db.add(
                    AccessLog(
                        file_id=file_id,
                        accessed_at=datetime.datetime.fromisoformat(stamp),
                        user_id=self.user_id,
                        method=method,
                        storage_class=storage_class,
                        ip_address=ip,
                        user_agent='Chrome/159',
                    )
                )
        self.clock.return_value = datetime.datetime(
            2026, 12, 27, 15, tzinfo=UTC
        )
        result = self.stats(days=1)
        self.assertEqual(result['requests'], 2)
        self.assertEqual(result['file_views'], 1)
        self.assertEqual(result['head_requests'], 1)
        self.assertEqual(result['unique_ips'], 1)
        self.assertEqual(result['get_bytes_estimate'], GIB)
        self.assertEqual(result['popular'][0]['requests'], 1)
        self.assertEqual(result['cost_estimate']['retrieval_in_period'], 0.0325)
        self.assertEqual(result['cost_estimate']['outbound_in_period'], 0.75)

    def test_execution_excludes_missing_times_and_delivery_does_not_invent_events(
        self,
    ):
        issue_id, _ = self.issue('2026-12-28', 0.5, 'Standard')
        with self.sessions.begin() as db:
            run = Run(
                date=NOW.date(),
                trigger_type='scheduled',
                status='completed',
                attempts=2,
                max_attempts=3,
                created_at=NOW,
                started_at=NOW - datetime.timedelta(seconds=120),
                finished_at=NOW - datetime.timedelta(seconds=60),
            )
            db.add(run)
            db.flush()
            db.add(
                Run(
                    date=NOW.date(),
                    trigger_type='manual',
                    status='completed',
                    attempts=1,
                    max_attempts=1,
                    created_at=NOW,
                )
            )
            db.add(
                RunStep(
                    run_id=run.id,
                    name='download',
                    status='completed',
                    started_at=NOW - datetime.timedelta(seconds=100),
                    finished_at=NOW - datetime.timedelta(seconds=90),
                )
            )
            db.add(
                Publication(
                    issue_id=issue_id,
                    channel='email',
                    status='sent',
                    sent_at=None,
                    results={
                        'recipients': {
                            str(self.user_id): {'status': 'sent'},
                        }
                    },
                )
            )
        result = self.stats(days=1)
        self.assertEqual(result['execution']['samples'], 1)
        self.assertEqual(result['execution']['average_seconds'], 60)
        self.assertEqual(result['execution']['p95_seconds'], 60)
        self.assertEqual(result['execution']['retried'], 1)
        self.assertEqual(result['execution']['steps'][0]['average_seconds'], 10)
        self.assertEqual(result['email_recipients'], {'sent': 1})
        channels = {row['channel']: row for row in result['delivery']}
        self.assertIsNone(channels['email']['last_sent_at'])
        self.assertEqual(channels['x']['failed'], 0)
        self.assertIsNone(channels['x']['success_rate'])

    def test_access_log_filters_count_and_page_the_same_records(self):
        _, file_id = self.issue('2026-12-27', 1, 'Archive')
        with self.sessions.begin() as db:
            for minute in range(10):
                db.add(
                    AccessLog(
                        file_id=file_id,
                        user_id=self.user_id,
                        accessed_at=datetime.datetime(2026, 12, 26, 16, minute),
                        storage_class='Archive',
                        ip_address='2001:db8::1',
                        method='GET',
                    )
                )
            db.add(
                AccessLog(
                    file_id=file_id,
                    accessed_at=datetime.datetime(2026, 12, 26, 15),
                    storage_class='IA',
                    ip_address='192.0.2.5',
                    method='HEAD',
                )
            )
        self.login()
        path = (
            '/api/admin/access-logs?start=2026-12-27&end=2026-12-27'
            '&issue_date=2026-12-27&method=GET&storage_class=Archive'
            '&search=stats%40example.com&limit=8'
        )
        first = self.client.get(path).json()
        second = self.client.get(path + '&offset=8').json()
        self.assertEqual(first['total'], 10)
        self.assertEqual(len(first['items']), 8)
        self.assertEqual(len(second['items']), 2)
        self.assertFalse(
            {r['id'] for r in first['items']}
            & {r['id'] for r in second['items']}
        )
        filtered = self.client.get(
            '/api/admin/access-logs?search=2001:db8::1'
        ).json()
        self.assertEqual(filtered['total'], 10)
        self.assertEqual(
            self.client.get(
                '/api/admin/access-logs?start=2026-12-28&end=2026-12-27'
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.get('/api/admin/access-logs?search=%25').json()[
                'total'
            ],
            0,
        )
