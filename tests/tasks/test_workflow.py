import datetime
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient
from pypdf import PdfWriter
from sqlalchemy import Numeric, cast, func, select

from backend.app import create_app
from backend.channels import email, telegram
from backend.config import Config
from backend.db.models import (
    AccessLog,
    Article,
    Base,
    Digest,
    File,
    Images,
    Issue,
    Page,
    Publication,
    Run,
    RunStep,
    User,
)
from backend.db.repository import Repository
from backend.exceptions import UnknownDelivery
from backend.logging import Logger
from backend.services.accounts import passwords
from backend.services.newspaper import DailyIssue
from backend.services.schemas import DigestData, IssueData
from backend.storage import oss
from backend.tasks.worker import Worker, create_run
from tests.helpers import isolate_config


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        isolate_config(self)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.app = create_app(
            database_url='sqlite:///' + self.directory.name + '/test.sqlite',
            public_url='http://localhost:5173',
        )
        Base.metadata.create_all(self.app.state.engine)
        self.sessions = self.app.state.sessions
        self.repository = Repository(self.sessions)
        self.client = TestClient(self.app, client=('127.0.0.1', 50000))
        self.client.headers.update(
            {
                'x-archive-request': '1',
                'origin': 'http://localhost:5173',
            }
        )
        self.addCleanup(self.client.close)
        self.addCleanup(self.app.state.engine.dispose)
        self.date = datetime.date(2026, 11, 10)
        with self.sessions.begin() as db:
            db.add(
                User(
                    email='admin@example.com',
                    email_verified_at=datetime.datetime.now(datetime.UTC),
                    is_admin=True,
                    password_hash=passwords.hash('admin-test-password'),
                )
            )
            db.add(
                User(
                    email='reader@example.com',
                    email_verified_at=datetime.datetime.now(datetime.UTC),
                    password_hash=passwords.hash('reader-test-password'),
                )
            )

    def test_health_reports_worker_recovery(self):
        worker = Worker(self.app.state.engine, self.sessions)
        self.app.state.worker = worker
        worker.lock_lost.set()
        response = self.client.get('/api/health')
        self.assertEqual(response.status_code, 503)
        worker.lock_lost.clear()
        worker.thread = SimpleNamespace(is_alive=lambda: True)
        self.assertEqual(self.client.get('/api/health').status_code, 200)
        worker.stop.set()
        self.assertEqual(self.client.get('/api/health').status_code, 503)

    def test_health_check_does_not_wake_database(self):
        with patch.object(self.app.state.engine, 'connect') as connect:
            for _ in range(3):
                self.assertEqual(
                    self.client.get('/api/health').status_code, 200
                )
        connect.assert_not_called()

    def login(self, admin=True):
        self.client.post(
            '/api/auth/login',
            json={
                'email': 'admin@example.com' if admin else 'reader@example.com',
                'password': 'admin-test-password'
                if admin
                else 'reader-test-password',
            },
        )

    def issue(self):
        with self.sessions.begin() as db:
            issue = Issue(
                date=self.date,
                page_count=1,
                html_url='https://paper.example.com/01.html',
            )
            db.add(issue)
            db.flush()
            return issue.id

    def test_repository_restores_database_without_json_and_keeps_article_ids(
        self,
    ):
        page = SimpleNamespace(
            page='01',
            title='要闻',
            html_url='https://paper.example.com/01.html',
            pdf_url='https://paper.example.com/01.pdf',
            articles=[
                SimpleNamespace(
                    title='新闻', url='https://paper.example.com/a.html'
                )
            ],
        )
        daily = SimpleNamespace(
            date=self.date,
            pages=[page],
            data=IssueData(date=str(self.date), page_count=1),
            home_url=page.html_url,
        )
        self.repository.save_pages(daily)
        with self.sessions() as db:
            identifier = db.scalar(select(Article.id))
        page.articles[0].title = '更新新闻'
        self.repository.save_pages(daily)
        with self.sessions() as db:
            self.assertEqual(db.scalar(select(Article.id)), identifier)
        daily.data.digest = DigestData(
            highlights=[
                {
                    'title': '要点',
                    'paragraphs': ['完整摘要'],
                    'sources': [{'title': '新闻', 'url': page.articles[0].url}],
                }
            ]
        )
        self.repository.save_content(daily)
        restored = DailyIssue(
            self.repository, Logger('test'), self.date, self.directory.name
        )
        self.assertEqual(restored.data.digest.highlights[0]['title'], '要点')
        self.assertEqual(restored.pages[0].pdf_url, page.pdf_url)
        with self.sessions() as db:
            digest = db.scalar(select(Digest))
            self.assertEqual(
                digest.content['highlights'][0]['sources'][0]['article_id'],
                identifier,
            )
        self.assertFalse(list(Path(self.directory.name).rglob('*.json')))

    def test_public_file_address_uses_existing_oss_configuration(self):
        issue_id = self.issue()
        with self.sessions.begin() as db:
            file = File(
                issue_id=issue_id,
                object_key='2026/11/10/test paper.pdf',
                size_bytes=100,
                storage_class='Standard',
            )
            db.add(file)
            db.flush()
            db.get(Issue, issue_id).pdf_file_id = file.id
        config = Config()
        config.oss.pretty_endpoint = 'https://files.example.com'
        config.oss.access_key_id = 'test-key'
        config.oss.access_key_secret = 'test-secret'
        config.oss.bucket_name = 'archive'
        config.oss.region = 'cn-hongkong'
        self.login()
        with patch('backend.api.issues.Config.load', return_value=config):
            response = self.client.get(
                f'/api/issues/{self.date}/pdf', follow_redirects=False
            )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            response.headers['location'].startswith(
                'https://files.example.com/2026/11/10/test%20paper.pdf?'
            )
        )
        self.assertIn('x-oss-expires=604800', response.headers['location'])

    def test_cached_pdf_needs_no_zip_when_oss_is_disabled(self):
        issue_id = self.issue()
        with self.sessions.begin() as db:
            db.add(
                Page(
                    issue_id=issue_id,
                    page_number=1,
                    title='要闻',
                    html_url='https://example.com',
                    pdf_url='https://example.com/01.pdf',
                )
            )
        daily = DailyIssue(
            self.repository,
            Logger('cache-test'),
            self.date,
            self.directory.name,
        )
        writer = PdfWriter()
        writer.add_blank_page(width=72, height=72)
        writer.write(daily.merged_pdf_path)
        writer.close()
        worker = Worker(
            self.app.state.engine,
            self.sessions,
            config=Config(),
            directory=self.directory.name,
        )
        run = Run(id=99, date=self.date, mode='missing', options={})
        with patch.object(DailyIssue, 'download') as fetch:
            restored = worker.download(run, Logger('cache-test'))
            self.assertTrue(bool(restored.data.pages))
            fetch.assert_not_called()
            run.mode = 'verify'
            worker.download(run, Logger('cache-test'))
            fetch.assert_not_called()
        self.assertFalse(Path(daily.pages_zip_path).exists())

    def test_service_always_starts_worker_with_cron_disabled(self):
        with patch('backend.tasks.worker.Worker') as factory:
            factory.return_value.config = Config(cron_enabled=False)
            factory.return_value.stop.is_set.return_value = False
            factory.return_value.lock_lost.is_set.return_value = False
            with TestClient(self.app) as client:
                client.headers.update(self.client.headers)
                client.post('/api/auth/login', json={
                    'email': 'admin@example.com',
                    'password': 'admin-test-password',
                })
                self.assertEqual(client.get('/api/health').status_code, 200)
                schedule = client.get('/api/admin/scheduler').json()
                self.assertFalse(schedule['schedule_enabled'])
                self.assertNotIn('worker_enabled', schedule)
                response = client.post('/api/admin/runs', json={
                    'date': str(self.date)
                })
                self.assertEqual(response.status_code, 201)
                factory.return_value.start.assert_called_once()
            factory.return_value.close.assert_called_once()

    def test_run_filters_include_boundaries_and_filtered_pagination(self):
        self.login()
        with self.sessions.begin() as db:
            for day, status in (
                (9, 'failed'), (10, 'failed'), (10, 'completed'),
                (11, 'failed'), (12, 'queued'),
            ):
                db.add(Run(
                    date=self.date.replace(day=day),
                    trigger_type='manual',
                    status=status,
                    max_attempts=3,
                ))
        params = {
            'start': '2026-11-10', 'end': '2026-11-11',
            'status': 'failed', 'limit': 1,
        }
        response = self.client.get('/api/admin/runs', params=params)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result['total'], 2)
        self.assertEqual(len(result['items']), 1)
        self.assertEqual(result['items'][0]['date'], '2026-11-11')
        self.assertEqual(result['items'][0]['status'], 'failed')
        params['offset'] = 1
        result = self.client.get('/api/admin/runs', params=params).json()
        self.assertEqual(result['total'], 2)
        self.assertEqual(result['items'][0]['date'], '2026-11-10')
        self.assertEqual(
            self.client.get('/api/admin/runs').json()['total'], 5
        )
        for params, total in (
            ({'start': '2026-11-11'}, 2),
            ({'end': '2026-11-10'}, 3),
            ({'status': 'completed'}, 1),
            ({'status': 'cancelled'}, 0),
        ):
            with self.subTest(params=params):
                result = self.client.get(
                    '/api/admin/runs', params=params
                ).json()
                self.assertEqual(result['total'], total)
                self.assertEqual(len(result['items']), total)

    def test_run_filters_reject_invalid_dates_and_status(self):
        self.login()
        for params in (
            {'start': '2026-11-11', 'end': '2026-11-10'},
            {'start': 'invalid'},
            {'status': 'sent'},
        ):
            with self.subTest(params=params):
                response = self.client.get('/api/admin/runs', params=params)
                self.assertEqual(response.status_code, 422)

    def test_task_conflict_cancel_and_admin_permissions(self):
        self.assertEqual(
            self.client.get('/api/admin/dashboard').status_code, 401
        )
        self.login(False)
        self.assertEqual(
            self.client.get('/api/admin/dashboard').status_code, 403
        )
        self.login()
        self.app.state.worker = SimpleNamespace(config=Config())
        response = self.client.post(
            '/api/admin/runs', json={'date': str(self.date)}
        )
        self.assertEqual(response.status_code, 201)
        identifier = response.json()['id']
        self.assertEqual(
            self.client.post(
                '/api/admin/runs', json={'date': str(self.date)}
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                f'/api/admin/runs/{identifier}/cancel'
            ).status_code,
            200,
        )
        with self.sessions() as db:
            self.assertEqual(db.get(Run, identifier).status, 'cancelled')
        self.assertEqual(
            self.client.post(
                '/api/admin/runs',
                json={
                    'date': str(self.date),
                    'mode': 'replace',
                },
            ).status_code,
            400,
        )
        with self.sessions() as db:
            admin = db.scalar(select(User).where(User.is_admin.is_(True)))
        self.assertEqual(
            self.client.patch(
                f'/api/admin/users/{admin.id}',
                json={
                    'is_admin': False,
                    'is_active': True,
                    'email_subscribed': False,
                },
            ).status_code,
            400,
        )

    def test_failed_images_do_not_block_other_channels(self):
        identifier = create_run(
            self.sessions,
            self.date,
            options={
                'publish': ['email', 'telegram', 'x'],
            },
            max_attempts=1,
        )
        config = Config()
        config.digest.enabled = config.images.enabled = True
        config.email.enabled = config.telegram.enabled = config.x.enabled = True
        worker = Worker(self.app.state.engine, self.sessions, config=config)
        daily = SimpleNamespace(data=IssueData(date=str(self.date)))
        with (
            patch.object(worker, 'download', return_value=daily),
            patch('backend.tasks.worker.generate_digest'),
            patch.object(self.repository.__class__, 'save_content'),
            patch(
                'backend.tasks.worker.generate_images',
                side_effect=ValueError('long text'),
            ),
            patch('backend.channels.email.send') as email,
            patch('backend.channels.telegram.send') as telegram,
            patch('backend.channels.x.send') as x,
        ):
            worker.tick()
        email.assert_called_once()
        telegram.assert_called_once()
        x.assert_called_once()
        with self.sessions() as db:
            self.assertEqual(db.get(Run, identifier).status, 'failed')
            steps = {
                step.name: step.status for step in db.scalars(select(RunStep))
            }
            self.assertEqual(steps['images'], 'failed')
            self.assertEqual(steps['email'], 'completed')

    def test_completed_task_defers_cleanup_until_after_execution(self):
        identifier = create_run(self.sessions, self.date, mode='verify')
        worker = Worker(self.app.state.engine, self.sessions, config=Config())
        with (
            patch.object(worker, 'download'),
            patch.object(worker, 'cleanup') as cleanup,
        ):
            worker.tick(identifier)
            self.assertIsNone(worker.run_id)
            cleanup.assert_not_called()
            self.assertTrue(worker.cleanup_pending)
            worker.cleanup_finished_tasks()
            cleanup.assert_called_once()
        with self.sessions() as db:
            self.assertEqual(db.get(Run, identifier).status, 'completed')

    def test_archive_task_skips_ai_and_channels_with_global_features_on(self):
        self.login()
        config = Config()
        config.digest.enabled = config.images.enabled = True
        config.oss.enabled = True
        worker = Worker(self.app.state.engine, self.sessions, config=config)
        self.app.state.worker = worker
        schedule = self.client.get('/api/admin/scheduler').json()
        self.assertEqual(set(schedule['steps']), {'digest', 'images', 'oss'})
        response = self.client.post('/api/admin/runs', json={
            'date': str(self.date), 'steps': ['oss'], 'publish': [],
        })
        self.assertEqual(response.status_code, 201)
        identifier = response.json()['id']
        daily = SimpleNamespace(data=IssueData(date=str(self.date)))
        with (
            patch.object(worker, 'download', return_value=daily),
            patch('backend.tasks.worker.generate_digest') as digest,
            patch('backend.tasks.worker.generate_images') as images,
            patch('backend.tasks.worker.oss.upload') as upload,
            patch('backend.channels.email.send') as email_send,
            patch('backend.channels.telegram.send') as telegram_send,
            patch('backend.channels.x.send') as x_send,
        ):
            worker.tick(identifier)
        upload.assert_called_once()
        for method in (digest, images, email_send, telegram_send, x_send):
            method.assert_not_called()
        self.assertTrue(config.digest.enabled and config.images.enabled)
        with self.sessions() as db:
            self.assertEqual(db.get(Run, identifier).status, 'completed')
            self.assertEqual(set(db.scalars(select(RunStep.name))),
                             {'download', 'oss'})

    def test_download_only_task_and_retry_keep_selected_steps(self):
        self.login()
        config = Config()
        config.digest.enabled = config.images.enabled = True
        config.oss.enabled = True
        worker = Worker(self.app.state.engine, self.sessions, config=config)
        self.app.state.worker = worker
        daily = SimpleNamespace(data=IssueData(date=str(self.date)))
        identifier = self.client.post('/api/admin/runs', json={
            'date': str(self.date), 'steps': [],
        }).json()['id']
        with (
            patch.object(worker, 'download', return_value=daily),
            patch('backend.tasks.worker.generate_digest') as digest,
            patch('backend.tasks.worker.generate_images') as images,
            patch('backend.tasks.worker.oss.upload') as upload,
        ):
            worker.tick(identifier)
            response = self.client.post(
                f'/api/admin/runs/{identifier}/retry'
            )
            self.assertEqual(response.status_code, 409)
            for method in (digest, images, upload):
                method.assert_not_called()
            failed = self.client.post('/api/admin/runs', json={
                'date': str(self.date), 'steps': ['oss'], 'max_attempts': 1,
            }).json()['id']
            upload.side_effect = RuntimeError('temporary upload failure')
            worker.tick(failed)
            response = self.client.post(f'/api/admin/runs/{failed}/retry')
            self.assertEqual(response.status_code, 201)
            retry = response.json()['id']
            upload.side_effect = None
            worker.tick(retry)
            digest.assert_not_called()
            images.assert_not_called()
        with self.sessions() as db:
            self.assertEqual(db.get(Run, retry).options['steps'], ['oss'])
            self.assertEqual(db.get(Run, retry).status, 'completed')
            names = set(db.scalars(select(RunStep.name).where(
                RunStep.run_id == identifier
            )))
            self.assertEqual(names, {'download'})

    def test_digest_only_task_does_not_publish_stale_images(self):
        config = Config()
        config.digest.enabled = config.images.enabled = True
        config.telegram.enabled = True
        worker = Worker(self.app.state.engine, self.sessions, config=config)
        identifier = create_run(self.sessions, self.date, options={
            'steps': ['digest'], 'regenerate': ['digest'],
            'publish': ['telegram'],
        })
        daily = SimpleNamespace(
            data=IssueData(date=str(self.date), digest=DigestData()),
            image_paths=[Path('old.png')],
        )
        with (
            patch.object(worker, 'download', return_value=daily),
            patch('backend.tasks.worker.generate_digest'),
            patch.object(Repository, 'save_content'),
            patch('backend.tasks.worker.generate_images') as images,
            patch('backend.channels.telegram.send') as send,
        ):
            worker.tick(identifier)
        images.assert_not_called()
        send.assert_called_once()
        self.assertEqual(daily.image_paths, [])

    def test_task_steps_validate_dependencies_and_verify_mode(self):
        self.login()
        config = Config()
        self.app.state.worker = SimpleNamespace(config=config)
        response = self.client.post('/api/admin/runs', json={
            'date': str(self.date), 'steps': ['oss'],
        })
        self.assertEqual(response.status_code, 400)
        config.digest.enabled = config.images.enabled = True
        config.oss.enabled = True
        invalid = [
            ({'steps': ['images']}, 400),
            ({'steps': ['unknown']}, 422),
            ({'steps': ['oss'], 'regenerate': ['images'],
              'confirm': True}, 400),
            ({'mode': 'verify', 'steps': ['oss']}, 400),
            ({'mode': 'verify', 'publish': ['x']}, 400),
            ({'publish': ['email']}, 400),
        ]
        for values, status in invalid:
            with self.subTest(values=values):
                response = self.client.post('/api/admin/runs', json={
                    'date': str(self.date), **values,
                })
                self.assertEqual(response.status_code, status)
        with self.sessions() as db:
            self.assertEqual(db.scalars(select(Run)).all(), [])
        response = self.client.post('/api/admin/runs', json={
            'date': str(self.date), 'mode': 'verify', 'steps': [],
        })
        self.assertEqual(response.status_code, 201)

    def test_scheduler_has_minute_grace_and_coalesces(self):
        config = Config(cron_enabled=True)
        worker = Worker(self.app.state.engine, self.sessions, config=config)
        with (
            patch('backend.tasks.scheduler.BackgroundScheduler') as scheduler,
            patch.object(worker, 'enqueue_today'),
        ):
            worker.start(background=False)
            cron = next(
                call
                for call in scheduler.return_value.add_job.call_args_list
                if call.args[1] == 'cron'
            )
            self.assertEqual(cron.kwargs['misfire_grace_time'], 900)
            self.assertTrue(cron.kwargs['coalesce'])
            self.assertEqual(cron.kwargs['max_instances'], 1)
            worker.close()

    def test_completed_email_excludes_later_subscribers(self):
        self.issue()
        with self.sessions.begin() as db:
            user = db.scalar(
                select(User).where(User.email == 'reader@example.com')
            )
            user.email_subscribed = True
        self.repository.save_publication(
            self.date, 'email', 'sent', {'recipients': {}}
        )
        with patch('backend.channels.email.send_mail') as send:
            email.send(
                self.repository, Config(), SimpleNamespace(date=self.date)
            )
            send.assert_not_called()
        self.assertEqual(
            self.repository.publication(self.date, 'email')['results'],
            {'recipients': {}},
        )

    def test_explicit_email_republish_uses_current_subscribers(self):
        self.issue()
        with self.sessions.begin() as db:
            user = db.scalar(
                select(User).where(User.email == 'reader@example.com')
            )
            user.email_subscribed = True
        self.repository.save_publication(
            self.date, 'email', 'sent', {'recipients': {}}
        )
        config = Config()
        config.email.with_attachment = False
        daily = SimpleNamespace(
            date=self.date, data=SimpleNamespace(summary='日报目录')
        )
        with patch('backend.channels.email.send_mail') as send:
            email.send(self.repository, config, daily, replace=True)
            send.assert_called_once()
            self.assertTrue(
                send.call_args.args[3].startswith(
                    '[在线阅读 PDF](http://localhost:8000/archive/'
                    f'{self.date}/pdf)\n\n'
                )
            )
            self.assertIn(
                '[Unsubscribe]('
                'http://localhost:8000/profile/unsubscribe)',
                send.call_args.args[3],
            )
        self.assertEqual(
            self.repository.publication(self.date, 'email')['status'], 'sent'
        )

    def test_unknown_email_is_not_automatically_resent(self):
        self.issue()
        with self.sessions.begin() as db:
            user = db.scalar(
                select(User).where(User.email == 'reader@example.com')
            )
            user.email_subscribed = True
            user_id = user.id
        self.repository.save_publication(
            self.date,
            'email',
            'unknown',
            {
                'recipients': {
                    str(user_id): {
                        'email': 'reader@example.com',
                        'status': 'unknown',
                    }
                },
            },
        )
        daily = SimpleNamespace(date=self.date)
        with patch('backend.channels.email.send_mail') as send:
            with self.assertRaises(UnknownDelivery):
                email.send(self.repository, Config(), daily)
            send.assert_not_called()

    def test_restart_blocks_ambiguous_delivery_and_resumes_task(self):
        issue_id = self.issue()
        identifier = create_run(self.sessions, self.date)
        with self.sessions.begin() as db:
            db.get(Run, identifier).status = 'running'
            db.add(
                Publication(
                    issue_id=issue_id, channel='x', status='sending', results={}
                )
            )
            db.add(RunStep(run_id=identifier, name='x', status='running'))
        worker = Worker(self.app.state.engine, self.sessions, config=Config())
        worker.recover()
        with self.sessions() as db:
            self.assertEqual(db.get(Run, identifier).status, 'queued')
            self.assertEqual(db.scalar(select(Publication)).status, 'unknown')
            self.assertEqual(db.scalar(select(RunStep)).status, 'failed')

    def test_telegram_timeout_checkpoint_prevents_duplicate_album(self):
        self.issue()
        config = Config()
        config.telegram.channel_id = -1001
        config.telegram.discussion_chat_id = -1002
        daily = SimpleNamespace(
            date=self.date,
            data=IssueData(date=str(self.date), page_count=1),
            home_url='https://example.com',
            pages=[],
            image_paths=[],
        )

        async def timeout(*args):
            checkpoint = args[-1]
            checkpoint.pending = 'album'
            checkpoint.save()
            raise RuntimeError('timed out after remote acceptance')

        with patch(
            'backend.channels.telegram.send_messages', side_effect=timeout
        ) as send:
            with self.assertRaises(RuntimeError):
                telegram.send(self.repository, config, daily)
            with self.assertRaises(UnknownDelivery):
                telegram.send(self.repository, config, daily)
            self.assertEqual(send.call_count, 1)
        self.assertFalse(list(Path(self.directory.name).rglob('telegram.json')))

    def test_reset_password_and_email_confirmation_links(self):
        config = Config()
        config.email.smtp_server = 'smtp.example.com'
        config.email.sender = 'archive@example.com'
        self.app.state.worker = SimpleNamespace(config=config)
        with patch('backend.api.accounts.notify') as notify:
            response = self.client.post(
                '/api/auth/password-reset', json={'email': 'reader@example.com'}
            )
            self.assertEqual(response.status_code, 200)
            link = notify.call_args.args[-1].split('\n')[-1]
            token = link.split('token=')[1]
        self.client.cookies.set('archive_session', token)
        self.assertEqual(self.client.get('/api/me').status_code, 401)
        self.client.cookies.clear()
        response = self.client.post(
            '/api/auth/password-reset/confirm',
            json={
                'token': token,
                'new_password': 'new-reader-test-password',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.client.post(
                '/api/auth/password-reset/confirm',
                json={
                    'token': token,
                    'new_password': 'other-reader-test-password',
                },
            ).status_code,
            400,
        )
        self.login()
        with patch('backend.api.accounts.notify') as notify:
            self.assertEqual(
                self.client.post(
                    '/api/auth/email-change',
                    json={
                        'email': 'new-admin@example.com',
                        'current_password': 'admin-test-password',
                    },
                ).status_code,
                200,
            )
            token = notify.call_args.args[-1].split('token=')[1]
        response = self.client.post(
            '/api/auth/email-change/confirm', json={'token': token}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['email'], 'new-admin@example.com')
        self.assertEqual(
            self.client.post(
                '/api/auth/email-change/confirm', json={'token': token}
            ).status_code,
            400,
        )

    def test_interrupted_cache_restore_never_keeps_partial_files(self):
        issue_id = self.issue()
        with self.sessions.begin() as db:
            db.add(
                Page(
                    issue_id=issue_id,
                    page_number=1,
                    title='要闻',
                    html_url='https://example.com/01.html',
                    pdf_url='https://example.com/01.pdf',
                )
            )
        daily = DailyIssue(
            self.repository,
            Logger('restore-test'),
            self.date,
            self.directory.name,
        )
        writer = PdfWriter()
        writer.add_blank_page(width=72, height=72)
        writer.write(daily.merged_pdf_path)
        writer.close()
        with ZipFile(daily.pages_zip_path, 'w') as archive:
            archive.writestr('01.pdf', Path(daily.merged_pdf_path).read_bytes())
        objects = {}
        for name, path in (
            ('pdf', Path(daily.merged_pdf_path)),
            ('zip', Path(daily.pages_zip_path)),
        ):
            objects[name] = path.read_bytes()
            self.repository.file(daily, name, path, name, 'Standard')
            path.unlink()

        def interrupted(key, path):
            Path(path).write_bytes(objects[key][:10])
            raise RuntimeError('Connection interrupted')

        bucket = SimpleNamespace(
            get_object_to_file=interrupted,
            head_object=lambda key: SimpleNamespace(
                content_length=len(objects[key])
            ),
        )
        config = Config()
        config.oss.enabled = True
        worker = Worker(
            self.app.state.engine,
            self.sessions,
            config=config,
            directory=self.directory.name,
        )
        run = Run(id=99, date=self.date, mode='missing', options={})
        with (
            patch('backend.tasks.worker.create_bucket', return_value=bucket),
            patch.object(DailyIssue, 'download') as fetch,
        ):
            with self.assertRaises(RuntimeError):
                worker.download(run, Logger('restore-test'))
            self.assertFalse(Path(daily.merged_pdf_path).exists())
            self.assertFalse(list(Path(daily.dir_path).glob('*.tmp')))
            bucket.get_object_to_file = lambda key, path: Path(
                path
            ).write_bytes(objects[key])
            restored = worker.download(run, Logger('restore-test'))
            self.assertTrue(bool(restored.data.pages))
            self.assertEqual(
                Path(restored.merged_pdf_path).read_bytes(), objects['pdf']
            )
            self.assertEqual(
                Path(restored.pages_zip_path).read_bytes(), objects['zip']
            )
            fetch.assert_not_called()

    def test_file_inventory_distinguishes_missing_and_optional_images(self):
        issue_id = self.issue()
        self.login()
        path = f'/api/admin/issues/{self.date}/files'
        inventory = self.client.get(path).json()
        self.assertFalse(inventory['images_enabled'])
        self.assertEqual(inventory['missing'], 2)
        with self.sessions.begin() as db:
            pdf = File(
                issue_id=issue_id,
                object_key='paper.pdf',
                size_bytes=100,
                storage_class='Standard',
            )
            zip_file = File(
                issue_id=issue_id,
                object_key='pages.zip',
                size_bytes=100,
                storage_class='IA',
            )
            db.add_all([pdf, zip_file])
            db.flush()
            issue = db.get(Issue, issue_id)
            issue.pdf_file_id = pdf.id
            issue.zip_file_id = zip_file.id
        inventory = self.client.get(path).json()
        self.assertTrue(inventory['complete'])
        self.assertEqual(inventory['expected'], 2)
        with self.sessions.begin() as db:
            db.add(
                Images(
                    issue_id=issue_id,
                    intro='导读',
                    content={'commentary': []},
                )
            )
        inventory = self.client.get(path).json()
        self.assertEqual(inventory['expected'], 4)
        self.assertEqual(inventory['missing'], 2)
        with self.sessions.begin() as db:
            images = db.scalar(select(Images))
            images.content = {'commentary': [{'title': '评论'}]}
            file = db.scalar(select(File).where(File.object_key == 'paper.pdf'))
            file.size_bytes = 0
        inventory = self.client.get(path).json()
        self.assertEqual(inventory['expected'], 5)
        self.assertEqual(inventory['items'][0]['state'], 'invalid')
        self.assertEqual(inventory['missing'], 4)
        dashboard = self.client.get('/api/admin/dashboard').json()
        self.assertEqual(dashboard['recent_issues'][0]['missing'], 4)
        self.assertEqual(
            self.client.get(f'/api/issues/{self.date}/zip').status_code, 404
        )

    def test_cost_scenarios_use_minimum_duration_and_exclude_head_bytes(self):
        issue_id = self.issue()
        with self.sessions.begin() as db:
            file = File(
                issue_id=issue_id,
                object_key='paper.pdf',
                size_bytes=6 * 1024**3,
                storage_class='IA',
            )
            db.add(file)
            db.flush()
            for method in ('GET', 'HEAD'):
                db.add(
                    AccessLog(
                        file_id=file.id,
                        method=method,
                        storage_class='IA',
                        ip_address='127.0.0.1',
                    )
                )
        self.login()
        # Match PostgreSQL's numeric return type for SUM(bigint).
        sum_value = func.sum
        with patch(
            'backend.services.statistics.func.sum',
            side_effect=lambda value: cast(sum_value(value), Numeric(30, 0)),
        ):
            result = self.client.get(
                '/api/admin/analytics?days=7&storage_days=2&free_outbound_gb=5'
            ).json()
        self.assertEqual(result['requests'], 2)
        self.assertEqual(result['get_bytes_estimate'], 6 * 1024**3)
        self.assertEqual(result['cost_estimate']['outbound_in_period'], 0.75)
        options = {
            item['storage_class']: item
            for item in result['storage_comparisons']
        }
        self.assertAlmostEqual(options['IA']['early_delete_cost'], 0.392)
        self.assertEqual(options['Archive']['minimum_days'], 60)
        self.assertEqual(options['ColdArchive']['minimum_days'], 180)
        self.assertEqual(options['ColdArchive']['put_cost'], 0.00001)
        self.assertEqual(options['Standard']['early_delete_cost'], 0)
        result = self.client.get('/api/admin/analytics?storage_days=180').json()
        self.assertTrue(
            all(
                option['early_delete_cost'] == 0
                for option in result['storage_comparisons']
            )
        )
        self.assertEqual(
            self.client.get('/api/admin/analytics?storage_days=-1').status_code,
            422,
        )

    def test_access_logs_identify_each_requested_file(self):
        issue_id = self.issue()
        keys = [
            '2026/11/10/2026-11-10.pdf',
            '2026/11/10/images/02-highlights.png',
        ]
        with self.sessions.begin() as db:
            for key in keys:
                file = File(
                    issue_id=issue_id,
                    object_key=key,
                    size_bytes=1234,
                    storage_class='Standard',
                )
                db.add(file)
                db.flush()
                db.add(
                    AccessLog(
                        file_id=file.id,
                        method='GET',
                        storage_class='Standard',
                        ip_address='127.0.0.1',
                    )
                )
        self.login()
        response = self.client.get('/api/admin/access-logs')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['total'], 2)
        self.assertEqual({row['object_key'] for row in data['items']}, set(keys))
        self.assertTrue(all(row['size_bytes'] == 1234 for row in data['items']))

    def test_standard_package_price_is_a_separate_estimate(self):
        issue_id = self.issue()
        with self.sessions.begin() as db:
            for storage_class, size in (('Standard', 50), ('IA', 10)):
                db.add(
                    File(
                        issue_id=issue_id,
                        object_key=storage_class,
                        size_bytes=size * 1024**3,
                        storage_class=storage_class,
                    )
                )
        self.login()
        costs = self.client.get(
            '/api/admin/analytics?package_gb=40&package_yearly_price=9'
            '&free_standard_gb=5'
        ).json()['cost_estimate']
        self.assertEqual(costs['capacity_per_month'], 6.82)
        self.assertEqual(costs['capacity_with_package_per_month'], 2.13)
        self.assertEqual(costs['standard_package_gb'], 40)
        self.assertEqual(costs['standard_package_price_per_year'], 9)
        self.assertEqual(costs['package_purchase_per_month'], 0.75)

    def test_upload_reconciles_remote_success_without_duplicate_put(self):
        self.issue()
        daily = DailyIssue(
            self.repository,
            Logger('upload-test'),
            self.date,
            self.directory.name,
        )
        Path(daily.merged_pdf_path).write_bytes(b'pdf')
        Path(daily.pages_zip_path).write_bytes(b'zip')
        objects = {}
        puts = []
        acls = []

        def put(key, path):
            objects[key] = Path(path).read_bytes()
            puts.append(key)

        bucket = SimpleNamespace(
            object_exists=lambda key: key in objects,
            head_object=lambda key: SimpleNamespace(
                content_length=len(objects[key]),
                headers={},
            ),
            put_object_from_file=put,
            put_object_acl=lambda key, acl: acls.append((key, acl)),
        )
        config = Config()
        with patch('backend.storage.oss.create_bucket', return_value=bucket):
            with patch.object(
                self.repository, 'file', side_effect=RuntimeError('DB lost')
            ):
                with self.assertRaises(RuntimeError):
                    oss.upload(self.repository, config, daily)
            self.assertEqual(len(objects), 1)
            oss.upload(self.repository, config, daily)
            oss.upload(self.repository, config, daily)
            self.assertEqual(len(puts), 2)
            self.assertEqual(len(self.repository.stored_files(self.date)), 2)
            self.assertFalse(acls)
            # A registered object removed remotely is repaired on retry.
            key = self.repository.stored_files(self.date)['pdf']
            objects.pop(key)
            oss.upload(self.repository, config, daily)
            self.assertEqual(len(puts), 3)
            objects[key] = b'corrupted pdf'
            oss.upload(self.repository, config, daily)
            self.assertEqual(len(puts), 4)
        with self.sessions() as db:
            self.assertEqual(len(db.scalars(select(File)).all()), 2)
        self.assertFalse(list(Path(self.directory.name).rglob('data.json')))

    def test_upload_registers_actual_storage_class(self):
        self.issue()
        daily = DailyIssue(
            self.repository,
            Logger('upload-test'),
            self.date,
            self.directory.name,
        )
        Path(daily.merged_pdf_path).write_bytes(b'new pdf')
        Path(daily.pages_zip_path).write_bytes(b'new zip')
        uploaded = {}

        def put(key, path):
            uploaded[key] = Path(path).stat().st_size

        bucket = SimpleNamespace(
            object_exists=lambda key: True,
            head_object=lambda key: SimpleNamespace(
                content_length=uploaded.get(key, 1),
                headers={'x-oss-storage-class': 'IA'},
            ),
            put_object_from_file=put,
        )
        with patch('backend.storage.oss.create_bucket', return_value=bucket):
            oss.upload(self.repository, Config(), daily)
        with self.sessions() as db:
            self.assertEqual(
                set(db.scalars(select(File.storage_class))), {'IA'}
            )

    def test_telegram_failure_does_not_block_real_email_progress(self):
        self.issue()
        with self.sessions.begin() as db:
            user = db.scalar(
                select(User).where(User.email == 'reader@example.com')
            )
            user.email_subscribed = True
        identifier = create_run(
            self.sessions,
            self.date,
            options={'publish': ['email', 'telegram']},
            max_attempts=1,
        )
        config = Config()
        config.email.enabled = config.telegram.enabled = True
        worker = Worker(self.app.state.engine, self.sessions, config=config)
        daily = DailyIssue(
            self.repository,
            Logger('delivery-test'),
            self.date,
            self.directory.name,
        )
        with (
            patch.object(worker, 'download', return_value=daily),
            patch('backend.channels.email.send_mail') as mail,
            patch(
                'backend.channels.telegram.send',
                side_effect=RuntimeError('Telegram unavailable'),
            ),
        ):
            worker.tick()
        mail.assert_called_once()
        self.assertEqual(
            self.repository.publication(self.date, 'email')['status'], 'sent'
        )
        with self.sessions() as db:
            run = db.get(Run, identifier)
            self.assertEqual(run.status, 'failed')
            self.assertIn('telegram', run.error)
            step = db.scalar(
                select(RunStep).where(
                    RunStep.run_id == identifier, RunStep.name == 'telegram'
                )
            )
            self.assertIn('Telegram unavailable', step.log)

    def test_stats_and_reconciliation_require_admin_and_no_active_task(self):
        self.issue()
        self.login()
        response = self.client.get('/api/admin/analytics?days=7')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['issues'], 1)
        identifier = create_run(self.sessions, self.date)
        values = {
            'confirm': True,
            'status': 'sent',
            'results': {'post_id': '123'},
        }
        path = f'/api/admin/issues/{self.date}/publications/x/reconcile'
        self.assertEqual(self.client.post(path, json=values).status_code, 409)
        self.client.post(f'/api/admin/runs/{identifier}/cancel')
        self.assertEqual(self.client.post(path, json=values).status_code, 200)
        self.assertEqual(
            self.repository.publication(self.date, 'x')['status'], 'sent'
        )


if __name__ == '__main__':
    unittest.main()
