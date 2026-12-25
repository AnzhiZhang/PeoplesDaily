import datetime
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from pypdf import PdfReader, PdfWriter

from backend.services.newspaper import DailyIssue, Page, get_page_html_url
from backend.services.schemas import IssueData


class NewspaperTests(unittest.TestCase):
    def test_source_urls_and_summary_use_issue_contents(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = MagicMock()
            repository.restore.return_value = IssueData(date='2021-07-01')
            daily = DailyIssue(
                repository, MagicMock(), datetime.date(2021, 7, 1), directory
            )
            page = Page.from_data(
                daily,
                '01',
                {
                    'title': '要闻',
                    'html_url': 'https://paper.test/page',
                    'pdf_url': 'https://paper.test/01.pdf',
                    'articles': [
                        {'title': '新闻', 'url': 'https://paper.test/a'}
                    ],
                },
            )
            daily.data.page_count = 1
            daily.data.pages = {'01': page.to_data()}
            self.assertIn(
                'nbs.D110000renmrb_01.htm', get_page_html_url(daily, '01')
            )
            self.assertIn('[新闻](https://paper.test/a)', daily.data.summary)
            self.assertEqual(page.pdf_url, 'https://paper.test/01.pdf')
            self.assertFalse(hasattr(daily, 'status'))
            self.assertFalse(hasattr(daily.data, 'save'))

    def test_download_creates_pdf_zip_without_json_state(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = MagicMock()
            repository.restore.return_value = IssueData(date='2026-11-07')
            daily = DailyIssue(
                repository, MagicMock(), datetime.date(2026, 11, 7), directory
            )
            writer = PdfWriter()
            writer.add_blank_page(width=72, height=72)
            output = io.BytesIO()
            writer.write(output)
            writer.close()
            html = (
                '<a class="pageLink"></a><p class="left ban">要闻</p>'
                '<p class="right btn"><a href="01.pdf">PDF</a></p>'
                '<ul class="news-list"><li><a href="a.html">新闻</a></li></ul>'
            )

            def response(url, **kwargs):
                content = (
                    output.getvalue() if url.endswith('.pdf') else html.encode()
                )
                return SimpleNamespace(text=html, content=content)

            with patch(
                'backend.services.newspaper.requests.get', side_effect=response
            ):
                daily.download()
            self.assertEqual(len(PdfReader(daily.merged_pdf_path).pages), 1)
            with zipfile.ZipFile(daily.pages_zip_path) as archive:
                self.assertEqual(archive.namelist(), ['01.pdf'])
            self.assertEqual(daily.data.page_count, 1)
            self.assertEqual(
                daily.data.pages['01']['articles'][0]['title'], '新闻'
            )
            self.assertFalse(list(Path(directory).rglob('*.json')))
