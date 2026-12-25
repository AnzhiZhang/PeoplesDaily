import datetime
import hashlib
import secrets

from pwdlib import PasswordHash
from sqlalchemy import delete, select, update

from backend.db.models import EmailToken, Session, User
from backend.db.session import utcnow
from backend.exceptions import AccountError

passwords = PasswordHash.recommended()
SESSION_COOKIE = 'archive_session'
SESSION_AGE = datetime.timedelta(days=7)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def purge_expired(database, user_id):
    now = utcnow()
    database.execute(
        delete(Session)
        .where(
            Session.user_id == user_id,
            Session.expires_at <= now,
        )
        .execution_options(synchronize_session=False)
    )
    database.execute(
        delete(EmailToken)
        .where(
            EmailToken.user_id == user_id,
            EmailToken.expires_at <= now,
        )
        .execution_options(synchronize_session=False)
    )


def create_session(database, user):
    purge_expired(database, user.id)
    token = secrets.token_urlsafe(32)
    database.add(
        Session(
            user_id=user.id,
            token_hash=token_hash(token),
            expires_at=utcnow() + SESSION_AGE,
        )
    )
    return token


def revoke_sessions(database, user_id):
    database.execute(
        delete(Session)
        .where(
            Session.user_id == user_id,
        )
        .execution_options(synchronize_session=False)
    )


def revoke_email_tokens(database, user_id):
    database.execute(
        update(EmailToken)
        .where(
            EmailToken.user_id == user_id,
            EmailToken.used_at.is_(None),
        )
        .values(used_at=utcnow())
        .execution_options(synchronize_session=False)
    )


def issue_email_token(database, user, purpose, email=None):
    if purpose not in ('verify', 'reset', 'email_change'):
        raise ValueError('Unknown email token purpose')
    purge_expired(database, user.id)
    database.execute(
        update(EmailToken)
        .where(
            EmailToken.user_id == user.id,
            EmailToken.purpose == purpose,
            EmailToken.used_at.is_(None),
        )
        .values(used_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    token = secrets.token_urlsafe(32)
    lifetime = (
        datetime.timedelta(hours=24)
        if purpose == 'verify'
        else datetime.timedelta(minutes=30)
    )
    database.add(
        EmailToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=token_hash(token),
            email=email or user.email,
            expires_at=utcnow() + lifetime,
        )
    )
    return token


def consume_email_token(database, token, purpose):
    invalid = AccountError('链接无效、已使用或已过期，请重新申请')
    if not token or len(token) > 128:
        raise invalid
    identifier = database.scalar(
        select(EmailToken.user_id).where(
            EmailToken.token_hash == token_hash(token),
            EmailToken.purpose == purpose,
        )
    )
    if identifier is None:
        raise invalid
    user = database.scalar(
        select(User)
        .where(
            User.id == identifier,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    record = database.scalar(
        select(EmailToken)
        .where(
            EmailToken.token_hash == token_hash(token),
            EmailToken.purpose == purpose,
            EmailToken.used_at.is_(None),
            EmailToken.expires_at > utcnow(),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not record or not user or not user.is_active:
        raise invalid
    if purpose != 'email_change' and record.email != user.email:
        raise invalid
    record.used_at = utcnow()
    return user, record
