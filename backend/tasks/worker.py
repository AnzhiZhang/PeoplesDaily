import datetime
import logging
import shutil
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote
from zipfile import ZipFile

import requests
from pypdf import PdfReader
from sqlalchemy import func, select, text

from backend.channels import email, telegram, x
from backend.config import Config
from backend.db.models import Publication, Run, RunStep
from backend.db.repository import Repository
from backend.db.session import create_database, utcnow
from backend.exceptions import UnknownDelivery
from backend.logging import Logger
from backend.services.digest import generate_digest
from backend.services.images import generate_images
from backend.services.newspaper import DailyIssue
from backend.storage import oss
from backend.storage.oss import create_bucket

from .scheduler import (
    ACTIVE,
    BEIJING,
    create_run,
    create_scheduler,
    queue_signal,
    task_steps,
)

logger = logging.getLogger(__name__)


class Cancelled(Exception):
    pass


class StepLog(logging.Handler):
    def __init__(self, config):
        super().__init__(logging.INFO)
        self.lines = []
        self.lock = threading.RLock()
        self.secrets = [
            value
            for section in config.model_dump().values()
            if isinstance(section, dict)
            for name, value in section.items()
            if isinstance(value, str)
            and value
            and any(
                part in name for part in ('key', 'token', 'password', 'secret')
            )
        ]

    def emit(self, record):
        message = record.getMessage()
        for secret in self.secrets:
            message = message.replace(secret, '[redacted]')
        with self.lock:
            self.lines.append(message[:1000])
            self.lines = self.lines[-50:]


class Worker:
    def __init__(self, engine, sessions, config=None, directory='data'):
        self.engine = engine
        self.sessions = sessions
        self.config = config
        self.directory = directory
        self.repository = Repository(sessions)
        self.stop = threading.Event()
        self.thread = None
        self.run_id = None
        self.scheduler = None
        self.lock_connection = None
        self.lock_engine = None
        self.lock_guard = threading.RLock()
        self.lock_lost = threading.Event()
        self.queue_path = queue_signal(sessions)
        self.next_check = utcnow()
        self.queue_version = None
        self.enqueue_lock = threading.Lock()
        self.scheduled_date = None
        self.pending_schedule_date = None
        self.enqueue_retry_at = None
        self.enqueue_failures = 0
        self.cleanup_pending = False

    def start(self, background=True):
        self.config = self.config or Config.load()
        if self.engine.dialect.name == 'postgresql':
            self.lock_engine, _ = create_database(
                self.engine.url.render_as_string(hide_password=False),
                direct=True,
            )
            if not self.acquire_lock():
                self.lock_engine.dispose()
                raise RuntimeError('Another archive worker is already running')
        self.recover()
        self.scheduler = create_scheduler(
            self.heartbeat, self.enqueue_today, self.config.cron_enabled
        )
        if background:
            self.thread = threading.Thread(
                target=self.loop, name='peoplesdaily-worker'
            )
            self.thread.start()

    def close(self):
        self.stop.set()
        if self.scheduler and self.scheduler.running:
            self.scheduler.shutdown(wait=True)
        if self.thread:
            self.thread.join()
        self.release_lock()
        if self.lock_engine:
            self.lock_engine.dispose()

    def recover(self):
        with self.sessions.begin() as db:
            for record in db.scalars(
                select(Publication).where(Publication.status == 'sending')
            ):
                record.status = 'unknown'
            for run in db.scalars(select(Run).where(Run.status == 'running')):
                run.status = (
                    'failed' if run.attempts >= run.max_attempts else 'queued'
                )
                if run.status == 'failed':
                    run.error = (
                        'Worker stopped during the final allowed attempt'
                    )
                    run.finished_at = utcnow()
                run.heartbeat_at = None
                for step in db.scalars(
                    select(RunStep).where(
                        RunStep.run_id == run.id, RunStep.status == 'running'
                    )
                ):
                    step.status = 'failed'
                    step.error = 'Worker restarted; outcome must be verified'
                    step.finished_at = utcnow()

    def enqueue_today(self):
        if not self.enqueue_lock.acquire(blocking=False):
            return
        try:
            now = datetime.datetime.now(BEIJING)
            date = self.pending_schedule_date
            if date is None:
                if now.hour < 6 or self.scheduled_date == now.date():
                    return
                date = now.date()
            if self.enqueue_retry_at and utcnow() < self.enqueue_retry_at:
                return
            self.pending_schedule_date = date
            try:
                identifier = create_run(
                    self.sessions,
                    date,
                    'scheduled',
                    options={'publish': ['email', 'telegram', 'x']},
                )
            except Exception as error:
                delay = (60, 120, 300, 600)[min(self.enqueue_failures, 3)]
                self.enqueue_failures += 1
                self.enqueue_retry_at = utcnow() + datetime.timedelta(
                    seconds=delay
                )
                logger.warning(
                    'Scheduled enqueue failed for %s (%s); retrying in %ss',
                    date,
                    type(error).__name__,
                    delay,
                )
                return
            self.scheduled_date = date
            self.pending_schedule_date = None
            self.enqueue_retry_at = None
            self.enqueue_failures = 0
            logger.info('Scheduled task ready for %s: run %s', date, identifier)
        finally:
            self.enqueue_lock.release()

    def acquire_lock(self):
        with self.lock_guard:
            connection = self.lock_engine.connect()
            try:
                locked = connection.execute(
                    text('SELECT pg_try_advisory_lock(734810201)')
                ).scalar_one()
                connection.commit()
                if not locked:
                    connection.close()
                    return False
            except Exception:
                connection.invalidate()
                connection.close()
                raise
            self.lock_connection = connection
            return True

    def release_lock(self):
        with self.lock_guard:
            connection = self.lock_connection
            self.lock_connection = None
            if connection is None:
                return
            try:
                if self.lock_lost.is_set():
                    connection.invalidate()
                elif not connection.closed:
                    connection.execute(
                        text('SELECT pg_advisory_unlock(734810201)')
                    )
                    connection.commit()
            except Exception:
                connection.invalidate()
                logger.warning('Worker lock connection unavailable at release')
            finally:
                connection.close()

    def next_retry(self):
        with self.sessions() as db:
            value = db.scalar(
                select(func.min(Run.retry_at)).where(Run.status == 'retry_wait')
            )
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=datetime.UTC)
        return value

    def heartbeat(self):
        # Local checks only once the daily enqueue has succeeded. Failed
        # enqueues are retried without keeping an idle database awake.
        if self.config and self.config.cron_enabled:
            self.enqueue_today()
        with self.lock_guard:
            if self.lock_connection and not self.lock_lost.is_set():
                try:
                    self.lock_connection.execute(text('SELECT 1'))
                    self.lock_connection.commit()
                except Exception:
                    self.lock_lost.set()
                    logger.exception(
                        'Worker database lock connection lost; pausing queue'
                    )
            if self.lock_lost.is_set():
                return
        if self.run_id is not None:
            with self.sessions.begin() as db:
                run = db.get(Run, self.run_id)
                if run and run.status == 'running':
                    run.heartbeat_at = utcnow()

    def loop(self):
        while not self.stop.is_set():
            try:
                version = self.queue_path.stat().st_mtime_ns
            except FileNotFoundError:
                version = None
            due = self.next_check is not None and utcnow() >= self.next_check
            if not due and version == self.queue_version:
                self.stop.wait(2)
                continue
            # Snapshot before querying: a concurrent enqueue will wake us again.
            self.queue_version = version
            try:
                if self.lock_engine and (
                    self.lock_connection is None or self.lock_lost.is_set()
                ):
                    self.release_lock()
                    if not self.acquire_lock():
                        self.lock_lost.set()
                        logger.warning(
                            'Worker lock held elsewhere; retrying in 30s'
                        )
                        self.next_check = utcnow() + datetime.timedelta(
                            seconds=30
                        )
                        continue
                    self.recover()
                    if self.lock_lost.is_set():
                        logger.info('Worker database lock restored; resuming')
                    self.lock_lost.clear()
                while not self.stop.is_set() and self.tick():
                    if self.lock_lost.is_set():
                        raise RuntimeError('Worker lock connection lost')
                self.next_check = (
                    self.next_retry() if not self.stop.is_set() else None
                )
            except Exception:
                if self.lock_engine:
                    self.lock_lost.set()
                logger.exception('Archive queue processing failed')
                self.next_check = utcnow() + datetime.timedelta(seconds=30)
            finally:
                self.release_lock()
                if self.lock_lost.is_set():
                    self.next_check = utcnow() + datetime.timedelta(seconds=30)
            if not self.stop.is_set() and not self.lock_lost.is_set():
                self.cleanup_finished_tasks()
            self.stop.wait(2)

    def tick(self, identifier=None):
        with self.sessions.begin() as db:
            run = db.scalar(
                select(Run)
                .where(
                    (Run.status == 'queued')
                    | (
                        (Run.status == 'retry_wait')
                        & (Run.retry_at <= utcnow())
                    )
                )
                .where(Run.id == identifier if identifier is not None else True)
                .order_by(Run.created_at, Run.id)
                .with_for_update(skip_locked=True)
            )
            if run is None:
                return False
            if run.cancel_requested_at:
                run.status = 'cancelled'
                run.finished_at = utcnow()
                return True
            if run.attempts >= run.max_attempts:
                run.status = 'failed'
                run.error = 'Maximum attempts reached'
                run.finished_at = utcnow()
                return True
            run.status = 'running'
            run.attempts += 1
            run.started_at = run.started_at or utcnow()
            run.heartbeat_at = utcnow()
            self.run_id = run.id
        try:
            self.execute(run)
        finally:
            self.run_id = None
        return True

    def boundary(self, run_id):
        with self.sessions() as db:
            run = db.get(Run, run_id)
            if (
                self.stop.is_set()
                or self.lock_lost.is_set()
                or run.cancel_requested_at
            ):
                raise Cancelled()

    def step(self, run, name, function):
        self.boundary(run.id)
        with self.sessions.begin() as db:
            count = len(
                db.scalars(
                    select(RunStep.id).where(
                        RunStep.run_id == run.id,
                        RunStep.name == name,
                    )
                ).all()
            )
            step = RunStep(
                run_id=run.id,
                name=name,
                attempt=count + 1,
                status='running',
                started_at=utcnow(),
            )
            db.add(step)
            db.flush()
            step_id = step.id
        handler = StepLog(self.config)
        task_logger = Logger(f'peoplesdaily.{run.id}.{name}')
        task_logger.addHandler(handler)
        error = None
        task_logger.info(f'{name} started')
        try:
            function(task_logger)
            task_logger.info(f'{name} completed')
        except Exception as exception:
            # Exception messages from HTTP/SMTP clients may include secrets.
            error = type(exception).__name__
            if isinstance(exception, (ValueError, RuntimeError)):
                detail = str(exception)
                for secret in handler.secrets:
                    detail = detail.replace(secret, '[redacted]')
                error += ': ' + detail[:300]
            if isinstance(exception, UnknownDelivery):
                error += ': outcome unknown; reconcile before retrying'
            task_logger.error(f'{name} failed: {error}')
        with self.sessions.begin() as db:
            step = db.get(RunStep, step_id)
            step.status = (
                'cancelled'
                if error == 'Cancelled'
                else ('failed' if error else 'completed')
            )
            step.finished_at = utcnow()
            step.error = error
            step.log = '\n'.join(handler.lines)[-8000:]
        if error == 'Cancelled':
            raise Cancelled()
        return error

    def completed(self, run, name):
        with self.sessions() as db:
            return (
                db.scalar(
                    select(RunStep.id).where(
                        RunStep.run_id.in_([run.id, run.retry_of_id or run.id]),
                        RunStep.name == name,
                        RunStep.status == 'completed',
                    )
                )
                is not None
            )

    def download(self, run, log):
        daily = DailyIssue(self.repository, log, run.date, self.directory)
        if run.mode == 'verify':
            if not daily.data.pages:
                raise ValueError('No stored issue to verify')
            if Path(daily.merged_pdf_path).exists():
                if (
                    len(PdfReader(daily.merged_pdf_path).pages)
                    != daily.data.page_count
                ):
                    raise ValueError(
                        'Local PDF page count does not match source'
                    )
            if self.config.oss.enabled:
                bucket = create_bucket(self.config)
                stored = self.repository.stored_files(run.date)
                expected = {'pdf', 'zip'}
                if daily.data.images.intro:
                    expected.update({'frontpage', 'highlights'})
                    if daily.data.images.commentary:
                        expected.add('commentary')
                if not expected.issubset(stored):
                    raise ValueError(
                        'Expected files have not all been registered'
                    )
                from backend.db.models import File

                with self.sessions() as db:
                    sizes = dict(
                        db.execute(
                            select(File.object_key, File.size_bytes).where(
                                File.object_key.in_(stored.values()),
                            )
                        ).all()
                    )
                for key in stored.values():
                    if bucket.head_object(key).content_length != sizes[key]:
                        raise ValueError(
                            'Registered OSS file size does not match'
                        )
            log.info('Stored issue verified without regenerating content')
            return daily
        replace = (
            run.mode == 'replace'
            or 'download' in run.options.get('regenerate', [])
        ) and not self.completed(run, 'download')
        stored = self.repository.stored_files(run.date)
        cdn = (self.config.oss.pretty_endpoint or '').rstrip('/')
        if (
            not self.config.oss.enabled
            and not replace
            and cdn
            and 'pdf' in stored
            and not Path(daily.merged_pdf_path).exists()
        ):
            temporary = Path(daily.merged_pdf_path).with_suffix('.pdf.tmp')
            try:
                with requests.get(
                    cdn + '/' + quote(stored['pdf'], safe='/'),
                    timeout=(15, 120),
                    stream=True,
                ) as response:
                    response.raise_for_status()
                    with temporary.open('wb') as output:
                        for block in response.iter_content(1024 * 1024):
                            output.write(block)
                if len(PdfReader(temporary).pages) != daily.data.page_count:
                    raise ValueError('Cached PDF page count does not match')
                temporary.replace(daily.merged_pdf_path)
            finally:
                temporary.unlink(missing_ok=True)
        cached = Path(daily.merged_pdf_path).exists() and (
            not self.config.oss.enabled or Path(daily.pages_zip_path).exists()
        )
        if (
            daily.data.pages
            and not cached
            and self.config.oss.enabled
            and not replace
        ):
            bucket = create_bucket(self.config)
            for name, key in self.repository.stored_files(run.date).items():
                if name in ('pdf', 'zip'):
                    path = (
                        daily.merged_pdf_path
                        if name == 'pdf'
                        else daily.pages_zip_path
                    )
                    destination = Path(path)
                    temporary = destination.with_suffix(
                        destination.suffix + '.tmp'
                    )
                    try:
                        bucket.get_object_to_file(key, str(temporary))
                        size = bucket.head_object(key).content_length
                        if temporary.stat().st_size != size:
                            raise ValueError('Restored file size mismatch')
                        if name == 'pdf':
                            if (
                                len(PdfReader(temporary).pages)
                                != daily.data.page_count
                            ):
                                raise ValueError(
                                    'Restored PDF page count mismatch'
                                )
                        else:
                            with ZipFile(temporary) as archive:
                                if archive.testzip() is not None:
                                    raise ValueError('Restored ZIP is invalid')
                        temporary.replace(destination)
                    finally:
                        temporary.unlink(missing_ok=True)
            cached = (
                Path(daily.merged_pdf_path).exists()
                and Path(daily.pages_zip_path).exists()
            )
        if not daily.data.pages or replace or not cached:
            with tempfile.TemporaryDirectory(
                prefix='archive-download-'
            ) as temp:
                stage = DailyIssue(self.repository, log, run.date, temp)
                stage.download()
                if (
                    len(PdfReader(stage.merged_pdf_path).pages)
                    != stage.data.page_count
                ):
                    raise ValueError('PDF page count does not match source')
                for name in (stage.merged_pdf_name, stage.pages_zip_name):
                    destination = Path(daily.dir_path) / name
                    temporary = destination.with_suffix(
                        destination.suffix + '.tmp'
                    )
                    shutil.copyfile(Path(stage.dir_path) / name, temporary)
                    temporary.replace(destination)
                self.repository.save_pages(stage, invalidate=replace)
                if not replace:
                    stage.data.digest = daily.data.digest
                    stage.data.images = daily.data.images
                daily.data = stage.data
                daily.pages = [
                    type(page).from_data(daily, page.page, page.to_data())
                    for page in stage.pages
                ]
        return daily

    def execute(self, run):
        errors = []
        daily = None

        def download(log):
            nonlocal daily
            daily = self.download(run, log)

        try:
            selected = task_steps(self.config, run.options)
            error = self.step(run, 'download', download)
            if error:
                errors.append('download: ' + error)
            elif run.mode != 'verify':
                futures = {}
                pool = ThreadPoolExecutor(
                    max_workers=4, thread_name_prefix='peoplesdaily'
                )

                def submit(name, function, dependencies=(), required=True):
                    def invoke():
                        for dependency in dependencies:
                            failure = futures[dependency].result()
                            if failure and required:
                                return self.step(
                                    run,
                                    name,
                                    lambda log: _raise_dependency(dependency),
                                )
                        return self.step(run, name, function)

                    futures[name] = pool.submit(invoke)

                regenerate = run.options.get('regenerate', [])
                replacing = run.mode == 'replace' or 'download' in regenerate

                def digest(log):
                    daily.logger = log
                    if (
                        replacing or 'digest' in regenerate
                    ) and not self.completed(run, 'digest'):
                        daily.data.digest = None
                        daily.data.images.intro = None
                    if daily.data.digest is None:
                        daily.image_paths = []
                    generate_digest(self.config, daily)
                    self.repository.save_content(daily)

                def images(log):
                    daily.image_paths = []
                    if (
                        replacing or 'images' in regenerate
                    ) and not self.completed(run, 'images'):
                        daily.data.images.intro = None
                    generate_images(self.config, daily)
                    self.repository.save_content(daily, images=True)

                if 'digest' in selected:
                    submit('digest', digest)
                if 'images' in selected:
                    submit('images', images, ('digest',))
                if 'oss' in selected:
                    submit(
                        'oss',
                        lambda log: oss.upload(
                            self.repository,
                            self.config,
                            daily,
                            replace=replacing
                            and not self.completed(run, 'oss'),
                        ),
                    )
                    if 'images' in selected:
                        submit(
                            'oss_images',
                            lambda log: oss.upload(
                                self.repository,
                                self.config,
                                daily,
                                images=True,
                                replace=(replacing or bool(regenerate))
                                and not self.completed(run, 'oss_images'),
                            ),
                            ('images',),
                        )
                for channel in run.options.get('publish', []):
                    if not getattr(self.config, channel).enabled:
                        continue
                    dependencies = (
                        ('images',)
                        if channel != 'email' and 'images' in futures
                        else ('oss',)
                        if channel == 'email' and 'oss' in futures
                        else ()
                    )
                    send = {'email': email, 'telegram': telegram, 'x': x}[
                        channel
                    ].send
                    submit(
                        channel,
                        lambda log, send=send: send(
                            self.repository,
                            self.config,
                            daily,
                            replace=run.options.get('republish', False)
                            and run.attempts == 1
                            and run.retry_of_id is None,
                        ),
                        dependencies,
                        required=False,
                    )
                try:
                    for name, future in futures.items():
                        error = future.result()
                        if error:
                            errors.append(name + ': ' + error)
                finally:
                    pool.shutdown(wait=True)
            self.boundary(run.id)
        except Cancelled:
            with self.sessions.begin() as db:
                current = db.get(Run, run.id)
                current.status = (
                    'queued'
                    if self.stop.is_set() or self.lock_lost.is_set()
                    else 'cancelled'
                )
                current.finished_at = (
                    None
                    if self.stop.is_set() or self.lock_lost.is_set()
                    else utcnow()
                )
            return
        except Exception as error:
            errors.append('task: ' + type(error).__name__)
        with self.sessions.begin() as db:
            current = db.get(Run, run.id)
            current.error = '; '.join(errors) or None
            if errors and current.attempts < current.max_attempts:
                current.status = 'retry_wait'
                current.retry_at = utcnow() + datetime.timedelta(minutes=30)
            else:
                current.status = 'failed' if errors else 'completed'
                current.finished_at = utcnow()
        if not errors:
            self.cleanup_pending = True

    def cleanup_finished_tasks(self):
        if not self.cleanup_pending:
            return
        self.cleanup_pending = False
        # Maintenance must not keep the task execution lock/heartbeat alive.
        self.release_lock()
        try:
            self.cleanup()
        except Exception:
            logger.exception(
                'Local cleanup failed; retrying after the next successful task'
            )

    @contextmanager
    def cleanup_session(self, scan=False):
        db = self.sessions()
        try:
            if db.bind.dialect.name == 'postgresql':
                db.execute(text("SET LOCAL statement_timeout = '30s'"))
                db.execute(text("SET LOCAL lock_timeout = '5s'"))
                if scan:
                    db.execute(
                        text(
                            "SET LOCAL idle_in_transaction_session_timeout = '30s'"
                        )
                    )
                db.execute(
                    text("SET LOCAL application_name = 'peoplesdaily-cleanup'")
                )
            yield db
            db.commit()
        except BaseException:
            # A failed cleanup connection is discarded instead of attempting
            # another network round trip to roll back an unusable connection.
            db.invalidate()
            raise
        finally:
            db.close()

    def cleanup(self):
        days = self.config.local_retention_days
        if not days:
            return
        cutoff = datetime.datetime.now(BEIJING).date() - datetime.timedelta(
            days=days
        )
        from backend.db.models import Issue

        logger.info('Local cleanup scanning dates before %s', cutoff)
        with self.cleanup_session(scan=True) as db:
            candidates = db.scalars(
                select(Issue.date).where(
                    Issue.date < cutoff,
                    Issue.pdf_file_id.is_not(None),
                    Issue.zip_file_id.is_not(None),
                )
            ).all()
            protected = set(
                db.scalars(select(Run.date).where(Run.status.in_(ACTIVE)))
            )
        logger.info(
            'Local cleanup scan completed: %s candidate dates', len(candidates)
        )
        root = Path(self.directory).resolve()
        removed = 0
        for date in candidates:
            if date in protected:
                continue
            path = root / f'{date:%Y/%m/%d}'
            # Never follow a date/month/year symlink outside the cache tree.
            if any(
                part.is_symlink()
                for part in (path, path.parent, path.parent.parent)
            ):
                logger.warning('Local cleanup skipped symlink: %s', path)
                continue
            if not path.is_dir():
                continue
            with self.cleanup_session() as db:
                # Coordinate with create_run so a task cannot be queued while
                # its processing directory is being removed.
                if db.bind.dialect.name == 'postgresql':
                    db.execute(
                        text('SELECT pg_advisory_xact_lock(:key)'),
                        {'key': date.toordinal()},
                    )
                active = db.scalar(
                    select(Run.id).where(
                        Run.date == date,
                        Run.status.in_(ACTIVE),
                    )
                )
                if active is not None:
                    continue
                try:
                    shutil.rmtree(path)
                except OSError:
                    logger.exception('Local cleanup failed: %s', path)
                    continue
            removed += 1
            logger.info('Local cleanup removed date directory: %s', date)
        logger.info(
            'Local cleanup completed: %s date directories removed before %s',
            removed,
            cutoff,
        )


def _raise_dependency(name):
    raise RuntimeError(f'Required step {name} failed')
