import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ID = BigInteger().with_variant(Integer, 'sqlite')
CONTENT = JSON().with_variant(JSONB, 'postgresql')


class Base(DeclarativeBase):
    pass


class Identity:
    id: Mapped[int] = mapped_column(ID, primary_key=True, sort_order=-1)


class Timestamps:
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), sort_order=1
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        sort_order=2,
    )


class Issue(Identity, Timestamps, Base):
    __tablename__ = 'issues'

    date: Mapped[datetime.date] = mapped_column(Date, unique=True)
    page_count: Mapped[int] = mapped_column(Integer)
    html_url: Mapped[str] = mapped_column(Text)
    pdf_file_id: Mapped[int | None] = mapped_column(
        ForeignKey('files.id', name='fk_issue_pdf', use_alter=True)
    )
    zip_file_id: Mapped[int | None] = mapped_column(
        ForeignKey('files.id', name='fk_issue_zip', use_alter=True)
    )


class Page(Identity, Timestamps, Base):
    __tablename__ = 'pages'
    __table_args__ = (UniqueConstraint('issue_id', 'page_number'),)

    issue_id: Mapped[int] = mapped_column(ForeignKey('issues.id'), index=True)
    page_number: Mapped[int] = mapped_column(SmallInteger)
    title: Mapped[str] = mapped_column(Text)
    html_url: Mapped[str] = mapped_column(Text)
    pdf_url: Mapped[str] = mapped_column(Text)


class Article(Identity, Timestamps, Base):
    __tablename__ = 'articles'

    page_id: Mapped[int] = mapped_column(ForeignKey('pages.id'), index=True)
    position: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    html_url: Mapped[str] = mapped_column(Text)
    content: Mapped[str | None] = mapped_column(Text)
    content_fetched_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )


class Digest(Identity, Timestamps, Base):
    __tablename__ = 'digests'

    issue_id: Mapped[int] = mapped_column(ForeignKey('issues.id'), unique=True)
    content: Mapped[dict] = mapped_column(CONTENT)


class Images(Identity, Timestamps, Base):
    __tablename__ = 'images'

    issue_id: Mapped[int] = mapped_column(ForeignKey('issues.id'), unique=True)
    intro: Mapped[str] = mapped_column(Text)
    content: Mapped[dict] = mapped_column(CONTENT)
    frontpage_file_id: Mapped[int | None] = mapped_column(
        ForeignKey('files.id')
    )
    highlights_file_id: Mapped[int | None] = mapped_column(
        ForeignKey('files.id')
    )
    commentary_file_id: Mapped[int | None] = mapped_column(
        ForeignKey('files.id')
    )


class File(Identity, Timestamps, Base):
    __tablename__ = 'files'

    issue_id: Mapped[int] = mapped_column(ForeignKey('issues.id'), index=True)
    object_key: Mapped[str] = mapped_column(Text, unique=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    storage_class: Mapped[str] = mapped_column(Text)
    signed_url: Mapped[str | None] = mapped_column(Text)
    signed_url_expires_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )


class Publication(Identity, Timestamps, Base):
    __tablename__ = 'publications'
    __table_args__ = (UniqueConstraint('issue_id', 'channel'),)

    issue_id: Mapped[int] = mapped_column(ForeignKey('issues.id'), index=True)
    channel: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default='pending')
    sent_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    results: Mapped[dict] = mapped_column(
        CONTENT, default=dict, server_default=text("'{}'")
    )


class Run(Identity, Timestamps, Base):
    __tablename__ = 'runs'

    date: Mapped[datetime.date] = mapped_column(Date, index=True)
    trigger_type: Mapped[str] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(Text, server_default='missing')
    status: Mapped[str] = mapped_column(
        Text, server_default='queued', index=True
    )
    options: Mapped[dict] = mapped_column(
        CONTENT, default=dict, server_default=text("'{}'")
    )
    attempts: Mapped[int] = mapped_column(Integer, server_default='0')
    max_attempts: Mapped[int] = mapped_column(Integer)
    retry_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    retry_of_id: Mapped[int | None] = mapped_column(ForeignKey('runs.id'))
    cancel_requested_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    started_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    heartbeat_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    finished_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    error: Mapped[str | None] = mapped_column(Text)


class RunStep(Identity, Timestamps, Base):
    __tablename__ = 'run_steps'

    run_id: Mapped[int] = mapped_column(ForeignKey('runs.id'), index=True)
    name: Mapped[str] = mapped_column(Text)
    attempt: Mapped[int] = mapped_column(Integer, server_default='1')
    status: Mapped[str] = mapped_column(Text, server_default='pending')
    started_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    finished_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    error: Mapped[str | None] = mapped_column(Text)
    log: Mapped[str | None] = mapped_column(Text)


class User(Identity, Timestamps, Base):
    __tablename__ = 'users'

    email: Mapped[str] = mapped_column(Text, unique=True)
    nickname: Mapped[str | None] = mapped_column(Text)
    email_verified_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    password_hash: Mapped[str] = mapped_column(Text)
    is_admin: Mapped[bool] = mapped_column(
        Boolean, server_default=text('false')
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, server_default=text('true')
    )
    email_subscribed: Mapped[bool] = mapped_column(
        Boolean, server_default=text('false')
    )


class Session(Identity, Base):
    __tablename__ = 'sessions'

    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    expires_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), sort_order=1
    )


class EmailToken(Identity, Base):
    __tablename__ = 'email_tokens'

    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    purpose: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    email: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    used_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), sort_order=1
    )


class AccessLog(Identity, Base):
    __tablename__ = 'access_logs'

    file_id: Mapped[int] = mapped_column(ForeignKey('files.id'), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'))
    accessed_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    method: Mapped[str] = mapped_column(Text, server_default='GET')
    storage_class: Mapped[str] = mapped_column(Text)
    ip_address: Mapped[str] = mapped_column(
        Text().with_variant(INET, 'postgresql')
    )
    user_agent: Mapped[str | None] = mapped_column(Text)
    referer: Mapped[str | None] = mapped_column(Text)
