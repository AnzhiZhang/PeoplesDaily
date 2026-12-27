import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import String, cast, func, or_, select

from backend.config import Config
from backend.db.models import (
    AccessLog,
    File,
    Issue,
    Publication,
    Run,
    RunStep,
    User,
)
from backend.db.repository import Repository
from backend.db.session import utcnow
from backend.services.integrity import file_inventory
from backend.services.statistics import SHANGHAI, report
from backend.tasks.scheduler import ACTIVE, create_run, task_steps

from .dependencies import administrator, public_user, session


def fields(record, *names):
    return {name: getattr(record, name) for name in names}


class RunRequest(BaseModel):
    date: datetime.date
    mode: Literal['missing', 'verify', 'replace'] = 'missing'
    steps: list[Literal['digest', 'images', 'oss']] | None = None
    regenerate: list[Literal['download', 'digest', 'images']] = Field(
        default_factory=list
    )
    publish: list[Literal['email', 'telegram', 'x']] = Field(
        default_factory=list
    )
    republish: bool = False
    confirm: bool = False
    max_attempts: int = Field(default=3, ge=1, le=10)


class UserUpdate(BaseModel):
    is_admin: bool
    is_active: bool
    email_subscribed: bool


class Reconcile(BaseModel):
    status: Literal['sent', 'pending']
    results: dict
    confirm: bool


router = APIRouter(prefix='/api/admin', dependencies=[Depends(administrator)])


class CostOptions(BaseModel):
    package_gb: float = Field(default=0, ge=0, le=1_000_000)
    package_yearly_price: float = Field(default=0, ge=0, le=1_000_000)
    free_standard_gb: float = Field(default=0, ge=0, le=1_000_000)
    free_outbound_gb: float = Field(default=0, ge=0, le=1_000_000)


@router.get('/dashboard')
def dashboard(costs: CostOptions = Depends(), db=Depends(session)):
    return report(db, **costs.model_dump())


@router.get('/analytics')
def analytics(
    days: int = Query(30, ge=1, le=3660),
    storage_days: int = Query(30, ge=0, le=3650),
    costs: CostOptions = Depends(),
    db=Depends(session),
):
    return report(db, days, storage_days=storage_days, **costs.model_dump())


@router.get('/access-logs')
def access_logs(
    offset: int = Query(0, ge=0),
    limit: int = Query(8, ge=1, le=100),
    start: datetime.date | None = None,
    end: datetime.date | None = None,
    issue_date: datetime.date | None = None,
    search: str = Query('', max_length=200),
    method: Literal['GET', 'HEAD'] | None = None,
    storage_class: Literal['Standard', 'IA', 'Archive', 'ColdArchive']
    | None = None,
    db=Depends(session),
):
    if start and end and start > end:
        raise HTTPException(422, '起始日期不能晚于结束日期')
    conditions = []
    if start:
        conditions.append(
            AccessLog.accessed_at
            >= datetime.datetime.combine(
                start, datetime.time(), SHANGHAI
            ).astimezone(datetime.UTC)
        )
    if end:
        conditions.append(
            AccessLog.accessed_at
            < datetime.datetime.combine(
                end + datetime.timedelta(days=1), datetime.time(), SHANGHAI
            ).astimezone(datetime.UTC)
        )
    if issue_date:
        conditions.append(Issue.date == issue_date)
    if method:
        conditions.append(AccessLog.method == method)
    if storage_class:
        conditions.append(AccessLog.storage_class == storage_class)
    if search.strip():
        conditions.append(
            or_(
                User.email.icontains(search.strip(), autoescape=True),
                cast(AccessLog.ip_address, String).contains(
                    search.strip(), autoescape=True
                ),
            )
        )
    query = (
        select(
            AccessLog, User.email, Issue.date, File.object_key, File.size_bytes
        )
        .join(File, AccessLog.file_id == File.id)
        .join(Issue, File.issue_id == Issue.id)
        .outerjoin(User, AccessLog.user_id == User.id)
        .where(*conditions)
    )
    records = db.execute(
        query.order_by(AccessLog.id.desc()).offset(offset).limit(limit)
    ).all()
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    return {
        'total': total,
        'items': [
            fields(
                record,
                'id',
                'accessed_at',
                'method',
                'storage_class',
                'ip_address',
                'user_agent',
                'referer',
            )
            | {
                'email': email,
                'date': date,
                'object_key': object_key,
                'size_bytes': size_bytes,
            }
            for record, email, date, object_key, size_bytes in records
        ],
    }


@router.get('/scheduler')
def scheduler(
    request: Request,
):
    worker = getattr(request.app.state, 'worker', None)
    return {
        'schedule_enabled': bool(worker and worker.config.cron_enabled),
        'steps': sorted(task_steps(worker.config, {})) if worker else [],
        'channels': [
            name
            for name in ('email', 'telegram', 'x')
            if worker and getattr(worker.config, name).enabled
        ],
        'timezone': 'Asia/Shanghai',
        'hour': 6,
        'minute': 0,
        'misfire_grace_seconds': 900,
    }


@router.get('/runs')
def runs(
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    start: datetime.date | None = None,
    end: datetime.date | None = None,
    status: Literal[
        'queued', 'running', 'retry_wait', 'completed', 'failed', 'cancelled'
    ]
    | None = None,
    db=Depends(session),
):
    if start and end and start > end:
        raise HTTPException(422, '起始日期不能晚于结束日期')
    conditions = []
    if start:
        conditions.append(Run.date >= start)
    if end:
        conditions.append(Run.date <= end)
    if status:
        conditions.append(Run.status == status)
    rows = db.scalars(
        select(Run)
        .where(*conditions)
        .order_by(Run.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return {
        'total': db.scalar(select(func.count(Run.id)).where(*conditions)),
        'items': [
            fields(
                run,
                'id',
                'date',
                'mode',
                'trigger_type',
                'status',
                'attempts',
                'max_attempts',
                'error',
                'created_at',
                'started_at',
                'finished_at',
                'retry_at',
                'options',
            )
            for run in rows
        ],
    }


@router.post('/runs', status_code=201)
def enqueue(request: Request, values: RunRequest):
    if values.mode == 'verify' and (
        values.steps or values.regenerate or values.publish or values.republish
    ):
        raise HTTPException(400, '校验任务不能生成、上传或发布内容')
    if (
        values.mode == 'replace' or values.republish or values.regenerate
    ) and not values.confirm:
        raise HTTPException(400, '覆盖、重新生成或重新发布需要确认')
    if values.republish and not values.publish:
        raise HTTPException(400, '请选择重新发布的渠道')
    options = values.model_dump(
        exclude={'date', 'mode', 'max_attempts', 'confirm'}
    )
    worker = getattr(request.app.state, 'worker', None)
    config = worker.config if worker else Config.load()
    try:
        task_steps(config, options)
        for channel in values.publish:
            if not getattr(config, channel).enabled:
                raise ValueError('所选发布渠道未启用')
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    try:
        identifier = create_run(
            request.app.state.sessions,
            values.date,
            mode=values.mode,
            options=options,
            max_attempts=values.max_attempts,
        )
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    return {'id': identifier}


@router.get('/runs/{identifier}')
def run_detail(identifier: int, db=Depends(session)):
    run = db.get(Run, identifier)
    if not run:
        raise HTTPException(404)
    return {
        **fields(
            run, 'id', 'date', 'mode', 'status', 'error', 'attempts', 'options'
        ),
        'steps': [
            fields(
                step,
                'id',
                'name',
                'attempt',
                'status',
                'error',
                'log',
                'started_at',
                'finished_at',
            )
            for step in db.scalars(
                select(RunStep)
                .where(RunStep.run_id == identifier)
                .order_by(RunStep.id)
            )
        ],
    }


@router.post('/runs/{identifier}/cancel')
def cancel(identifier: int, db=Depends(session)):
    run = db.get(Run, identifier)
    if not run:
        raise HTTPException(404)
    if run.status not in ACTIVE:
        raise HTTPException(409, '该任务已结束')
    run.cancel_requested_at = utcnow()
    if run.status != 'running':
        run.status = 'cancelled'
        run.finished_at = utcnow()
    db.commit()
    return {'ok': True}


@router.post('/runs/{identifier}/retry', status_code=201)
def retry(request: Request, identifier: int, db=Depends(session)):
    run = db.get(Run, identifier)
    if not run:
        raise HTTPException(404)
    if run.status not in ('failed', 'cancelled'):
        raise HTTPException(409, '只有失败或已取消的任务可以重试')
    try:
        new_id = create_run(
            request.app.state.sessions,
            run.date,
            mode=run.mode,
            options={**run.options, 'republish': False},
            retry_of=run.id,
            max_attempts=run.max_attempts,
        )
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    return {'id': new_id}


@router.get('/users')
def users(
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    search: str = Query('', max_length=320),
    db=Depends(session),
):
    condition = User.email.ilike('%' + search + '%')
    return {
        'total': db.scalar(select(func.count(User.id)).where(condition)),
        'items': [
            public_user(user) | {'is_active': user.is_active}
            for user in db.scalars(
                select(User)
                .where(condition)
                .order_by(User.id)
                .offset(offset)
                .limit(limit)
            )
        ],
    }


@router.patch('/users/{identifier}')
def update_user(
    identifier: int,
    values: UserUpdate,
    actor=Depends(administrator),
    db=Depends(session),
):
    user = db.get(User, identifier)
    if not user:
        raise HTTPException(404)
    if actor.id == user.id and (not values.is_admin or not values.is_active):
        raise HTTPException(400, '不能停用自己或移除自己的管理员权限')
    if values.email_subscribed and user.email_verified_at is None:
        raise HTTPException(400, '用户验证邮箱后才能开启邮件订阅')
    if not values.is_active:
        from .security import revoke_email_tokens, revoke_sessions

        revoke_sessions(db, user.id)
        revoke_email_tokens(db, user.id)
    user.is_admin = values.is_admin
    user.is_active = values.is_active
    user.email_subscribed = values.email_subscribed
    db.commit()
    return public_user(user) | {'is_active': user.is_active}


@router.get('/issues/{date}/files')
def files(date: datetime.date, db=Depends(session)):
    issue = db.scalar(select(Issue).where(Issue.date == date))
    if not issue:
        raise HTTPException(404)
    return file_inventory(db, issue)


@router.get('/issues/{date}/publications')
def publications(date: datetime.date, db=Depends(session)):
    return [
        fields(item, 'channel', 'status', 'results', 'sent_at')
        for item in db.scalars(
            select(Publication).join(Issue).where(Issue.date == date)
        )
    ]


@router.post('/issues/{date}/publications/{channel}/reconcile')
def reconcile(
    request: Request,
    date: datetime.date,
    channel: Literal['email', 'telegram', 'x'],
    values: Reconcile,
):
    repository = Repository(request.app.state.sessions)
    with request.app.state.sessions() as db:
        if not repository.issue(db, date):
            raise HTTPException(404)
        if db.scalar(
            select(Run.id).where(Run.date == date, Run.status.in_(ACTIVE))
        ):
            raise HTTPException(409, '请先取消或等待该日期任务结束')
    if not values.confirm:
        raise HTTPException(400, '请先核对外部投递结果并确认')
    if (
        values.status == 'sent'
        and channel == 'x'
        and not str(values.results.get('post_id', '')).isdigit()
    ):
        raise HTTPException(400, '请提供有效的 X 帖子 ID')
    repository.save_publication(date, channel, values.status, values.results)
    return {'ok': True}
