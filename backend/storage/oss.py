import datetime
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import oss2
from sqlalchemy import select

from backend.config import Config
from backend.db.models import File
from backend.storage.local import IMAGE_NAMES


SIGNED_URL_SECONDS = 7 * 24 * 60 * 60
SIGNED_URL_REFRESH = datetime.timedelta(hours=1)


def join_oss_key(date: str, name: str) -> str:
    path = '/'.join(date.split('-'))
    return f'{path}/{name}'


def create_bucket(config: Config) -> oss2.Bucket:
    auth = oss2.AuthV4(config.oss.access_key_id, config.oss.access_key_secret)
    return oss2.Bucket(
        auth,
        config.oss.endpoint,
        config.oss.bucket_name,
        is_cname=config.oss.is_cname,
        region=config.oss.region,
    )


def signed_url(database, file, config, endpoint, now):
    address = endpoint.rstrip('/') + '/' + quote(file.object_key, safe='/')
    credential = f'{config.access_key_id}/'

    def reusable(record):
        expires = record.signed_url_expires_at
        if not record.signed_url or expires is None:
            return False
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=datetime.UTC)
        url = urlsplit(record.signed_url)
        params = parse_qs(url.query)
        return (
            expires > now + SIGNED_URL_REFRESH
            and url._replace(query='', fragment='').geturl() == address
            and params.get('x-oss-credential', [''])[0].startswith(credential)
            and f'/{config.region}/oss/'
            in params.get('x-oss-credential', [''])[0]
        )

    if reusable(file):
        return file.signed_url
    # Recheck under a row lock so concurrent readers share one URL.
    file = database.scalar(
        select(File)
        .where(File.id == file.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if reusable(file):
        return file.signed_url
    expires = (now + datetime.timedelta(seconds=SIGNED_URL_SECONDS)).replace(
        microsecond=0
    )
    cache_expires = expires - datetime.timedelta(minutes=5)
    bucket = oss2.Bucket(
        oss2.AuthV4(config.access_key_id, config.access_key_secret),
        endpoint,
        config.bucket_name,
        is_cname=True,
        region=config.region,
    )
    file.signed_url = bucket.sign_url(
        'GET',
        file.object_key,
        SIGNED_URL_SECONDS,
        headers={'Host': urlsplit(endpoint).netloc},
        params={
            'response-cache-control': 'public, must-revalidate',
            'response-expires': format_datetime(cache_expires, usegmt=True),
        },
        slash_safe=True,
        additional_headers={'host'},
    )
    file.signed_url_expires_at = expires
    database.flush()
    return file.signed_url


def upload(repository, config, daily, images=False, replace=False):
    bucket = create_bucket(config)
    existing = repository.stored_files(daily.date)
    if images:
        paths = {
            filename: (name, Path(daily.dir_path) / 'images' / filename)
            for name, filename in IMAGE_NAMES
            if name != 'commentary' or daily.data.images.commentary
        }
    else:
        paths = {
            daily.merged_pdf_name: ('pdf', Path(daily.merged_pdf_path)),
            daily.pages_zip_name: ('zip', Path(daily.pages_zip_path)),
        }
    for filename, (name, path) in paths.items():
        key = join_oss_key(
            daily.data.date,
            f'images/{filename}' if images else filename,
        )
        if not replace and name in existing:
            # Verify registered objects too; remote loss must not be skipped.
            if bucket.object_exists(existing[name]):
                registered = bucket.head_object(existing[name])
                if registered.content_length == path.stat().st_size:
                    repository.file(
                        daily,
                        name,
                        path,
                        existing[name],
                        registered.headers.get(
                            'x-oss-storage-class', 'Standard'
                        ),
                    )
                    continue
        metadata = (
            bucket.head_object(key) if bucket.object_exists(key) else None
        )
        uploaded = (
            replace
            or metadata is None
            or metadata.content_length != path.stat().st_size
        )
        if uploaded:
            bucket.put_object_from_file(key, str(path))
            metadata = bucket.head_object(key)
        storage_class = metadata.headers.get('x-oss-storage-class', 'Standard')
        repository.file(
            daily, name, path, key, storage_class, replaced=uploaded
        )
