import os
from logging import Logger
from pathlib import Path
from typing import Optional

from dotenv.parser import parse_stream
from pydantic import BaseModel, Field, ValidationError

ENV_FILE = Path(__file__).resolve().parents[1] / '.env'
ENV_PREFIXES = {
    'turnstile': 'TURNSTILE',
    'digest': 'LLM',
    'images': 'IMAGES',
    'oss': 'OSS',
    'email': 'EMAIL',
    'telegram': 'TELEGRAM',
    'x': 'X',
}


def parse_environment(source) -> dict:
    values = {}
    for item in parse_stream(source):
        if item.error:
            raise ValueError(f'Invalid env syntax at line {item.original.line}')
        if item.key is None or item.value is None:
            continue
        raw = item.original.string.split('=', 1)[-1].lstrip()
        # Compose uses $$ for a literal dollar outside single quotes.
        values[item.key] = (
            item.value if raw.startswith("'") else item.value.replace('$$', '$')
        )
    return values


def read_environment(path: str | Path) -> dict:
    path = Path(path)
    if not path.is_file():
        return {}
    with path.open(encoding='utf-8') as source:
        return parse_environment(source)


def load_environment(path: Path = ENV_FILE) -> None:
    for name, value in read_environment(path).items():
        os.environ.setdefault(name, value)


def environment_fields(model):
    fields = {}
    for name, field in model.model_fields.items():
        if name in ENV_PREFIXES:
            for key in field.annotation.model_fields:
                fields[f'{ENV_PREFIXES[name]}_{key.upper()}'] = (name, key)
        else:
            fields[name.upper()] = (name,)
    return fields


class TurnstileConfigSection(BaseModel):
    site_key: str = ''
    secret_key: str = Field(default='', repr=False)


class DigestConfigSection(BaseModel):
    enabled: bool = False
    base_url: str = ''
    api_key: str = ''
    model: str = ''


class ImagesConfigSection(BaseModel):
    enabled: bool = False


class OSSConfigSection(BaseModel):
    enabled: bool = False
    access_key_id: str = ''
    access_key_secret: str = ''
    endpoint: str = ''
    bucket_name: str = ''
    is_cname: bool = False
    region: str = ''
    pretty_endpoint: Optional[str] = None


class EmailConfigSection(BaseModel):
    enabled: bool = False
    smtp_server: str = ''
    smtp_port: int = 0
    smtp_use_ssl: bool = False
    smtp_user: str = ''
    smtp_password: str = ''
    sender: str = ''
    with_attachment: bool = False


class TelegramConfigSection(BaseModel):
    enabled: bool = False
    bot_token: str = ''
    channel_id: int = 0
    discussion_chat_id: int = 0


class XConfigSection(BaseModel):
    enabled: bool = False
    username: str = ''
    client_id: str = ''
    client_secret: str = Field(default='', repr=False)
    refresh_token: str = Field(default='', repr=False)


class Config(BaseModel):
    cron_enabled: bool = True
    debug: bool = False
    local_retention_days: int = Field(default=0, ge=0)

    turnstile: TurnstileConfigSection = Field(
        default_factory=TurnstileConfigSection
    )
    digest: DigestConfigSection = Field(default_factory=DigestConfigSection)
    images: ImagesConfigSection = Field(default_factory=ImagesConfigSection)
    oss: OSSConfigSection = Field(default_factory=OSSConfigSection)
    email: EmailConfigSection = Field(default_factory=EmailConfigSection)
    telegram: TelegramConfigSection = Field(
        default_factory=TelegramConfigSection
    )
    x: XConfigSection = Field(default_factory=XConfigSection)

    @classmethod
    def load(cls, path: str | Path = ENV_FILE) -> 'Config':
        # process environment takes precedence over the env file
        values = {
            **read_environment(path),
            **os.environ,
        }
        data = {}
        for variable, names in environment_fields(cls).items():
            value = values.get(variable)
            if value is None or value == '':
                continue
            if len(names) == 1:
                data[names[0]] = value
            else:
                data.setdefault(names[0], {})[names[1]] = value

        # report field names without exposing configuration values
        try:
            config = cls.model_validate(data)
        except ValidationError as error:
            invalid = {
                '_'.join(str(part) for part in item['loc'])
                for item in error.errors(include_input=False)
            }
            raise ValueError(
                'Invalid configuration fields: ' + ', '.join(sorted(invalid))
            ) from None
        config.validate()
        return config

    def validate(self) -> None:
        if bool(self.turnstile.site_key) != bool(self.turnstile.secret_key):
            raise ValueError(
                'TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY '
                'must be set together'
            )

        # check task dependencies
        if self.images.enabled and not self.digest.enabled:
            raise ValueError('Images requires digest.enabled to be true')
        if self.telegram.enabled and not self.images.enabled:
            raise ValueError('Telegram requires images.enabled to be true')
        if self.x.enabled and not self.images.enabled:
            raise ValueError('X requires images.enabled to be true')

    def log(self, logger: Logger) -> None:
        def log_enabled(name: str, enabled: bool) -> None:
            logger.info(f'{name} {"enabled" if enabled else "disabled"}')

        # log digest config
        log_enabled('Digest', self.digest.enabled)
        if self.digest.enabled:
            logger.info(f'Digest model: {self.digest.model}')

        # log images config
        log_enabled('Images', self.images.enabled)

        # log oss config
        log_enabled('OSS', self.oss.enabled)

        # log email config
        log_enabled('Email', self.email.enabled)

        # log telegram config
        log_enabled('Telegram', self.telegram.enabled)

        # log x config
        log_enabled('X', self.x.enabled)
