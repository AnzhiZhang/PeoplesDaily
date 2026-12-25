import datetime
import ipaddress
import logging
from typing import Literal
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select

from backend.config import Config
from backend.db.models import (
    AccessLog,
    Article,
    Digest,
    File,
    Images,
    Issue,
    Page,
)

from .dependencies import current_user, session

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get('/api/issues')
def issues(
    request: Request,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    start: datetime.date | None = None,
    end: datetime.date | None = None,
    database=Depends(session),
):
    if start and end and start > end:
        raise HTTPException(422, '起始日期不能晚于结束日期')
    conditions = []
    if start:
        conditions.append(Issue.date >= start)
    if end:
        conditions.append(Issue.date <= end)
    total = database.scalar(select(func.count(Issue.id)).where(*conditions))
    rows = database.scalars(
        select(Issue)
        .where(*conditions)
        .order_by(Issue.date.desc())
        .offset(offset)
        .limit(limit)
    )
    return {
        'total': total,
        'items': [
            {
                'date': row.date,
                'page_count': row.page_count,
                'has_pdf': row.pdf_file_id is not None,
            }
            for row in rows
        ],
    }


def find_issue(date, database):
    issue = database.scalar(select(Issue).where(Issue.date == date))
    if issue is None:
        raise HTTPException(404, '未找到该期报纸')
    return issue


@router.get('/api/issues/{date}')
def issue_detail(
    request: Request, date: datetime.date, database=Depends(session)
):
    issue = find_issue(date, database)
    pages = database.scalars(
        select(Page).where(Page.issue_id == issue.id).order_by(Page.page_number)
    ).all()
    articles = database.scalars(
        select(Article)
        .where(Article.page_id.in_([page.id for page in pages]))
        .order_by(Article.position)
    ).all()
    digest = database.scalar(select(Digest).where(Digest.issue_id == issue.id))
    return {
        'date': issue.date,
        'page_count': issue.page_count,
        'html_url': issue.html_url,
        'has_pdf': issue.pdf_file_id is not None,
        'digest': digest.content if digest else None,
        'pages': [
            {
                'page_number': page.page_number,
                'title': page.title,
                'html_url': page.html_url,
                'articles': [
                    {'id': a.id, 'title': a.title, 'html_url': a.html_url}
                    for a in articles
                    if a.page_id == page.id
                ],
            }
            for page in pages
        ],
    }


@router.get('/api/issues/{date}/images')
def image_list(
    request: Request, date: datetime.date, database=Depends(session)
):
    issue = find_issue(date, database)
    images = database.scalar(select(Images).where(Images.issue_id == issue.id))
    return [
        name
        for name in ('frontpage', 'highlights', 'commentary')
        if images and getattr(images, name + '_file_id') is not None
    ]


def redirect_file(date, name, request, database, user):
    issue = find_issue(date, database)
    if name == 'pdf':
        file_id = issue.pdf_file_id
    else:
        images = database.scalar(
            select(Images).where(Images.issue_id == issue.id)
        )
        file_id = getattr(images, name + '_file_id') if images else None
    file = database.get(File, file_id) if file_id else None
    if not file or file.issue_id != issue.id:
        raise HTTPException(404, '文件尚未上传')
    file_url = request.app.state.cdn_url
    if file_url is None:
        worker = getattr(request.app.state, 'worker', None)
        try:
            config = worker.config if worker else Config.load()
            file_url = config.oss.pretty_endpoint
        except (ValueError, OSError):
            raise HTTPException(503, '文件访问配置尚未完成') from None
    if not file_url:
        raise HTTPException(503, '请配置 oss.pretty_endpoint')
    if urlsplit(file_url).scheme != 'https' or not urlsplit(file_url).netloc:
        raise HTTPException(503, 'oss.pretty_endpoint 必须是 HTTPS 地址')
    try:
        ip = str(
            ipaddress.ip_address(request.client.host if request.client else '')
        )
    except ValueError:
        ip = None
    try:
        if ip is None:
            raise ValueError('Client IP is unavailable')
        database.add(
            AccessLog(
                file_id=file.id,
                user_id=user.id if user else None,
                storage_class=file.storage_class,
                ip_address=ip,
                method=request.method,
                user_agent=request.headers.get('user-agent', '')[:1000],
                referer=request.headers.get('referer', '')[:2000],
            )
        )
        database.commit()
    except Exception:
        database.rollback()
        logger.exception('Could not save file access log')
    return RedirectResponse(
        file_url.rstrip('/') + '/' + quote(file.object_key, safe='/'),
        status_code=302,
        headers={'Cache-Control': 'no-store'},
    )


@router.api_route('/api/issues/{date}/pdf', methods=['GET', 'HEAD'])
def pdf(
    date: datetime.date,
    request: Request,
    database=Depends(session),
    user=Depends(current_user),
):
    return redirect_file(date, 'pdf', request, database, user)


@router.api_route('/api/issues/{date}/images/{name}', methods=['GET', 'HEAD'])
def image(
    date: datetime.date,
    name: Literal['frontpage', 'highlights', 'commentary'],
    request: Request,
    database=Depends(session),
    user=Depends(current_user),
):
    return redirect_file(date, name, request, database, user)
