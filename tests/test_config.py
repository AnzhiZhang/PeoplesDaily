import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend.config import Config, load_environment


class ConfigTests(unittest.TestCase):
    def test_load_missing_file_uses_defaults_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'missing/.env'
            with patch.dict(os.environ, {}, clear=True):
                config = Config.load(path)
            self.assertEqual(config, Config())
            self.assertTrue(config.cron_enabled)
            self.assertFalse(path.parent.exists())

    def test_env_keeps_grouped_attributes_and_process_precedence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '.env'
            text = (
                'CRON_ENABLED=true\n'
                'LLM_ENABLED=true\nLLM_MODEL=test-model\n'
                'IMAGES_ENABLED=true\nX_ENABLED=true\n'
                'X_REFRESH_TOKEN=test-refresh\n'
                'OSS_ENABLED=true\nOSS_IS_CNAME=true\n'
                'EMAIL_SMTP_PORT=587\nEMAIL_SMTP_USE_SSL=false\n'
                'TELEGRAM_CHANNEL_ID=-100123\n'
            )
            path.write_text(text)
            with patch.dict(os.environ, {'LLM_MODEL': 'override'}, clear=True):
                config = Config.load(path)
                self.assertNotIn('X_REFRESH_TOKEN', os.environ)
            self.assertTrue(config.cron_enabled)
            self.assertEqual(config.digest.model, 'override')
            self.assertTrue(config.images.enabled)
            self.assertTrue(config.oss.is_cname)
            self.assertEqual(config.x.refresh_token, 'test-refresh')
            self.assertEqual(config.email.smtp_port, 587)
            self.assertFalse(config.email.smtp_use_ssl)
            self.assertEqual(config.telegram.channel_id, -100123)
            self.assertEqual(path.read_text(), text)

    def test_process_can_clear_file_value_and_blank_optional_uses_default(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '.env'
            path.write_text('LLM_API_KEY=file-key\nOSS_PRETTY_ENDPOINT=\n')
            with patch.dict(os.environ, {'LLM_API_KEY': ''}, clear=True):
                config = Config.load(path)
            self.assertEqual(config.digest.api_key, '')
            self.assertIsNone(config.oss.pretty_endpoint)

    def test_env_credentials_are_literal_and_errors_hide_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '.env'
            path.write_text('EMAIL_SMTP_PASSWORD=literal${MISSING}#secret\n')
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(
                    Config.load(path).email.smtp_password,
                    'literal${MISSING}#secret',
                )
                for key in ('EMAIL_SMTP_PORT', 'EMAIL_SMTP_USE_SSL'):
                    path.write_text(f'{key}=private-invalid-value\n')
                    with self.assertRaises(ValueError) as error:
                        Config.load(path)
                    self.assertNotIn(
                        'private-invalid-value', str(error.exception)
                    )

    def test_shared_loader_and_config_decode_compose_dollars_once(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '.env'
            path.write_text(
                'EMAIL_SMTP_PASSWORD="literal$$VALUE"\n'
                "X_REFRESH_TOKEN='literal$$VALUE'\n"
            )
            with patch.dict(os.environ, {}, clear=True):
                file_config = Config.load(path)
                load_environment(path)
                process_config = Config.load(path)
                self.assertEqual(file_config, process_config)
                self.assertEqual(
                    process_config.email.smtp_password, 'literal$VALUE'
                )
                self.assertEqual(
                    process_config.x.refresh_token, 'literal$$VALUE'
                )

    def test_telegram_and_x_require_images(self):
        for channel, name in (('telegram', 'Telegram'), ('x', 'X')):
            with self.subTest(channel=channel):
                config = Config.model_validate({channel: {'enabled': True}})
                with self.assertRaisesRegex(
                    ValueError, name + ' requires images.enabled'
                ):
                    config.validate()

    def test_images_require_digest(self):
        config = Config.model_validate({'images': {'enabled': True}})
        with self.assertRaisesRegex(
            ValueError, 'Images requires digest.enabled'
        ):
            config.validate()

    def test_images_allow_both_channels(self):
        config = Config.model_validate(
            {
                'digest': {'enabled': True},
                'images': {'enabled': True},
                'telegram': {'enabled': True},
                'x': {'enabled': True},
            }
        )
        config.validate()

    def test_logging_does_not_include_credentials(self):
        config = Config.model_validate(
            {
                'digest': {
                    'enabled': True,
                    'model': 'test-model',
                    'api_key': 'test-api-key',
                },
                'telegram': {'enabled': True, 'bot_token': 'test-bot-token'},
                'x': {
                    'enabled': True,
                    'client_secret': 'test-client-secret',
                    'refresh_token': 'test-refresh',
                },
            }
        )
        logger = MagicMock()
        config.log(logger)
        output = '\n'.join(call.args[0] for call in logger.info.call_args_list)
        self.assertIn('Digest enabled', output)
        self.assertIn('Digest model: test-model', output)
        self.assertIn('Images disabled', output)
        self.assertIn('Telegram enabled', output)
        self.assertIn('X enabled', output)
        for secret in (
            'test-api-key',
            'test-bot-token',
            'test-client-secret',
            'test-refresh',
        ):
            self.assertNotIn(secret, output)

    def test_load_validates_dependencies_without_modifying_env(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '.env'
            text = 'LLM_ENABLED=true\nX_ENABLED=true\n'
            path.write_text(text)
            with patch.dict(os.environ, {}, clear=True):
                with self.assertRaisesRegex(ValueError, 'X requires images'):
                    Config.load(path)
            self.assertEqual(path.read_text(), text)
