from sqlalchemy import select

from backend.db.models import File, Images


def file_inventory(db, issue, files=None, images=None):
    if files is None:
        images = db.scalar(select(Images).where(Images.issue_id == issue.id))
        files = {
            file.id: file
            for file in db.scalars(
                select(File).where(File.issue_id == issue.id)
            )
        }
    expected = [
        ('pdf', '报纸 PDF', issue.pdf_file_id),
        ('zip', '版面 ZIP', issue.zip_file_id),
    ]
    if images is not None:
        expected.extend(
            [
                ('frontpage', '头版图片', images.frontpage_file_id),
                ('highlights', '要闻图片', images.highlights_file_id),
            ]
        )
        if images.content.get('commentary'):
            expected.append(
                ('commentary', '评论图片', images.commentary_file_id)
            )
    identifiers = [value for _, _, value in expected if value is not None]
    items = []
    for role, label, identifier in expected:
        file = files.get(identifier)
        if identifier is None:
            state = 'missing'
        elif (
            file is None
            or file.size_bytes <= 0
            or identifiers.count(identifier) > 1
        ):
            state = 'invalid'
        else:
            state = 'registered'
        items.append(
            {
                'role': role,
                'label': label,
                'state': state,
                'id': identifier,
                'object_key': file.object_key if file else None,
                'size_bytes': file.size_bytes if file else None,
                'storage_class': file.storage_class if file else None,
            }
        )
    missing = sum(item['state'] != 'registered' for item in items)
    referenced = {identifier for _, _, identifier in expected}
    return {
        'complete': missing == 0,
        'missing': missing,
        'expected': len(items),
        'images_enabled': images is not None,
        'items': items,
        'unreferenced': [
            {
                'id': file.id,
                'object_key': file.object_key,
                'size_bytes': file.size_bytes,
                'storage_class': file.storage_class,
            }
            for file in files.values()
            if file.id not in referenced
        ],
    }
