import datetime
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from backend.config import Config
from backend.db.models import Article, Base, Issue, Page
from backend.db.repository import Repository
from backend.db.session import create_database
from backend.services.digest import generate_digest
from backend.services.newspaper import DailyIssue
from tests.helpers import isolate_config


class DigestTests(unittest.TestCase):
    def setUp(self):
        isolate_config(self)

    def test_source_cache_and_summary_are_reused_from_database(self):
        with tempfile.TemporaryDirectory() as directory:
            engine, sessions = create_database(
                'sqlite:///' + str(Path(directory) / 'archive.sqlite')
            )
            self.addCleanup(engine.dispose)
            Base.metadata.create_all(engine)
            date = datetime.date(2026, 11, 7)
            with sessions.begin() as db:
                issue = Issue(
                    date=date, page_count=1, html_url='https://paper.test/page'
                )
                db.add(issue)
                db.flush()
                page = Page(
                    issue_id=issue.id,
                    page_number=1,
                    title='要闻',
                    html_url=issue.html_url,
                    pdf_url='https://paper.test/01.pdf',
                )
                db.add(page)
                db.flush()
                db.add(
                    Article(
                        page_id=page.id,
                        position=0,
                        title='原文标题',
                        html_url='https://paper.test/article',
                    )
                )
            repository = Repository(sessions)
            daily = DailyIssue(repository, MagicMock(), date, directory)
            result = {
                'highlights': [
                    {
                        'article_ids': [1],
                        'title': '摘要标题',
                        'paragraphs': ['摘要正文'],
                    }
                ],
                'commentary': [],
            }
            with (
                patch('backend.services.newspaper.requests.get') as request,
                patch('backend.services.digest.OpenAI') as factory,
            ):
                request.return_value.content = (
                    '<div id="ozoom"><p>新闻正文。</p></div>'.encode()
                )
                response = SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(content=json.dumps(result))
                        )
                    ],
                    usage=SimpleNamespace(
                        prompt_tokens=10, completion_tokens=10
                    ),
                )
                factory.return_value.chat.completions.create.return_value = (
                    response
                )
                generate_digest(Config(), daily)
                self.assertIn(
                    '新闻正文',
                    daily.fetch_article_content('https://paper.test/article'),
                )
                request.assert_called_once()
                repository.save_content(daily)
                restored = DailyIssue(repository, MagicMock(), date, directory)
                generate_digest(Config(), restored)
                factory.assert_called_once()
                self.assertEqual(
                    restored.data.digest.highlights[0]['title'], '摘要标题'
                )
                self.assertEqual(
                    restored.data.digest.highlights[0]['sources'][0]['title'],
                    '原文标题',
                )
            self.assertFalse(list(Path(directory).rglob('*.json')))
