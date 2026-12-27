import asyncio
import datetime
import time
from pathlib import Path

from pydantic import BaseModel, PrivateAttr
from telegram import InputMediaPhoto
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter
from telegram.ext import Application
from telegram.helpers import escape_markdown

from backend.exceptions import UnknownDelivery
from backend.services.newspaper import DailyIssue, Page

MAX_MESSAGE_LEN = 3900


class TelegramDelivery(BaseModel):
    channel_id: int
    discussion_chat_id: int
    caption: str
    chunks: list[str]
    channel_message_id: int | None = None
    discussion_message_id: int | None = None
    replies_sent: int = 0
    pending: str | None = None
    completed: bool = False

    _repository = PrivateAttr()
    _date = PrivateAttr()

    def save(self):
        status = 'sent' if self.completed else 'failed'
        if self.pending:
            status = 'unknown'
        results = self.model_dump(mode='json')
        if self.completed:
            results = {
                key: results[key]
                for key in (
                    'channel_id', 'channel_message_id',
                    'discussion_chat_id', 'discussion_message_id',
                )
            }
        self._repository.save_publication(
            self._date, 'telegram', status, results
        )


def esc(text: str) -> str:
    return escape_markdown(text, version=2)


def build_header(daily: DailyIssue) -> str:
    date = datetime.date.fromisoformat(daily.data.date)
    weekday = '一二三四五六日'[date.weekday()]
    return (
        f'*[{date:%Y年%m月%d日}]({daily.home_url}) 星期{weekday}｜'
        f'今日{daily.data.page_count}版*'
    )


def build_page_section(page: Page) -> str:
    lines = [f'*[{esc(page.title)}]({page.html_url})*', '']
    for article in page.articles:
        lines.append(f'  \\- [{esc(article.title)}]({article.url})')
    return '\n'.join(lines)


def split_message(text: str, max_len: int = MAX_MESSAGE_LEN) -> list[str]:
    if len(text) <= max_len:
        return [text]

    parts: list[str] = []
    buf: list[str] = []
    buf_len = 0

    for line in text.splitlines(keepends=True):
        if len(line) > max_len:
            if buf:
                parts.append(''.join(buf).rstrip('\n'))
                buf, buf_len = [], 0
            for i in range(0, len(line), max_len):
                parts.append(line[i : i + max_len].rstrip('\n'))
            continue

        if buf_len + len(line) > max_len and buf:
            parts.append(''.join(buf).rstrip('\n'))
            buf, buf_len = [line], len(line)
        else:
            buf.append(line)
            buf_len += len(line)

    if buf:
        parts.append(''.join(buf).rstrip('\n'))

    return [p for p in parts if p.strip()]


def build_messages(daily: DailyIssue) -> list[str]:
    sections = [build_page_section(page) for page in daily.pages]

    # merge small sections
    merged: list[str] = []
    buf, buf_len = [], 0
    for section in sections:
        if not section.strip():
            continue
        candidate = ('\n\n' if buf else '') + section
        if buf_len + len(candidate) > MAX_MESSAGE_LEN:
            merged.append(''.join(buf))
            buf, buf_len = [section], len(section)
        else:
            buf.append(candidate)
            buf_len += len(candidate)
    if buf:
        merged.append(''.join(buf))

    # split long messages
    chunks: list[str] = []
    for text in merged:
        chunks.extend(split_message(text))

    return chunks


def build_highlight(highlight: dict, source_pages: dict[str, str]) -> str:
    # source links in parentheses after title
    links = '、'.join(
        f'[{source_pages[source["url"]]}]({source["url"]})'
        for source in highlight['sources']
    )

    blocks = [f'*{esc(highlight["title"])}* \\({links}\\)']
    blocks.extend(esc(p) for p in highlight['paragraphs'])

    return '\n\n'.join(blocks)


def build_digest_message(daily: DailyIssue) -> str:
    digest = daily.data.digest
    header = build_header(daily)

    # build sections as blocks
    sections: list[tuple[str, list[str]]] = []
    source_pages = {
        article.url: f'第{int(page.page):02d}版'
        for page in daily.pages
        for article in page.articles
    }
    highlights = [build_highlight(h, source_pages) for h in digest.highlights]
    sections.append(('*今日要点*', highlights))
    commentary = [
        f'*[{esc(c["title"])}]({c["url"]})*\n{esc(c["point"])}'
        for c in digest.commentary
    ]
    if commentary:
        sections.append(('*评论风向*', commentary))

    # include every digest block; split into replies when sending
    blocks = [header]
    for title, items in sections:
        if items:
            blocks.append(title)
            blocks.extend(items)
    return '\n\n'.join(blocks)


async def wait_for_forward(
    app: Application,
    discussion_chat_id: int,
    channel_message_id: int,
    timeout: float = 12.0,
) -> int:
    """Wait for channel message to be auto-forwarded to discussion group."""
    offset: int | None = None
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        updates = await app.bot.get_updates(
            offset=offset, timeout=1, allowed_updates=['message']
        )
        for upd in updates:
            offset = upd.update_id + 1
            msg = upd.message
            if not msg or msg.chat.id != discussion_chat_id:
                continue

            # match the forward of exactly this channel message
            origin = getattr(msg, 'forward_origin', None)
            if (
                getattr(msg, 'is_automatic_forward', False)
                and getattr(origin, 'message_id', None) == channel_message_id
            ):
                return msg.message_id

        await asyncio.sleep(0.4)

    raise RuntimeError('Timeout waiting for auto-forward message')


async def send_messages(
    caption: str,
    images: list[Path],
    chunks: list[str],
    token: str,
    channel_id: int,
    discussion_chat_id: int,
    delivery: TelegramDelivery,
) -> None:
    if delivery.pending:
        raise RuntimeError(
            f'Telegram {delivery.pending} outcome is unknown; '
            'check the channel and reconcile publication results '
            'before retrying'
        )
    if delivery.completed:
        return

    try:
        builder = Application.builder().token(token)
        builder.connect_timeout(20)
        builder.read_timeout(120)
        builder.write_timeout(120)
        builder.media_write_timeout(120)
        builder.pool_timeout(20)
        builder.get_updates_connect_timeout(20)
        builder.get_updates_read_timeout(30)
        app = builder.build()
        async with app:
            # send the channel post once before resuming discussion replies
            if delivery.channel_message_id is None:
                media = [
                    InputMediaPhoto(
                        path.read_bytes(),
                        filename=path.name,
                        caption=caption if index == 0 else None,
                        parse_mode=(
                            ParseMode.MARKDOWN_V2 if index == 0 else None
                        ),
                    )
                    for index, path in enumerate(images)
                ]
                delivery.pending = 'album' if media else 'channel post'
                try:
                    if media:
                        messages = await app.bot.send_media_group(
                            chat_id=channel_id, media=media
                        )
                        message = messages[0]
                    else:
                        message = await app.bot.send_message(
                            chat_id=channel_id,
                            text=caption,
                            parse_mode=ParseMode.MARKDOWN_V2,
                            disable_web_page_preview=True,
                        )
                except (BadRequest, Forbidden, RetryAfter):
                    delivery.pending = None
                    raise
                except NetworkError as error:
                    # preserve progress when the delivery outcome is unknown
                    raise RuntimeError(
                        'Telegram channel post outcome is unknown '
                        f'({type(error).__name__}: {error}); '
                        'check the channel and reconcile publication results; '
                        'automatic resend is blocked'
                    ) from None
                delivery.channel_message_id = message.message_id
                delivery.pending = None

            # find the discussion target before sending replies
            if delivery.discussion_message_id is None:
                delivery.discussion_message_id = await wait_for_forward(
                    app, discussion_chat_id, delivery.channel_message_id
                )

            for index in range(delivery.replies_sent, len(chunks)):
                delivery.pending = f'reply {index + 1}'
                try:
                    await app.bot.send_message(
                        chat_id=discussion_chat_id,
                        text=chunks[index],
                        parse_mode=ParseMode.MARKDOWN_V2,
                        reply_to_message_id=delivery.discussion_message_id,
                        disable_web_page_preview=True,
                    )
                except (BadRequest, Forbidden, RetryAfter):
                    delivery.pending = None
                    raise
                except NetworkError as error:
                    raise RuntimeError(
                        f'Telegram reply {index + 1} outcome is unknown '
                        f'({type(error).__name__}: {error}); '
                        'check the discussion and reconcile publication '
                        'results; automatic resend is blocked'
                    ) from None
                delivery.replies_sent = index + 1
                delivery.pending = None
            delivery.completed = True
    finally:
        delivery.save()


def send(repository, config, daily, replace=False):
    saved = repository.publication(daily.date, 'telegram')
    if saved['status'] == 'sent' and not replace:
        return
    if saved['status'] == 'unknown' and not replace:
        raise UnknownDelivery(
            'Telegram outcome unknown; reconciliation required'
        )
    caption = build_header(daily)
    if daily.data.images.intro:
        caption += '\n\n' + esc(daily.data.images.intro)
    chunks = (
        split_message(build_digest_message(daily)) if daily.data.digest else []
    )
    chunks.extend(build_messages(daily))
    values = {} if replace else saved['results']
    if values and (
        values['channel_id'] != config.telegram.channel_id
        or values['discussion_chat_id'] != config.telegram.discussion_chat_id
    ):
        raise ValueError(
            'Telegram destination changed; explicit republish required'
        )
    values = values or {
        'channel_id': config.telegram.channel_id,
        'discussion_chat_id': config.telegram.discussion_chat_id,
        'caption': caption,
        'chunks': chunks,
    }
    delivery = TelegramDelivery(**values)
    delivery._repository = repository
    delivery._date = daily.date
    asyncio.run(
        send_messages(
            delivery.caption,
            daily.image_paths,
            delivery.chunks,
            config.telegram.bot_token,
            delivery.channel_id,
            delivery.discussion_chat_id,
            delivery,
        )
    )
