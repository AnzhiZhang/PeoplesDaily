from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
)
from pydantic import EmailStr, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from backend.db.models import Session, User
from backend.services.accounts import (
    SESSION_AGE,
    SESSION_COOKIE,
    create_session,
    issue_email_token,
    passwords,
    token_hash,
)

from .accounts import accounts_mail_config, queue_verification
from .dependencies import public_user, session
from .turnstile import Challenge, verify_turnstile

router = APIRouter()
dummy_hash = passwords.hash('unused-login-timing-placeholder')


class Login(Challenge):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)


class Registration(Challenge):
    email: EmailStr = Field(max_length=320)
    password: str = Field(min_length=15, max_length=256)


@router.get('/api/auth/turnstile')
def turnstile_config(request: Request):
    return {'site_key': request.app.state.turnstile.site_key}


@router.post('/api/auth/register', status_code=201)
def register(
    request: Request,
    values: Registration,
    tasks: BackgroundTasks,
    database=Depends(session),
):
    verify_turnstile(request, values.turnstile_token, 'register')
    email = str(values.email).strip().lower()
    if database.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, '该邮箱已注册，请直接登录')
    mail = accounts_mail_config(request.app)
    user = User(email=email, password_hash=passwords.hash(values.password))
    database.add(user)
    try:
        database.flush()
        token = issue_email_token(database, user, 'verify')
        database.commit()
    except IntegrityError:
        database.rollback()
        raise HTTPException(409, '该邮箱已注册，请直接登录') from None
    queue_verification(
        tasks, mail, user.email, token, request.app.state.public_url
    )
    return {'ok': True}


@router.post('/api/auth/login')
def login(
    request: Request,
    values: Login,
    response: Response,
    database=Depends(session),
):
    verify_turnstile(request, values.turnstile_token, 'login')
    user = database.scalar(
        select(User)
        .where(User.email == values.email.strip().lower())
        .with_for_update()
    )
    valid, replacement = passwords.verify_and_update(
        values.password, user.password_hash if user else dummy_hash
    )
    if not user or not valid or not user.is_active:
        raise HTTPException(401, '邮箱或密码错误')
    if replacement:
        user.password_hash = replacement
    token = create_session(database, user)
    database.commit()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_AGE.total_seconds()),
        httponly=True,
        samesite='lax',
        secure=request.app.state.public_url.startswith('https://'),
        path='/',
    )
    response.headers['Cache-Control'] = 'no-store'
    return public_user(user)


@router.post('/api/auth/logout')
def logout(request: Request, response: Response, database=Depends(session)):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        database.execute(
            delete(Session).where(
                Session.token_hash == token_hash(token),
            )
        )
        database.commit()
    response.delete_cookie(SESSION_COOKIE, path='/')
    return {'ok': True}
