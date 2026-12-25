import datetime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select, text

from backend.db.models import Run

ACTIVE = ('queued', 'running', 'retry_wait')
BEIJING = ZoneInfo('Asia/Shanghai')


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
        return run.id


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
