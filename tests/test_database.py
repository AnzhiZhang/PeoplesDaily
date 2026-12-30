import unittest
from unittest.mock import patch

from backend.db.session import create_database


class DatabaseConnectionTests(unittest.TestCase):
    def test_postgres_connections_have_network_failure_detection(self):
        with (
            patch('backend.db.session.load_environment'),
            patch('backend.db.session.sys.platform', 'linux'),
            patch('backend.db.session.create_engine') as create,
        ):
            create.return_value.dialect.name = 'postgresql'
            create_database('postgresql://reader:test@db.example/archive')
        options = create.call_args.kwargs['connect_args']
        self.assertEqual(options['connect_timeout'], 10)
        self.assertEqual(options['keepalives_idle'], 30)
        self.assertEqual(options['keepalives_interval'], 10)
        self.assertEqual(options['keepalives_count'], 3)
        self.assertEqual(options['tcp_user_timeout'], 60000)

    def test_explicit_url_parameters_keep_precedence(self):
        with (
            patch('backend.db.session.load_environment'),
            patch('backend.db.session.create_engine') as create,
        ):
            create.return_value.dialect.name = 'postgresql'
            create_database(
                'postgresql://reader:test@db.example/archive'
                '?connect_timeout=7&application_name=custom&keepalives_idle=90'
            )
        options = create.call_args.kwargs['connect_args']
        for key in ('connect_timeout', 'application_name', 'keepalives_idle'):
            self.assertNotIn(key, options)

    def test_non_linux_does_not_set_linux_tcp_timeout(self):
        with (
            patch('backend.db.session.load_environment'),
            patch('backend.db.session.sys.platform', 'darwin'),
            patch('backend.db.session.create_engine') as create,
        ):
            create.return_value.dialect.name = 'postgresql'
            create_database('postgresql://reader:test@db.example/archive')
        self.assertNotIn(
            'tcp_user_timeout', create.call_args.kwargs['connect_args']
        )

    def test_sqlite_keeps_its_existing_connection_settings(self):
        with patch('backend.db.session.load_environment'):
            engine, _ = create_database('sqlite://')
        self.addCleanup(engine.dispose)
        with engine.connect() as connection:
            self.assertEqual(connection.exec_driver_sql('SELECT 1').scalar(), 1)
