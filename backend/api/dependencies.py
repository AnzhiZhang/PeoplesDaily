from fastapi import Depends, HTTPException, Request
from sqlalchemy import select

from backend.db.models import Session, User
from backend.db.session import utcnow
from backend.services.accounts import SESSION_COOKIE, token_hash


def public_user(user):
    return {
        **{
            key: getattr(user, key)
            for key in (
                'id',
                'email',
                'nickname',
                'is_admin',
                'email_subscribed',
            )
        },
        'email_verified': user.email_verified_at is not None,
    }


def session(request: Request):
    with request.app.state.sessions() as database:
        yield database


def current_user(request: Request, database=Depends(session)):
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 128:
        return None
    return database.scalar(
        select(User)
        .join(
            Session,
            Session.user_id == User.id,
        )
        .where(
            Session.token_hash == token_hash(token),
            Session.expires_at > utcnow(),
            User.is_active.is_(True),
        )
    )


def authenticated(user=Depends(current_user)):
    if user is None:
        raise HTTPException(401, '请先登录')
    return user


def administrator(user=Depends(authenticated)):
    if not user.is_admin:
        raise HTTPException(403, '需要管理员权限')
    return user
