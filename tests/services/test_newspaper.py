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
                return SimpleNamespace(
                    text=html, content=content, status_code=200,
                    raise_for_status=MagicMock(),
                )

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

    def test_html_404_uses_source_pdf_without_changing_page_number(self):
        with tempfile.TemporaryDirectory() as directory:
            today = SimpleNamespace(
                date=datetime.date(2023, 1, 18), year='2023', month='01',
                day='18', dir_path=directory, logger=MagicMock(),
                home_url='http://paper.test/home.htm',
            )
            writer = PdfWriter()
            writer.add_blank_page(width=72, height=72)
            output = io.BytesIO()
            writer.write(output)
            writer.close()
            for title in ('16版：广告', '16版：国际'):
                html = (
                    '<a href="nbs.D110000renmrb_16.htm">'
                    f'{title}</a>'
                ).encode()
                with self.subTest(title=title), patch(
                    'backend.services.newspaper.requests.get',
                    side_effect=[
                        SimpleNamespace(status_code=404),
                        SimpleNamespace(
                            content=html, raise_for_status=MagicMock()
                        ),
                        SimpleNamespace(
                            content=output.getvalue(),
                            raise_for_status=MagicMock(),
                        ),
                    ],
                ) as get:
                    page = Page(today, '16')
                    page.get_page()
                    self.assertEqual(page.page, '16')
                    self.assertEqual(page.title, '第' + title)
                    self.assertEqual(page.articles, [])
                    self.assertEqual(len(PdfReader(page.path).pages), 1)
                    self.assertEqual(
                        get.call_args_list[2].args[0],
                        'http://paper.people.com.cn/rmrb/images/'
                        '2023-01/18/16/rmrb2023011816.pdf',
                    )
            self.assertEqual(today.logger.warning.call_count, 2)
