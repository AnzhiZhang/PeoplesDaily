import os
from pathlib import Path
from unittest.mock import patch

from backend import config


def isolate_config(test):
    read_environment = config.read_environment

    def read(path):
        if Path(path).absolute() == config.ENV_FILE:
            return {}
        return read_environment(path)

    test.enterContext(patch.dict(os.environ, {
        'CRON_ENABLED': 'false',
        'SITE_ORIGIN': 'http://localhost:8000',
    }, clear=True))
    test.enterContext(patch(
        'backend.config.read_environment', side_effect=read
    ))
