import datetime
import logging
import os
import urllib.parse
import zipfile
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from pypdf import PdfWriter

from backend.exceptions import NoPagesFoundError

__all__ = [
    'Article',
    'Page',
    'DailyIssue',
]

pypdf_logger = logging.getLogger('pypdf')
pypdf_logger.setLevel(logging.ERROR)

from backend.storage.local import DATA_DIR, IMAGE_NAMES

TIME_DELTA = datetime.timedelta(hours=8)


def get_page_html_url(today: 'DailyIssue', page: str):
    # get page html url
    if today.date < datetime.date(2024, 12, 1):
        template = 'http://paper.people.com.cn/rmrb/html/{}-{}/{}/nbs.D110000renmrb_{}.htm'
    elif today.date >= datetime.date(2024, 12, 1):
        template = (
            'http://paper.people.com.cn/rmrb/pc/layout/{}{}/{}/node_{}.html'
        )
    else:
        raise ValueError(f'Page HTML URL template not found for {today.date}')

    # return
    return template.format(today.year, today.month, today.day, page)


class Article:
    def __init__(self, title: str, url: str):
        self.title = title
        self.url = url


class Page:
    def __init__(self, today: 'DailyIssue', page: str):
        self.__today: 'DailyIssue' = today
        self.__page: 'str' = page
        self.__path: str = os.path.join(today.dir_path, f'{page}.pdf')

        self.__html_url: str | None = None
        self.__html: str | None = None
        self.__soup: BeautifulSoup | None = None
        self.__title: str | None = None
        self.__pdf_url: str | None = None

        self.__articles: list['Article'] | None = None

    def get_page(self):
        # get html and pdf
        self.__html_url = get_page_html_url(self.__today, self.__page)
        response = requests.get(self.__html_url, timeout=30)
        if (
            response.status_code == 404
            and self.__today.date < datetime.date(2024, 12, 1)
        ):
            html = requests.get(self.__today.home_url, timeout=30)
            html.raise_for_status()
            soup = BeautifulSoup(html.content, 'html.parser')
            link = soup.find('a', href=os.path.basename(self.__html_url))
            if link is None:
                raise RuntimeError(f'Page {self.__page} navigation missing')
            self.__title = '第' + link.get_text(strip=True)
            self.__pdf_url = (
                'http://paper.people.com.cn/rmrb/images/'
                f'{self.__today.date:%Y-%m/%d}/{self.__page}/'
                f'rmrb{self.__today.date:%Y%m%d}{self.__page}.pdf'
            )
            self.__articles = []
            self.__today.logger.warning(
                f'Page {self.__page} HTML HTTP 404; '
                'using source PDF, article list unavailable'
            )
        else:
            self.__html = response.content.decode('utf-8')
            self.__soup = BeautifulSoup(self.__html, 'html.parser')
            self.__title = self.__soup.find(
                'p', attrs={'class': 'left ban'}
            ).text.strip()
            self.__pdf_url = self.__get_pdf_url()
            self.__articles = self.__get_articles()

        # save pdf
        pdf = requests.get(self.__pdf_url, timeout=120)
        pdf.raise_for_status()
        with open(self.__path, 'wb') as f:
            f.write(pdf.content)

    def to_data(self) -> dict:
        return {
            'title': self.__title,
            'html_url': self.__html_url,
            'pdf_url': self.__pdf_url,
            'articles': [
                {'title': a.title, 'url': a.url} for a in self.__articles
            ],
        }

    @classmethod
    def from_data(
        cls, today: 'DailyIssue', page_num: str, data: dict
    ) -> 'Page':
        page = cls(today, page_num)
        page.__html_url = data['html_url']
        page.__title = data['title']
        page.__pdf_url = data.get('pdf_url')
        page.__articles = [
            Article(a['title'], a['url']) for a in data['articles']
        ]
        return page

    def __get_pdf_url(self):
        url_p = self.__soup.find('p', attrs={'class': 'right btn'})
        url = url_p.find('a').get('href')
        url = urllib.parse.urljoin(self.__html_url, url)
        return url

    def __get_articles(self) -> list[Article]:
        # get news list
        news_list = self.__soup.find('ul', attrs={'class': 'news-list'})

        # parse articles
        articles = []
        for i in news_list.find_all('li'):
            a = i.find('a')
            articles.append(
                Article(
                    title=a.text.strip(),
                    url=urllib.parse.urljoin(self.__html_url, a.get('href')),
                )
            )

        # return
        return articles

    @property
    def path(self):
        return self.__path

    @property
    def page(self):
        return self.__page

    @property
    def html_url(self):
        return self.__html_url

    @property
    def pdf_url(self):
        return self.__pdf_url

    @property
    def title(self):
        return self.__title

    @property
    def articles(self) -> list[Article]:
        return self.__articles


class DailyIssue:
    def __init__(self, repository, logger, date, directory=DATA_DIR):
        self.repository = repository
        self.logger = logger
        self.date = date
        self.year = f'{date.year:04d}'
        self.month = f'{date.month:02d}'
        self.day = f'{date.day:02d}'
        self.dir_path = str(Path(directory) / self.year / self.month / self.day)
        Path(self.dir_path).mkdir(parents=True, exist_ok=True)
        self.pages_zip_name = f'{date}.zip'
        self.pages_zip_path = str(Path(self.dir_path) / self.pages_zip_name)
        self.merged_pdf_name = f'{date}.pdf'
        self.merged_pdf_path = str(Path(self.dir_path) / self.merged_pdf_name)
        self.home_url = get_page_html_url(self, '01')
        self.data = repository.restore(date)
        self.pages = [
            Page.from_data(self, number, data)
            for number, data in self.data.pages.items()
        ]
        self.image_paths = [
            Path(self.dir_path) / 'images' / filename
            for name, filename in IMAGE_NAMES
            if name != 'commentary' or self.data.images.commentary
        ]
        if not all(path.is_file() for path in self.image_paths):
            self.image_paths = []

    def fetch_article_content(self, url):
        content = self.repository.article_content(self.date, url)
        if content is None:
            content = fetch_article_content(url)
            if content:
                self.repository.save_article_content(self.date, url, content)
        return content

    def download(self):
        # get page count
        self.data.page_count = requests.get(
            self.home_url, timeout=30
        ).text.count('pageLink')

        # check page count
        if self.data.page_count == 0:
            raise NoPagesFoundError('No pages found')
        else:
            self.logger.info(f'今日 {self.data.page_count} 版')

        # download pages
        self.pages = []
        for i in range(self.data.page_count):
            page_number = str(i + 1).zfill(2)
            self.pages.append(Page(self, page_number))

        # save file and data
        pages_zip = zipfile.ZipFile(self.pages_zip_path, 'w')
        merged_pdf = PdfWriter()

        # add pages
        for page in self.pages:
            # save pdf
            page.get_page()

            # pages zip
            pages_zip.write(page.path, os.path.basename(page.path))

            # merged pdf
            merged_pdf.append(page.path, page.title)

            # log
            self.logger.info(f'{self.date}: added "{page.title}" into pages')

        # save
        pages_zip.close()
        merged_pdf.write(self.merged_pdf_path)
        merged_pdf.close()

        # clean pages pdf
        for page in self.pages:
            os.remove(page.path)

        # update data
        self.data.pages = {page.page: page.to_data() for page in self.pages}

        # log
        self.logger.info(f"Got People's Daily for {self.data.date}")


def fetch_article_content(url: str) -> str:
    html = requests.get(url, timeout=30).content.decode('utf-8')
    soup = BeautifulSoup(html, 'html.parser')

    # both old and new layouts put the body in #ozoom
    ozoom = soup.find(id='ozoom')
    if ozoom is None:
        return ''

    paragraphs = [p.get_text(strip=True) for p in ozoom.find_all('p')]
    return '\n'.join(p for p in paragraphs if p)
