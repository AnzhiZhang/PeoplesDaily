from copy import deepcopy
from pathlib import Path

from sqlalchemy import select

from backend.services.schemas import DigestData, ImagesData, IssueData
from backend.storage.local import IMAGE_NAMES

from .models import Article, Digest, File, Images, Issue, Page, Publication
from .session import utcnow


class Repository:
    def __init__(self, sessions):
        self.sessions = sessions

    def issue(self, database, date):
        return database.scalar(select(Issue).where(Issue.date == date))

    def restore(self, date):
        data = IssueData(date=date.isoformat())
        with self.sessions() as db:
            issue = self.issue(db, date)
            if not issue:
                return data
            data.page_count = issue.page_count
            pages = db.scalars(
                select(Page)
                .where(Page.issue_id == issue.id)
                .order_by(Page.page_number)
            ).all()
            for page in pages:
                articles = db.scalars(
                    select(Article)
                    .where(Article.page_id == page.id)
                    .order_by(Article.position)
                ).all()
                data.pages[f'{page.page_number:02d}'] = {
                    'title': page.title,
                    'html_url': page.html_url,
                    'pdf_url': page.pdf_url,
                    'articles': [
                        {'title': a.title, 'url': a.html_url} for a in articles
                    ],
                }
            digest = db.scalar(
                select(Digest).where(Digest.issue_id == issue.id)
            )
            images = db.scalar(
                select(Images).where(Images.issue_id == issue.id)
            )
            if digest:
                data.digest = DigestData.model_validate(digest.content)
            if images:
                data.images = ImagesData.model_validate(
                    {
                        **images.content,
                        'intro': images.intro,
                    }
                )
        return data

    def save_pages(self, daily, invalidate=False):
        with self.sessions.begin() as db:
            issue = self.issue(db, daily.date)
            if issue is None:
                issue = Issue(
                    date=daily.date,
                    page_count=daily.data.page_count,
                    html_url=daily.home_url,
                )
                db.add(issue)
                db.flush()
            if invalidate:
                for model in (Digest, Images):
                    previous = db.scalar(
                        select(model).where(model.issue_id == issue.id)
                    )
                    if previous:
                        db.delete(previous)
            issue.page_count = daily.data.page_count
            issue.html_url = daily.home_url
            current_pages = {
                p.page_number: p
                for p in db.scalars(
                    select(Page).where(Page.issue_id == issue.id)
                )
            }
            for source in daily.pages:
                number = int(source.page)
                page = current_pages.pop(number, None)
                if page is None:
                    page = Page(
                        issue_id=issue.id,
                        page_number=number,
                        title=source.title,
                        html_url=source.html_url,
                        pdf_url=source.pdf_url,
                    )
                    db.add(page)
                    db.flush()
                page.title = source.title
                page.html_url = source.html_url
                page.pdf_url = source.pdf_url
                existing = {
                    a.html_url: a
                    for a in db.scalars(
                        select(Article).where(Article.page_id == page.id)
                    )
                }
                for index, item in enumerate(source.articles):
                    article = existing.pop(item.url, None)
                    if article is None:
                        article = Article(page_id=page.id, html_url=item.url)
                        db.add(article)
                    article.position = index
                    article.title = item.title
                for article in existing.values():
                    db.delete(article)
            for page in current_pages.values():
                for article in db.scalars(
                    select(Article).where(Article.page_id == page.id)
                ):
                    db.delete(article)
                db.delete(page)

    def save_content(self, daily, images=False):
        with self.sessions.begin() as db:
            issue = self.issue(db, daily.date)
            model = Images if images else Digest
            record = db.scalar(select(model).where(model.issue_id == issue.id))
            if images:
                content = daily.data.images.model_dump()
                intro = content.pop('intro')
            else:
                content = deepcopy(daily.data.digest.model_dump())
                ids = dict(
                    db.execute(
                        select(Article.html_url, Article.id)
                        .join(Page, Article.page_id == Page.id)
                        .where(Page.issue_id == issue.id)
                    ).all()
                )
                for item in content['highlights']:
                    for source in item['sources']:
                        source['article_id'] = ids[source['url']]
                for item in content['commentary']:
                    item['article_id'] = ids[item['url']]
            changed = record is None or record.content != content
            if record is None:
                record = model(issue_id=issue.id, content=content)
                db.add(record)
            if images:
                record.intro = intro
            if not images and changed:
                previous_images = db.scalar(
                    select(Images).where(Images.issue_id == issue.id)
                )
                if previous_images:
                    db.delete(previous_images)
            record.content = content

    def publication(self, date, channel):
        with self.sessions() as db:
            issue = self.issue(db, date)
            record = db.scalar(
                select(Publication).where(
                    Publication.issue_id == issue.id,
                    Publication.channel == channel,
                )
            )
            return (
                {'status': record.status, 'results': deepcopy(record.results)}
                if record
                else {'status': 'pending', 'results': {}}
            )

    def save_publication(self, date, channel, status, results):
        with self.sessions.begin() as db:
            issue = self.issue(db, date)
            record = db.scalar(
                select(Publication).where(
                    Publication.issue_id == issue.id,
                    Publication.channel == channel,
                )
            )
            if record is None:
                record = Publication(issue_id=issue.id, channel=channel)
                db.add(record)
            record.status = status
            record.results = deepcopy(results)
            record.sent_at = utcnow() if status == 'sent' else None

    def file(self, daily, name, path, key, storage_class, replaced=False):
        with self.sessions.begin() as db:
            issue = self.issue(db, daily.date)
            record = db.scalar(select(File).where(File.object_key == key))
            if record is None:
                record = File(issue_id=issue.id, object_key=key)
                db.add(record)
            if replaced:
                record.signed_url = None
                record.signed_url_expires_at = None
            record.size_bytes = Path(path).stat().st_size
            record.storage_class = storage_class
            db.flush()
            if name in ('pdf', 'zip'):
                setattr(issue, name + '_file_id', record.id)
            else:
                images = db.scalar(
                    select(Images).where(Images.issue_id == issue.id)
                )
                setattr(images, name + '_file_id', record.id)
                if not daily.data.images.commentary:
                    images.commentary_file_id = None

    def stored_files(self, date):
        with self.sessions() as db:
            issue = self.issue(db, date)
            if not issue:
                return {}
            images = db.scalar(
                select(Images).where(Images.issue_id == issue.id)
            )
            result = {}
            for name in ('pdf', 'zip', *(name for name, _ in IMAGE_NAMES)):
                owner = issue if name in ('pdf', 'zip') else images
                file_id = getattr(owner, name + '_file_id', None)
                record = db.get(File, file_id) if file_id else None
                if record and record.issue_id == issue.id:
                    result[name] = record.object_key
            return result

    def article_content(self, date, url):
        with self.sessions() as db:
            article = db.scalar(
                select(Article)
                .join(Page)
                .join(Issue)
                .where(
                    Issue.date == date,
                    Article.html_url == url,
                )
            )
            if article and article.content is not None:
                return article.content
        return None

    def save_article_content(self, date, url, content):
        with self.sessions.begin() as db:
            article = db.scalar(
                select(Article)
                .join(Page)
                .join(Issue)
                .where(
                    Issue.date == date,
                    Article.html_url == url,
                )
            )
            if article and content:
                article.content = content
                article.content_fetched_at = utcnow()
