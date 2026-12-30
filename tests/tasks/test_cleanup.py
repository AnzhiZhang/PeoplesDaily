import datetime
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from backend.config import Config
from backend.db.models import Base, File, Issue, Run
from backend.tasks.scheduler import BEIJING
from backend.tasks.worker import Worker


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name) / 'data'
        self.root.mkdir()
        self.engine = create_engine('sqlite://')
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)
        self.worker = Worker(
            self.engine,
            self.sessions,
            config=Config(local_retention_days=30),
            directory=self.root,
        )
        self.clock = self.enterContext(
            patch(
                'backend.tasks.worker.datetime.datetime',
                wraps=datetime.datetime,
            )
        )
        self.clock.now.return_value = datetime.datetime(
            2026,
            12,
            28,
            12,
            tzinfo=BEIJING,
        )

    def add_issue(self, day, stored=True, status=None):
        date = datetime.date.fromisoformat(day)
        path = self.root / f'{date:%Y/%m/%d}'
        path.mkdir(parents=True)
        for name in (
            '01.pdf',
            f'{day}.pdf',
            f'{day}.zip',
            'data.json',
            'status.json',
            'telegram.json',
            'images/01-frontpage.png',
        ):
            file = path / name
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(b'cache')
        with self.sessions.begin() as db:
            issue = Issue(date=date, page_count=1, html_url='https://test/')
            db.add(issue)
            db.flush()
            if stored:
                for kind in ('pdf', 'zip'):
                    file = File(
                        issue_id=issue.id,
                        object_key=f'{day}.{kind}',
                        size_bytes=5,
                        storage_class='Standard',
                    )
                    db.add(file)
                    db.flush()
                    setattr(issue, f'{kind}_file_id', file.id)
            if status:
                db.add(
                    Run(
                        date=date,
                        trigger_type='manual',
                        mode='missing',
                        status=status,
                        options={},
                        max_attempts=3,
                    )
                )
        return path

    def test_removes_complete_date_tree_but_preserves_boundary_and_tokens(self):
        expired = self.add_issue('2026-11-27')
        boundary = self.add_issue('2026-11-28')
        recent = self.add_issue('2026-12-28')
        token = self.root / 'x_token.json'
        token.write_bytes(b'authorization cache')
        checks = self.root / 'migration-checks'
        checks.mkdir()
        (checks / 'report.json').write_bytes(b'report')
        with self.assertLogs('backend.tasks.worker', level='INFO') as logs:
            self.worker.cleanup()
        self.assertFalse(expired.exists())
        self.assertTrue(boundary.exists())
        self.assertTrue(recent.exists())
        self.assertTrue(token.exists())
        self.assertTrue((checks / 'report.json').exists())
        self.assertTrue(
            any('1 date directories' in line for line in logs.output)
        )

    def test_preserves_unarchived_and_active_dates(self):
        missing = self.add_issue('2026-11-20', stored=False)
        paths = [
            self.add_issue(f'2026-11-{day}', status=status)
            for day, status in zip(
                (21, 22, 23), ('queued', 'running', 'retry_wait')
            )
        ]
        self.worker.cleanup()
        self.assertTrue(missing.exists())
        self.assertTrue(all(path.exists() for path in paths))

    def test_new_task_after_candidate_scan_protects_its_directory(self):
        path = self.add_issue('2026-11-20')
        session = self.worker.cleanup_session

        def enqueue_before_recheck(scan=False):
            if not scan:
                with self.sessions.begin() as db:
                    db.add(
                        Run(
                            date=datetime.date(2026, 11, 20),
                            trigger_type='manual',
                            mode='missing',
                            status='queued',
                            options={},
                            max_attempts=3,
                        )
                    )
            return session(scan=scan)

        with patch.object(
            self.worker, 'cleanup_session', side_effect=enqueue_before_recheck
        ):
            self.worker.cleanup()
        self.assertTrue(path.exists())

    def test_zero_retention_does_not_query_or_delete(self):
        path = self.add_issue('2026-11-20')
        self.worker.config.local_retention_days = 0
        with patch.object(self.engine, 'connect') as connect:
            self.worker.cleanup()
        connect.assert_not_called()
        self.assertTrue(path.exists())

    def test_date_symlink_is_not_followed(self):
        path = self.add_issue('2026-11-20')
        target = path.with_name('outside')
        path.rename(target)
        path.symlink_to(target, target_is_directory=True)
        with self.assertLogs('backend.tasks.worker', level='WARNING'):
            self.worker.cleanup()
        self.assertTrue((target / 'data.json').exists())
        self.assertTrue(path.is_symlink())

    def test_failed_deletion_is_logged_and_preserved(self):
        path = self.add_issue('2026-11-20')
        with patch(
            'backend.tasks.worker.shutil.rmtree',
            side_effect=PermissionError('denied'),
        ):
            with self.assertLogs('backend.tasks.worker', level='ERROR'):
                self.worker.cleanup()
        self.assertTrue(path.exists())

    def test_scan_session_applies_transaction_local_timeouts(self):
        db = Mock()
        db.bind.dialect.name = 'postgresql'
        with patch.object(self.worker, 'sessions', return_value=db):
            with self.worker.cleanup_session(scan=True):
                pass
        statements = [str(call.args[0]) for call in db.execute.call_args_list]
        self.assertIn("SET LOCAL statement_timeout = '30s'", statements)
        self.assertIn("SET LOCAL lock_timeout = '5s'", statements)
        self.assertIn(
            "SET LOCAL idle_in_transaction_session_timeout = '30s'",
            statements,
        )
        db.commit.assert_called_once()
        db.close.assert_called_once()
        db.invalidate.assert_not_called()

    def test_delete_session_keeps_date_lock_during_filesystem_work(self):
        db = Mock()
        db.bind.dialect.name = 'postgresql'
        with patch.object(self.worker, 'sessions', return_value=db):
            with self.worker.cleanup_session():
                pass
        statements = [str(call.args[0]) for call in db.execute.call_args_list]
        self.assertFalse(any('idle_in_transaction' in s for s in statements))
        db.commit.assert_called_once()

    def test_query_failure_discards_connection_without_rollback(self):
        db = Mock()
        db.bind.dialect.name = 'postgresql'
        with patch.object(self.worker, 'sessions', return_value=db):
            with self.assertRaises(OperationalError):
                with self.worker.cleanup_session(scan=True):
                    raise OperationalError('SELECT', {}, OSError('offline'))
        db.invalidate.assert_called_once()
        db.rollback.assert_not_called()
        db.commit.assert_not_called()
        db.close.assert_called_once()

    def test_commit_failure_also_discards_connection(self):
        db = Mock()
        db.bind.dialect.name = 'postgresql'
        db.commit.side_effect = OperationalError(
            'COMMIT', {}, OSError('offline')
        )
        with patch.object(self.worker, 'sessions', return_value=db):
            with self.assertRaises(OperationalError):
                with self.worker.cleanup_session(scan=True):
                    pass
        db.invalidate.assert_called_once()
        db.rollback.assert_not_called()
        db.close.assert_called_once()
