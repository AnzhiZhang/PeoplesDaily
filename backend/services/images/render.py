import datetime
import re
import sys
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFont

from backend.services.newspaper import DailyIssue

from .digest import ImageDigest, ImageEmphasis

WIDTH, HEIGHT = 1200, 1600
IMAGE_SCALE = 2
BACKGROUND, INK, MUTED = '#F5F2EC', '#252621', '#74746D'
RED, RULE = '#A52B2B', '#D7D2C8'
NOTICE = '内容请以原文为准。'


class ImageCanvas:
    def __init__(self, image: Image.Image):
        self.draw = ImageDraw.Draw(image)

    def text(self, xy, text, font, fill, anchor='la') -> None:
        font = font.font_variant(size=font.size * IMAGE_SCALE)
        x, y = (coordinate * IMAGE_SCALE for coordinate in xy)
        # center labels by visible glyph bounds, including font bearings
        if anchor == 'mm':
            bounds = font.getmask(text).getbbox()
            if bounds is None:
                return
            left, top = font.getbbox(text)[:2]
            self.draw.text(
                (
                    x - left - (bounds[0] + bounds[2]) / 2,
                    y - top - (bounds[1] + bounds[3]) / 2,
                ),
                text,
                font=font,
                fill=fill,
                anchor='la',
            )
            return

        width = font.getlength(text)
        if anchor[0] == 'r':
            x -= width
        elif anchor[0] == 'm':
            x -= width / 2

        # align Latin letters and numbers with Chinese glyphs
        reference = font.getmask('国').getbbox()
        center = font.getbbox('国')[1] + (reference[1] + reference[3]) / 2
        for run in re.findall(
            r'[A-Za-z0-9][A-Za-z0-9.,%/+\-]*|[^A-Za-z0-9]+', text
        ):
            offset = 0
            if run[0].isascii() and run[0].isalnum():
                bounds = font.getmask(run).getbbox()
                run_center = font.getbbox(run)[1] + (bounds[1] + bounds[3]) / 2
                offset = center - run_center
            self.draw.text(
                (x, y + offset), run, font=font, fill=fill, anchor='la'
            )
            x += font.getlength(run)

    def line(self, xy, fill, width=1) -> None:
        self.draw.line(
            tuple(coordinate * IMAGE_SCALE for coordinate in xy),
            fill=fill, width=width * IMAGE_SCALE
        )

    def rectangle(self, xy, fill=None, outline=None, width=1) -> None:
        self.draw.rectangle(
            tuple(coordinate * IMAGE_SCALE for coordinate in xy),
            fill=fill, outline=outline, width=width * IMAGE_SCALE
        )

    def rounded_rectangle(self, xy, radius, fill) -> None:
        self.draw.rounded_rectangle(
            tuple(coordinate * IMAGE_SCALE for coordinate in xy),
            radius=radius * IMAGE_SCALE, fill=fill
        )


class ImageRenderer:
    def __init__(self, daily: DailyIssue, total: int):
        self.daily = daily
        self.total = total
        self.font_index = 0
        if sys.platform == 'darwin':
            self.regular = '/System/Library/Fonts/STHeiti Light.ttc'
            self.bold = '/System/Library/Fonts/STHeiti Medium.ttc'
        elif sys.platform == 'win32':
            self.regular = 'C:/Windows/Fonts/msyh.ttc'
            self.bold = 'C:/Windows/Fonts/msyhbd.ttc'
        else:
            self.regular = (
                '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'
            )
            self.bold = '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc'
            # select Simplified Chinese in the Noto CJK collection
            self.font_index = 2
        self.pages = {
            article.url: page.page
            for page in daily.pages
            for article in page.articles
        }

    def font(self, size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
        return ImageFont.truetype(
            self.bold if bold else self.regular, size, index=self.font_index
        )

    def paragraph(
        self,
        draw,
        text,
        x,
        y,
        size=32,
        width=1052,
        bold=False,
        color=INK,
        leading=1.6,
    ):
        font = self.font(size, bold)
        opening = '（《〈【〔〖〘〚([{“‘'
        closing = '，。；：！？、）》〉】〕〗〙〛)]}’”.,;:!?%％‰… '

        # preserve numeric expressions and words unless they exceed a full line
        preferred = set()
        for match in re.finditer(
            r'[+-]?\d+(?:[.,:/-]\d+)*(?:[%％‰]|[A-Za-z]+)?'
            r"|[A-Za-z]+(?:['’-][A-Za-z]+)*|.",
            text,
        ):
            preferred.add(match.end())
            if font.getlength(match.group()) > width:
                preferred.update(range(match.start() + 1, match.end()))

        # closing punctuation stays with the preceding text; opening with next
        boundaries = [
            position
            for position in range(1, len(text) + 1)
            if position == len(text)
            or (
                text[position - 1] not in opening
                and text[position] not in closing
            )
        ]
        preferred = [p for p in boundaries if p in preferred]
        ends = []
        start = 0
        while start < len(text):
            for positions in (preferred, boundaries):
                end = next(
                    (
                        p
                        for p in reversed(positions)
                        if p > start and font.getlength(text[start:p]) <= width
                    ),
                    None,
                )
                if end is not None:
                    break
            if end is None:
                raise ValueError('Paragraph width cannot fit a text segment')
            ends.append(end)
            start = end

        # balance a short final line without splitting tokens or overflowing
        if len(ends) > 1 and (font.getlength(text[ends[-2] :]) < size * 4):
            start = ends[-3] if len(ends) > 2 else 0
            for position in reversed(preferred):
                if start < position < ends[-2] and (
                    size * 4 <= font.getlength(text[position:]) <= width
                ):
                    ends[-2] = position
                    break

        start = 0
        for end in ends:
            draw.text((x, y), text[start:end], font=font, fill=color)
            y += round(size * leading)
            start = end
        return y

    def base(self, title: str, number: int) -> tuple[Image.Image, ImageCanvas]:
        image = Image.new(
            'RGB', (WIDTH * IMAGE_SCALE, HEIGHT * IMAGE_SCALE), BACKGROUND
        )
        draw = ImageCanvas(image)
        draw.rectangle((0, 0, WIDTH, 14), fill=RED)
        draw.text((74, 54), '人民日报', font=self.font(30, True), fill=RED)
        date = datetime.date.fromisoformat(self.daily.data.date)
        weekday = '一二三四五六日'[date.weekday()]
        draw.text(
            (1126, 57),
            f'{date:%Y年%m月%d日} 星期{weekday}｜'
            f'今日{self.daily.data.page_count}版',
            font=self.font(25),
            fill=MUTED,
            anchor='ra',
        )
        draw.line((74, 116, 1126, 116), fill=RULE, width=2)
        draw.text((74, 156), title, font=self.font(68, True), fill=INK)
        draw.line((74, 1482, 1126, 1482), fill=RULE, width=2)
        draw.text((74, 1516), NOTICE, font=self.font(22), fill=MUTED)
        draw.text(
            (1126, 1515),
            f'{number:02d} / {self.total:02d}',
            font=self.font(23),
            fill=RED,
            anchor='ra',
        )
        return image, draw

    def source_pages(self, sources: list[dict]) -> str:
        numbers = sorted(
            {self.pages[s['url']] for s in sources if s['url'] in self.pages}
        )
        return f'第{"、".join(numbers)}版' if numbers else ''

    def frontpage(self, output: Path) -> None:
        image, draw = self.base('今日头版', 1)

        # render the first PDF page with text and page layout intact
        with pymupdf.open(self.daily.merged_pdf_path) as pdf:
            page = pdf[0]
            scale = 3000 / max(page.rect.width, page.rect.height)
            pixmap = page.get_pixmap(
                matrix=pymupdf.Matrix(scale, scale), alpha=False
            )
            paper = Image.frombytes(
                'RGB', (pixmap.width, pixmap.height), pixmap.samples
            )
        paper.thumbnail(
            (1000 * IMAGE_SCALE, 1090 * IMAGE_SCALE), Image.Resampling.LANCZOS
        )
        x, y = (WIDTH * IMAGE_SCALE - paper.width) // 2, 330 * IMAGE_SCALE
        image.paste(paper, (x, y))
        draw.rectangle(
            (
                x / IMAGE_SCALE - 1,
                y / IMAGE_SCALE - 1,
                (x + paper.width) / IMAGE_SCALE,
                (y + paper.height) / IMAGE_SCALE,
            ),
            outline=RULE,
            width=1,
        )
        image.save(output)

    def highlights(self, digest: ImageDigest, output: Path) -> None:
        image, draw = self.base('今日要点', 2)
        count = len(digest.highlights)
        compact = count >= 4
        title_size = 32 if count == 5 else 36 if compact else 41
        body_size = 24 if count == 5 else 28 if compact else 32
        source_size = 18 if count == 5 else 20 if compact else 23
        gap = 14 if count == 5 else 20 if compact else 38
        y = 344
        for index, item in enumerate(digest.highlights, 1):
            item_body_size = body_size
            if len(item.body) > 80:
                item_body_size = min(body_size, 24 if compact else 28)
            number_font = self.font(28 if compact else 34, True)
            number_bounds = number_font.getbbox('国')
            title_bounds = self.font(title_size, True).getbbox('国')
            number_y = (
                y
                - 3
                + (
                    title_bounds[1]
                    + title_bounds[3]
                    - number_bounds[1]
                    - number_bounds[3]
                )
                / 2
            )
            draw.text(
                (74, number_y), f'{index:02d}', font=number_font, fill=RED
            )
            y = self.paragraph(
                draw,
                item.title,
                152,
                y - 3,
                size=title_size,
                width=974,
                bold=True,
                leading=1.35,
            ) + (10 if compact else 24)
            y = self.paragraph(
                draw,
                item.body,
                152,
                y,
                size=item_body_size,
                width=974,
                leading=(
                    1.4 if compact else 1.5 if len(item.body) > 80 else 1.7
                ),
            ) + (10 if compact else 18)
            original = self.daily.data.digest.highlights[index - 1]
            y = self.paragraph(
                draw,
                self.source_pages(original['sources']),
                152,
                y,
                size=source_size,
                width=974,
                color=MUTED,
            ) + (gap if compact else 36)
            if index < len(digest.highlights):
                draw.line((152, y, 1126, y), fill=RULE, width=1)
                y += gap
        if y > 1450:
            raise ValueError(
                'Highlight image overflow; '
                'adjust template without truncating copy'
            )
        image.save(output)

    @staticmethod
    def column_tag(title: str) -> str:
        match = re.search(r'[（(]([^（）()]{1,10})[）)]\s*$', title)
        if match:
            return match.group(1).strip()
        match = re.match(
            r'^(人民时评|人民论坛|和音|一见|钟声|任仲平)[：:]', title
        )
        return match.group(1) if match else ''

    def emphasis(
        self,
        draw: ImageCanvas,
        emphasis: ImageEmphasis | None,
        y: int,
        compact: bool = False,
    ) -> int:
        if not emphasis:
            return y
        labels = {'claim': '核心主张', 'quote': '关键原话', 'data': '文中数据'}
        draw.text(
            (74, y),
            labels[emphasis.kind],
            font=self.font(22 if compact else 26, True),
            fill=RED,
        )
        y += 38 if compact else 50
        if emphasis.kind != 'data':
            text = (
                f'“{emphasis.text}”'
                if emphasis.kind == 'quote'
                else emphasis.text
            )
            return (
                self.paragraph(
                    draw, text, 74, y, size=28 if compact else 36, leading=1.55
                )
                + 20
            )
        for index, metric in enumerate(emphasis.metrics):
            x = 74 + index * 550
            size = 52 if compact else 80
            while size > 34 and self.font(size).getlength(metric.value) > 500:
                size -= 2
            draw.text((x, y), metric.value, font=self.font(size), fill=INK)
            self.paragraph(
                draw,
                metric.label,
                x,
                y + (70 if compact else 102),
                size=22 if compact else 25,
                width=500,
                color=MUTED,
                leading=1.4,
            )
        return y + (116 if compact else 155)

    def commentary(self, digest: ImageDigest, output: Path) -> None:
        image, draw = self.base('评论风向', 3)
        compact = len(digest.commentary) == 2
        for index, item in enumerate(digest.commentary):
            original = self.daily.data.digest.commentary[index]
            tag = self.column_tag(original['title'])
            top = 340 + index * 558 if compact else 350
            y = top
            if tag:
                size = 23 if compact else 25
                tag_width = max(
                    150, int(self.font(size, True).getlength(tag)) + 52
                )
                height = 43 if compact else 51
                draw.rounded_rectangle(
                    (74, y, 74 + tag_width, y + height), radius=4, fill=RED
                )
                draw.text(
                    (74 + tag_width / 2, y + height / 2),
                    tag,
                    font=self.font(size, True),
                    fill='white',
                    anchor='mm',
                )
                y += 65 if compact else 92
            y = self.paragraph(
                draw,
                item.title,
                74,
                y,
                size=40 if compact else 56,
                bold=True,
                leading=1.4,
            ) + (20 if compact else 38)
            y = self.paragraph(
                draw,
                item.body,
                74,
                y,
                size=(
                    (26 if len(item.body) > 100 else 29)
                    if compact and item.emphasis
                    else 34
                    if compact
                    else 36
                ),
                leading=1.4 if compact and len(item.body) > 100 else 1.65,
            ) + (18 if compact else 36)
            if item.emphasis:
                draw.line((74, y, 1126, y), fill=RULE, width=1)
                y = self.emphasis(
                    draw, item.emphasis, y + (18 if compact else 22), compact
                )
            if compact:
                if y > top + 480:
                    raise ValueError('Two-commentary panel overflow')
                draw.text(
                    (74, top + 492),
                    self.source_pages([original]),
                    font=self.font(22),
                    fill=MUTED,
                )
                if index == 0:
                    draw.line(
                        (74, top + 532, 1126, top + 532), fill=RULE, width=2
                    )
            else:
                y += 35
                y = (
                    self.paragraph(
                        draw,
                        f'原文：《{original["title"]}》',
                        74,
                        y,
                        size=24,
                        color=MUTED,
                    )
                    + 15
                )
                y = self.paragraph(
                    draw,
                    self.source_pages([original]),
                    74,
                    y,
                    size=24,
                    color=MUTED,
                )
                if y > 1450:
                    raise ValueError('Commentary image overflow')
        image.save(output)
