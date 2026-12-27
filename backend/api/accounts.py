import logging
from urllib.parse import urlencode

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
)
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.channels.email import send_mail
from backend.config import Config
from backend.db.models import User
from backend.db.session import utcnow
from backend.services.accounts import (
    SESSION_COOKIE,
    consume_email_token,
    issue_email_token,
    passwords,
    revoke_email_tokens,
    revoke_sessions,
)

from .dependencies import authenticated, public_user, session
from .turnstile import Challenge, verify_turnstile

logger = logging.getLogger(__name__)


class EmailRequest(Challenge):
    email: EmailStr


class ResetPassword(BaseModel):
    token: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=15, max_length=256)


class ChangeEmail(BaseModel):
    email: EmailStr
    current_password: str = Field(min_length=1, max_length=256)


class VerifyEmail(BaseModel):
    token: str = Field(min_length=1, max_length=128)


def notify(config, email, subject, body, nickname=None):
    try:
        send_mail(config, email, subject, body, recipient_name=nickname)
    except Exception as error:
        logger.error('Account email failed: %s', type(error).__name__)


def accounts_mail_config(app):
    worker = getattr(app.state, 'worker', None)
    try:
        config = worker.config if worker else Config.load()
    except (ValueError, OSError):
        raise HTTPException(503, '邮件服务配置尚未完成') from None
    if not config.email.smtp_server or not config.email.sender:
        raise HTTPException(503, '邮件服务尚未配置')
    return config.email


def queue_verification(
    tasks, config, email, token, public_url, nickname=None
):
    link = (
        public_url.rstrip('/') + '/verify-email#' + urlencode({'token': token})
    )
    tasks.add_task(
        notify,
        config,
        email,
        '验证账号邮箱',
        '请在 24 小时内打开链接验证邮箱：\n' + link,
        nickname=nickname,
    )


router = APIRouter()


class Profile(BaseModel):
    nickname: str | None = Field(default=None, max_length=80)
    email_subscribed: bool


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=15, max_length=256)


@router.post('/api/auth/resend-verification')
def resend_verification(
    request: Request,
    values: EmailRequest,
    tasks: BackgroundTasks,
    db=Depends(session),
):
    verify_turnstile(request, values.turnstile_token, 'resend_verification')
    config = accounts_mail_config(request.app)
    user = db.scalar(
        select(User)
        .where(
            User.email == str(values.email).lower(),
            User.is_active.is_(True),
        )
        .with_for_update()
    )
    if user and user.email_verified_at is None:
        token = issue_email_token(db, user, 'verify')
        db.commit()
        queue_verification(
            tasks, config, user.email, token, request.app.state.public_url,
            user.nickname,
        )
    return {'ok': True}


@router.post('/api/auth/verify-email')
def verify_email(values: VerifyEmail, db=Depends(session)):
    user, _ = consume_email_token(db, values.token, 'verify')
    user.email_verified_at = utcnow()
    db.commit()
    return public_user(user)


@router.post('/api/auth/password-reset')
def request_reset(
    request: Request,
    values: EmailRequest,
    tasks: BackgroundTasks,
    db=Depends(session),
):
    verify_turnstile(request, values.turnstile_token, 'password_reset')
    config = accounts_mail_config(request.app)
    user = db.scalar(
        select(User)
        .where(
            User.email == str(values.email).lower(),
            User.is_active.is_(True),
        )
        .with_for_update()
    )
    if user:
        token = issue_email_token(db, user, 'reset')
        db.commit()
        link = (
            request.app.state.public_url.rstrip('/')
            + '/reset-password#'
            + urlencode({'token': token})
        )
        tasks.add_task(
            notify,
            config,
            user.email,
            '重置账号密码',
            '请在 30 分钟内打开链接重置密码：\n' + link,
            nickname=user.nickname,
        )
    return {'ok': True}


@router.post('/api/auth/password-reset/confirm')
def reset_password(
    values: ResetPassword, response: Response, db=Depends(session)
):
    user, _ = consume_email_token(db, values.token, 'reset')
    user.password_hash = passwords.hash(values.new_password)
    revoke_sessions(db, user.id)
    revoke_email_tokens(db, user.id)
    db.commit()
    response.delete_cookie(SESSION_COOKIE, path='/')
    return {'ok': True}


@router.post('/api/auth/email-change')
def request_email(
    request: Request,
    values: ChangeEmail,
    tasks: BackgroundTasks,
    user=Depends(authenticated),
    db=Depends(session),
):
    db.refresh(user, with_for_update=True)
    if not passwords.verify(values.current_password, user.password_hash):
        raise HTTPException(400, '当前密码错误')
    email = str(values.email).lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, '该邮箱已被使用')
    config = accounts_mail_config(request.app)
    token = issue_email_token(db, user, 'email_change', email=email)
    db.commit()
    link = (
        request.app.state.public_url.rstrip('/')
        + '/confirm-email#'
        + urlencode({'token': token})
    )
    tasks.add_task(
        notify,
        config,
        email,
        '确认修改邮箱',
        '请在 30 分钟内打开链接确认新邮箱：\n' + link,
        nickname=user.nickname,
    )
    return {'ok': True}


@router.post('/api/auth/email-change/confirm')
def confirm_email(values: VerifyEmail, response: Response, db=Depends(session)):
    user, token = consume_email_token(db, values.token, 'email_change')
    user.email = token.email
    user.email_verified_at = utcnow()
    revoke_sessions(db, user.id)
    revoke_email_tokens(db, user.id)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, '该邮箱已被使用') from None
    response.delete_cookie(SESSION_COOKIE, path='/')
    return public_user(user)


@router.get('/api/me')
def me(request: Request, user=Depends(authenticated)):
    return public_user(user)


@router.patch('/api/me')
def update_profile(
    request: Request,
    values: Profile,
    user=Depends(authenticated),
    database=Depends(session),
):
    if values.email_subscribed and user.email_verified_at is None:
        raise HTTPException(403, '请先验证邮箱，再开启邮件订阅')
    user.nickname = (
        (values.nickname.strip() or None) if values.nickname else None
    )
    user.email_subscribed = values.email_subscribed
    database.commit()
    return public_user(user)


@router.post('/api/me/unsubscribe')
def unsubscribe(user=Depends(authenticated), database=Depends(session)):
    user.email_subscribed = False
    database.commit()
    return public_user(user)


@router.post('/api/me/password')
def change_password(
    request: Request,
    values: PasswordChange,
    response: Response,
    user=Depends(authenticated),
    database=Depends(session),
):
    database.refresh(user, with_for_update=True)
    if not passwords.verify(values.current_password, user.password_hash):
        raise HTTPException(400, '当前密码错误')
    user.password_hash = passwords.hash(values.new_password)
    revoke_sessions(database, user.id)
    revoke_email_tokens(database, user.id)
    database.commit()
    response.delete_cookie('archive_session', path='/')
    return {'ok': True}
