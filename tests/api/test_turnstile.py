import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import requests
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.app import create_app
from backend.config import Config
from backend.db.models import Base, EmailToken, Session, User
from tests.helpers import isolate_config


class TurnstileTests(unittest.TestCase):
    def setUp(self):
        isolate_config(self)
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.app = create_app(
            database_url='sqlite:///' + str(Path(directory) / 'test.sqlite'),
        )
        self.addCleanup(self.app.state.engine.dispose)
        Base.metadata.create_all(self.app.state.engine)
        self.app.state.turnstile.site_key = 'public-site-key'
        self.app.state.turnstile.secret_key = 'private-secret-key'
        self.client = self.enterContext(TestClient(self.app))
        self.client.headers['x-archive-request'] = '1'
        self.verify = self.enterContext(patch(
            'backend.api.turnstile.requests.post'
        ))
        self.mail = self.enterContext(patch('backend.api.accounts.notify'))

    def submit(self, route, token=''):
        return self.client.post('/api/auth/' + route, json={
            'email': 'reader@example.com',
            'password': 'a-long-password-for-tests',
            'turnstile_token': token,
        })

    def test_public_configuration_never_exposes_secret(self):
        result = self.client.get('/api/auth/turnstile')
        self.assertEqual(result.json(), {'site_key': 'public-site-key'})
        self.assertEqual(result.headers['cache-control'], 'no-store')

    def test_missing_token_blocks_protected_routes_before_account_work(self):
        with patch('backend.api.auth.passwords.hash') as password_hash:
            for route in (
                'register', 'login', 'resend-verification', 'password-reset'
            ):
                with self.subTest(route=route):
                    self.assertEqual(self.submit(route).status_code, 400)
            password_hash.assert_not_called()
        self.verify.assert_not_called()
        self.mail.assert_not_called()
        with self.app.state.sessions() as db:
            for model in (User, Session, EmailToken):
                self.assertEqual(
                    db.scalar(select(func.count()).select_from(model)), 0
                )

    def test_invalid_expired_wrong_hostname_and_wrong_action_are_rejected(self):
        for result in (
            {'success': False, 'error-codes': ['timeout-or-duplicate']},
            {'success': True, 'hostname': 'wrong.test', 'action': 'register'},
            {'success': True, 'hostname': 'localhost', 'action': 'login'},
        ):
            with self.subTest(result=result):
                self.verify.return_value.json.return_value = result
                response = self.submit('register', 'opaque-token')
                self.assertEqual(response.status_code, 400)
                self.assertNotIn('private-secret-key', response.text)
        self.mail.assert_not_called()

    def test_network_and_malformed_response_fail_closed(self):
        for error in (requests.Timeout(), ValueError('bad response')):
            with self.subTest(error=type(error).__name__):
                self.verify.side_effect = error
                self.assertEqual(
                    self.submit('register', 'opaque-token').status_code, 503
                )
        self.verify.side_effect = None
        self.verify.return_value.json.return_value = []
        self.assertEqual(
            self.submit('register', 'opaque-token').status_code, 503
        )
        self.mail.assert_not_called()

    def test_verified_tokens_continue_to_existing_business_logic(self):
        for route, action, status in (
            ('register', 'register', 503),
            ('login', 'login', 401),
            ('resend-verification', 'resend_verification', 503),
            ('password-reset', 'password_reset', 503),
        ):
            with self.subTest(route=route):
                self.verify.return_value.json.return_value = {
                    'success': True, 'hostname': 'localhost', 'action': action
                }
                self.assertEqual(
                    self.submit(route, 'opaque-token').status_code, status
                )
                self.verify.assert_called_with(
                    'https://challenges.cloudflare.com/turnstile/v0/siteverify',
                    data={
                        'secret': 'private-secret-key',
                        'response': 'opaque-token',
                    },
                    timeout=(5, 10),
                )

    def test_success_creates_account_session_and_verification_emails(self):
        config = Config()
        config.email.smtp_server = 'smtp.example.com'
        config.email.sender = 'archive@example.com'
        self.app.state.worker = SimpleNamespace(config=config)
        for route, action, status in (
            ('register', 'register', 201),
            ('resend-verification', 'resend_verification', 200),
            ('login', 'login', 200),
            ('password-reset', 'password_reset', 200),
        ):
            self.verify.return_value.json.return_value = {
                'success': True, 'hostname': 'localhost', 'action': action
            }
            self.assertEqual(
                self.submit(route, 'opaque-token').status_code, status
            )
        self.assertEqual(self.mail.call_count, 3)
        with self.app.state.sessions() as db:
            self.assertEqual(db.scalar(select(func.count(User.id))), 1)
            self.assertEqual(db.scalar(select(func.count(Session.id))), 1)

    def test_local_development_and_password_reset_are_unchanged(self):
        self.app.state.turnstile.site_key = ''
        self.app.state.turnstile.secret_key = ''
        self.assertEqual(self.submit('login').status_code, 401)
        response = self.client.post('/api/auth/password-reset', json={
            'email': 'reader@example.com',
        })
        self.assertEqual(response.status_code, 503)
        self.verify.assert_not_called()

    def test_password_reset_rejects_invalid_tokens_without_sending_mail(self):
        for result in (
            {'success': False, 'error-codes': ['timeout-or-duplicate']},
            {'success': True, 'hostname': 'wrong.test',
             'action': 'password_reset'},
            {'success': True, 'hostname': 'localhost', 'action': 'login'},
        ):
            self.verify.return_value.json.return_value = result
            self.assertEqual(
                self.submit('password-reset', 'opaque-token').status_code, 400
            )
        self.verify.side_effect = requests.Timeout()
        self.assertEqual(
            self.submit('password-reset', 'opaque-token').status_code, 503
        )
        self.mail.assert_not_called()
        with self.app.state.sessions() as db:
            self.assertEqual(db.scalar(select(func.count(EmailToken.id))), 0)

    def test_configuration_requires_both_keys(self):
        for fields in ({'site_key': 'public'}, {'secret_key': 'private'}):
            config = Config(turnstile=fields)
            with self.assertRaisesRegex(ValueError, 'must be set together'):
                config.validate()
