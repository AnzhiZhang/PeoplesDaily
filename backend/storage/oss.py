from pathlib import Path

import oss2

from backend.config import Config
from backend.storage.local import IMAGE_NAMES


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
                    if name == 'zip':
                        bucket.put_object_acl(existing[name], 'private')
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
        content_type = (
            'image/png'
            if images
            else 'application/pdf'
            if name == 'pdf'
            else 'application/zip'
        )
        headers = {
            'Content-Type': content_type,
            'x-oss-storage-class': 'Standard',
        }
        if name == 'zip':
            headers['x-oss-object-acl'] = 'private'
        metadata = (
            bucket.head_object(key) if bucket.object_exists(key) else None
        )
        uploaded = (
            replace
            or metadata is None
            or metadata.content_length != path.stat().st_size
        )
        if uploaded:
            bucket.put_object_from_file(key, str(path), headers=headers)
        elif name == 'zip':
            bucket.put_object_acl(key, 'private')
        storage_class = (
            'Standard'
            if uploaded
            else metadata.headers.get('x-oss-storage-class', 'Standard')
        )
        repository.file(daily, name, path, key, storage_class)
