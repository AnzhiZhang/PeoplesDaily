import datetime
import hashlib
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select, text

from backend.db.models import Run

ACTIVE = ('queued', 'running', 'retry_wait')
BEIJING = ZoneInfo('Asia/Shanghai')


def task_steps(config, options):
    names = {'digest': '摘要', 'images': '图片', 'oss': 'OSS 上传'}
    enabled = {name for name in names if getattr(config, name).enabled}
    requested = options.get('steps')
    selected = enabled if requested is None else set(requested)
    for name in selected:
        if name not in names:
            raise ValueError('未知的任务步骤')
        if name not in enabled:
            raise ValueError(f'{names[name]}功能未启用')
    if 'images' in selected and 'digest' not in selected:
        raise ValueError('生成图片需要同时选择摘要步骤')
    for name in options.get('regenerate', []):
        if name != 'download' and name not in selected:
            raise ValueError('重新生成的内容必须包含在执行步骤中')
    return selected


def queue_signal(sessions):
    # Shared by API and scripts in the same container, without database polling.
    identity = str(sessions.kw['bind'].url).replace('-pooler.', '.')
    digest = hashlib.sha256(identity.encode()).hexdigest()
    return Path(tempfile.gettempdir()) / f'peoplesdaily-queue-{digest}'


def create_run(
    sessions,
    date,
    trigger='manual',
    mode='missing',
    options=None,
    retry_of=None,
    max_attempts=3,
):
    with sessions.begin() as db:
        if db.bind.dialect.name == 'postgresql':
            db.execute(
                text('SELECT pg_advisory_xact_lock(:key)'),
                {'key': date.toordinal()},
            )
        run = None
        if trigger == 'scheduled':
            run = db.scalar(
                select(Run).where(
                    Run.date == date,
                    Run.trigger_type == 'scheduled',
                )
            )
        if run is None:
            exists = db.scalar(
                select(Run.id).where(
                    Run.date == date,
                    Run.status.in_(ACTIVE),
                )
            )
            if exists:
                raise ValueError('该日期已有待执行或正在运行的任务')
            run = Run(
                date=date,
                trigger_type=trigger,
                mode=mode,
                options=options or {},
                retry_of_id=retry_of,
                max_attempts=max_attempts,
            )
            db.add(run)
            db.flush()
        identifier = run.id
    # Notify only after commit, so the worker cannot miss an uncommitted run.
    queue_signal(sessions).touch()
    return identifier


def create_scheduler(heartbeat, enqueue, enabled):
    scheduler = BackgroundScheduler(timezone=BEIJING)
    scheduler.add_job(
        heartbeat, 'interval', seconds=15, coalesce=True, max_instances=1
    )
    if enabled:
        scheduler.add_job(
            enqueue,
            'cron',
            hour=6,
            minute=0,
            misfire_grace_time=900,
            coalesce=True,
            max_instances=1,
        )
        if datetime.datetime.now(BEIJING).hour >= 6:
            enqueue()
    scheduler.start()
    return scheduler
