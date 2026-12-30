import datetime
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.config import Config
from backend.db.models import Base, Run
from backend.db.session import utcnow
from backend.tasks.scheduler import create_run
from backend.tasks.worker import Worker


class IdleWorkerTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            'sqlite://',
            connect_args={'check_same_thread': False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)
        self.worker = Worker(
            self.engine, self.sessions, config=Config(cron_enabled=False)
        )
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.worker.queue_path = Path(directory.name) / 'queue'
        self.worker.queue_version = None
        self.statements = []
        event.listen(
            self.engine,
            'before_cursor_execute',
            lambda *args: self.statements.append(args[2]),
        )

    def test_idle_loop_and_heartbeat_stop_querying_database(self):
        rounds = []

        def wait(seconds):
            rounds.append(len(self.statements))
            self.worker.heartbeat()
            if len(rounds) == 5:
                self.worker.stop.set()

        self.worker.stop.wait = wait
        self.worker.loop()
        self.assertGreater(rounds[0], 0)
        self.assertEqual(rounds, [rounds[0]] * 5)
        self.assertIsNone(self.worker.next_check)

    def test_script_enqueue_wakes_an_idle_worker_after_commit(self):
        self.worker.next_check = None
        executed = []
        self.worker.execute = lambda run: executed.append(run.id)
        rounds = []

        def wait(seconds):
            rounds.append(seconds)
            if len(rounds) == 1:
                # A separate caller using the same database/session factory.
                with patch(
                    'backend.tasks.scheduler.queue_signal',
                    return_value=self.worker.queue_path,
                ):
                    identifier = create_run(
                        self.sessions, datetime.date(2026, 12, 28)
                    )
                with self.sessions() as db:
                    self.assertIsNotNone(db.get(Run, identifier))
            elif len(rounds) == 2:
                self.worker.stop.set()

        self.worker.stop.wait = wait
        self.worker.loop()
        self.assertEqual(len(executed), 1)

    def test_retry_deadline_wakes_without_a_new_notification(self):
        with patch(
            'backend.tasks.scheduler.queue_signal',
            return_value=self.worker.queue_path,
        ):
            identifier = create_run(self.sessions, datetime.date(2026, 12, 28))
        future = utcnow() + datetime.timedelta(minutes=30)
        with self.sessions.begin() as db:
            run = db.get(Run, identifier)
            run.status = 'retry_wait'
            run.retry_at = future
        executed = []
        self.worker.execute = lambda run: executed.append(run.id)
        now = utcnow()
        rounds = []

        def wait(seconds):
            rounds.append(seconds)
            if len(rounds) == 1:
                self.assertEqual(executed, [])
                self.assertEqual(self.worker.next_check, future)
                clock.return_value = future + datetime.timedelta(seconds=1)
            else:
                self.worker.stop.set()

        self.worker.stop.wait = wait
        with patch('backend.tasks.worker.utcnow', return_value=now) as clock:
            self.worker.loop()
        self.assertEqual(executed, [identifier])

    def test_database_lock_released_after_draining_queue(self):
        self.worker.lock_engine = Mock()
        connection = Mock(closed=False)
        self.worker.lock_connection = connection
        self.worker.stop.wait = lambda seconds: self.worker.stop.set()
        self.worker.loop()
        self.assertIsNone(self.worker.lock_connection)
        connection.close.assert_called_once()
        self.assertIn(
            'pg_advisory_unlock', str(connection.execute.call_args.args[0])
        )

    def test_failed_enqueue_does_not_signal(self):
        with patch(
            'backend.tasks.scheduler.queue_signal',
            return_value=self.worker.queue_path,
        ):
            create_run(self.sessions, datetime.date(2026, 12, 28))
            self.worker.queue_path.unlink()
            with self.assertRaises(ValueError):
                create_run(self.sessions, datetime.date(2026, 12, 28))
        self.assertFalse(self.worker.queue_path.exists())

    def test_enqueue_during_queue_check_is_not_lost(self):
        self.worker.next_check = None
        self.worker.queue_path.touch()
        calls = []

        def tick():
            calls.append(True)
            if len(calls) == 1:
                stamp = self.worker.queue_path.stat().st_mtime_ns
                os.utime(self.worker.queue_path, ns=(stamp + 1, stamp + 1))
            return False

        self.worker.tick = tick
        rounds = []

        def wait(seconds):
            rounds.append(seconds)
            if len(rounds) == 2:
                self.worker.stop.set()

        self.worker.stop.wait = wait
        self.worker.loop()
        self.assertEqual(len(calls), 2)

    def test_cleanup_runs_after_task_lock_is_released(self):
        self.worker.lock_engine = Mock()
        connection = Mock(closed=False)
        self.worker.lock_connection = connection
        self.worker.cleanup_pending = True

        def cleanup():
            self.assertIsNone(self.worker.lock_connection)
            self.assertIsNone(self.worker.run_id)
            connection.close.assert_called_once()

        self.worker.cleanup = Mock(side_effect=cleanup)
        self.worker.stop.wait = lambda seconds: self.worker.stop.set()
        self.worker.loop()
        self.worker.cleanup.assert_called_once()
        self.assertFalse(self.worker.cleanup_pending)

    def test_cleanup_failure_does_not_restart_queue_or_mark_worker_unhealthy(
        self,
    ):
        self.worker.cleanup_pending = True
        self.worker.cleanup = Mock(side_effect=OSError('offline'))
        rounds = []

        def wait(seconds):
            rounds.append(len(self.statements))
            if len(rounds) == 3:
                self.worker.stop.set()

        self.worker.stop.wait = wait
        with self.assertLogs('backend.tasks.worker', level='ERROR'):
            self.worker.loop()
        self.worker.cleanup.assert_called_once()
        self.assertFalse(self.worker.lock_lost.is_set())
        self.assertIsNone(self.worker.next_check)
        self.assertEqual(rounds, [rounds[0]] * 3)
        self.worker.cleanup = Mock()
        self.worker.cleanup_pending = True
        self.worker.cleanup_finished_tasks()
        self.worker.cleanup.assert_called_once()
