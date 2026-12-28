import datetime
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from backend.config import Config
from backend.db.models import Base, Run
from backend.tasks.scheduler import BEIJING, create_run
from backend.tasks.worker import Worker


class ScheduledEnqueueTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)
        self.worker = Worker(
            self.engine, self.sessions, config=Config(cron_enabled=True)
        )
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.signal = Path(directory.name) / 'queue'
        self.enterContext(
            patch(
                'backend.tasks.scheduler.queue_signal',
                return_value=self.signal,
            )
        )
        self.now = datetime.datetime(2026, 12, 29, 6, tzinfo=BEIJING)
        self.clock = self.enterContext(
            patch(
                'backend.tasks.worker.datetime.datetime',
                wraps=datetime.datetime,
            )
        )
        self.utc = self.enterContext(patch('backend.tasks.worker.utcnow'))
        self.advance()

    def advance(self, seconds=0):
        self.now += datetime.timedelta(seconds=seconds)
        self.clock.now.return_value = self.now
        self.utc.return_value = self.now.astimezone(datetime.UTC)

    def count(self):
        with self.sessions() as db:
            return db.scalar(select(func.count()).select_from(Run))

    def test_failure_retries_at_deadline_then_stops_idle_queries(self):
        calls = []

        def enqueue(*args, **kwargs):
            calls.append(True)
            if len(calls) == 1:
                raise OperationalError('connect', {}, OSError('offline'))
            return create_run(*args, **kwargs)

        with patch('backend.tasks.worker.create_run', side_effect=enqueue):
            with self.assertLogs('backend.tasks.worker', level='WARNING'):
                self.worker.heartbeat()
            self.assertEqual(self.count(), 0)
            self.advance(30)
            self.worker.heartbeat()
            self.assertEqual(len(calls), 1)
            self.advance(30)
            self.worker.heartbeat()
            self.assertEqual(len(calls), 2)
        self.assertEqual(self.count(), 1)
        self.assertTrue(self.signal.exists())
        self.assertIsNone(self.worker.pending_schedule_date)
        with patch.object(self.engine, 'connect') as connect:
            for _ in range(10):
                self.advance(15)
                self.worker.heartbeat()
        connect.assert_not_called()
        with self.sessions() as db:
            run = db.scalar(select(Run))
            self.assertEqual(run.trigger_type, 'scheduled')
            self.assertEqual(run.options['publish'], ['email', 'telegram', 'x'])

    def test_enqueue_retry_backs_off_without_queries_between_attempts(self):
        with patch(
            'backend.tasks.worker.create_run', side_effect=OSError
        ) as create:
            for delay in (60, 120, 300, 600, 600):
                with self.assertLogs('backend.tasks.worker', level='WARNING'):
                    self.worker.enqueue_today()
                self.assertEqual(
                    self.worker.enqueue_retry_at,
                    self.utc.return_value + datetime.timedelta(seconds=delay),
                )
                count = create.call_count
                self.advance(delay - 1)
                self.worker.enqueue_today()
                self.assertEqual(create.call_count, count)
                self.advance(1)
        self.worker.enqueue_today()
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.worker.enqueue_failures, 0)

    def test_commit_ack_loss_does_not_create_a_second_task(self):
        def uncertain(*args, **kwargs):
            identifier = create_run(*args, **kwargs)
            with self.sessions.begin() as db:
                db.get(Run, identifier).status = 'completed'
            raise OperationalError('commit', {}, OSError('network lost'))

        with patch('backend.tasks.worker.create_run', side_effect=uncertain):
            with self.assertLogs('backend.tasks.worker', level='WARNING'):
                self.worker.enqueue_today()
        self.advance(60)
        self.worker.enqueue_today()
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.worker.scheduled_date, self.now.date())

    def test_daily_create_is_idempotent_for_every_existing_status(self):
        identifier = create_run(self.sessions, self.now.date(), 'scheduled')
        for status in (
            'queued',
            'running',
            'retry_wait',
            'completed',
            'failed',
            'cancelled',
        ):
            with self.sessions.begin() as db:
                db.get(Run, identifier).status = status
            self.assertEqual(
                create_run(self.sessions, self.now.date(), 'scheduled'),
                identifier,
            )
        self.assertEqual(self.count(), 1)

    def test_watchdog_catches_missed_cron_but_never_enqueues_before_six(self):
        self.advance(-60)
        with patch.object(self.engine, 'connect') as connect:
            self.worker.heartbeat()
        connect.assert_not_called()
        self.advance(60)
        self.worker.heartbeat()
        self.assertEqual(self.count(), 1)

    def test_restart_recognizes_already_completed_scheduled_task(self):
        identifier = create_run(self.sessions, self.now.date(), 'scheduled')
        with self.sessions.begin() as db:
            db.get(Run, identifier).status = 'completed'
        self.worker.enqueue_today()
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.worker.scheduled_date, self.now.date())

    def test_overlapping_watchdog_does_not_enqueue_twice(self):
        self.worker.enqueue_lock.acquire()
        try:
            with patch('backend.tasks.worker.create_run') as create:
                self.worker.enqueue_today()
            create.assert_not_called()
        finally:
            self.worker.enqueue_lock.release()
        self.worker.enqueue_today()
        self.assertEqual(self.count(), 1)

    def test_pending_date_is_not_lost_at_midnight(self):
        self.advance(18 * 3600 - 15)
        pending = self.now.date()
        with patch('backend.tasks.worker.create_run', side_effect=OSError):
            with self.assertLogs('backend.tasks.worker', level='WARNING'):
                self.worker.enqueue_today()
        self.advance(60)
        self.worker.heartbeat()
        with self.sessions() as db:
            self.assertEqual(db.scalar(select(Run)).date, pending)
        self.assertEqual(self.count(), 1)
        self.advance(6 * 3600)
        self.worker.heartbeat()
        self.assertEqual(self.count(), 2)

    def test_failed_startup_enqueue_does_not_abort_scheduler(self):
        with patch('backend.tasks.scheduler.BackgroundScheduler') as scheduler:
            with patch('backend.tasks.worker.create_run', side_effect=OSError):
                with self.assertLogs('backend.tasks.worker', level='WARNING'):
                    self.worker.start(background=False)
            scheduler.return_value.start.assert_called_once()
            self.advance(60)
            self.worker.heartbeat()
            self.assertEqual(self.count(), 1)
            self.worker.close()
