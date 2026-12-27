import unittest
from unittest.mock import Mock

from backend.tasks.worker import Worker
from backend.db.session import utcnow


class WorkerRecoveryTests(unittest.TestCase):
    def setUp(self):
        sessions = Mock()
        sessions.kw = {'bind': Mock(url='postgresql://test/worker')}
        self.worker = Worker(Mock(), sessions)
        self.worker.lock_engine = Mock()

    def test_disconnect_pauses_without_stopping_worker(self):
        self.worker.lock_connection = Mock()
        self.worker.lock_connection.execute.side_effect = OSError('offline')
        with self.assertLogs('backend.tasks.worker', level='ERROR'):
            self.worker.heartbeat()
        self.assertTrue(self.worker.lock_lost.is_set())
        self.assertFalse(self.worker.stop.is_set())

    def test_lock_contention_does_not_claim_connection(self):
        connection = self.worker.lock_engine.connect.return_value
        connection.execute.return_value.scalar_one.return_value = False
        self.assertFalse(self.worker.acquire_lock())
        connection.close.assert_called_once()
        self.assertIsNone(self.worker.lock_connection)

    def test_reconnect_before_processing_next_task(self):
        old = Mock()
        self.worker.lock_connection = old
        self.worker.lock_lost.set()
        self.worker.recover = Mock()
        self.worker.tick = Mock(side_effect=self.worker.stop.set)
        with self.assertLogs('backend.tasks.worker', level='INFO'):
            self.worker.loop()
        old.invalidate.assert_called_once()
        old.close.assert_called_once()
        self.worker.recover.assert_called_once()
        self.worker.tick.assert_called_once()
        self.assertFalse(self.worker.lock_lost.is_set())

    def test_failed_reconnect_and_contention_retry_without_processing(self):
        self.worker.lock_lost.set()
        self.worker.acquire_lock = Mock(side_effect=[OSError('offline'), False])
        self.worker.tick = Mock()
        waits = []

        def wait(seconds):
            waits.append(seconds)
            self.worker.next_check = utcnow()
            if self.worker.acquire_lock.call_count == 2:
                self.worker.stop.set()

        self.worker.stop.wait = wait
        with self.assertLogs('backend.tasks.worker', level='WARNING'):
            self.worker.loop()
        self.assertEqual(self.worker.acquire_lock.call_count, 2)
        self.worker.tick.assert_not_called()
        self.assertTrue(self.worker.lock_lost.is_set())
