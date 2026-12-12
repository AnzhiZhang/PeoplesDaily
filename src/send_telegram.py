import asyncio
import datetime
import json
import os
import time
from pathlib import Path

from telegram import InputMediaPhoto
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter
from pydantic import BaseModel, Field
from telegram.ext import Application
from telegram.helpers import escape_markdown

from .config import Config
from .peoples_daily import Page, TodayPeopleDaily

__all__ = [
    'send_telegram',
]

MAX_MESSAGE_LEN = 3900


class TelegramDelivery(BaseModel):
    path: Path = Field(exclude=True)
    channel_id: int
    discussion_chat_id: int
    caption: str
    chunks: list[str]
    channel_message_id: int | None = None
    forward_id: int | None = None
    replies_sent: int = 0
    pending: str | None = None
    completed: bool = False

    @classmethod
    def load(cls, path: Path, **values) -> 'TelegramDelivery':
        if not path.exists():
            return cls(path=path, **values)
        # never treat unreadable delivery progress as a fresh send
        delivery = cls.model_validate({
            **json.loads(path.read_text('utf-8')), 'path': path,
        })
        if (
            delivery.channel_id != values['channel_id']
            or delivery.discussion_chat_id != values['discussion_chat_id']
        ):
            raise ValueError('Telegram destination differs from saved delivery')
        return delivery

    def save(self) -> None:
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(self.model_dump_json(indent=4), 'utf-8')
        os.replace(temporary, self.path)


def esc(text: str) -> str:
    return escape_markdown(text, version=2)


def build_header(daily: TodayPeopleDaily) -> str:
    date = datetime.date.fromisoformat(daily.data.date)
    weekday = '一二三四五六日'[date.weekday()]
    return (
        f"*[{date:%Y年%m月%d日}]({daily.home_url}) 星期{weekday}｜"
        f"今日{daily.data.page_count}版*"
    )


def build_page_section(page: Page) -> str:
    lines = [f"*[{esc(page.title)}]({page.html_url})*", ""]
    for article in page.articles:
        lines.append(f"  \\- [{esc(article.title)}]({article.url})")
    return "\n".join(lines)


def split_message(text: str, max_len: int = MAX_MESSAGE_LEN) -> list[str]:
    if len(text) <= max_len:
        return [text]

    parts: list[str] = []
    buf: list[str] = []
    buf_len = 0

    for line in text.splitlines(keepends=True):
        if len(line) > max_len:
            if buf:
                parts.append("".join(buf).rstrip("\n"))
                buf, buf_len = [], 0
            for i in range(0, len(line), max_len):
                parts.append(line[i: i + max_len].rstrip("\n"))
            continue

        if buf_len + len(line) > max_len and buf:
            parts.append("".join(buf).rstrip("\n"))
            buf, buf_len = [line], len(line)
        else:
            buf.append(line)
            buf_len += len(line)

    if buf:
        parts.append("".join(buf).rstrip("\n"))

    return [p for p in parts if p.strip()]


def build_messages(daily: TodayPeopleDaily) -> list[str]:
    sections = [build_page_section(page) for page in daily.pages]

    # merge small sections
    merged: list[str] = []
    buf, buf_len = [], 0
    for section in sections:
        if not section.strip():
            continue
        candidate = ("\n\n" if buf else "") + section
        if buf_len + len(candidate) > MAX_MESSAGE_LEN:
            merged.append("".join(buf))
            buf, buf_len = [section], len(section)
        else:
            buf.append(candidate)
            buf_len += len(candidate)
    if buf:
        merged.append("".join(buf))

    # split long messages
    chunks: list[str] = []
    for text in merged:
        chunks.extend(split_message(text))

    return chunks


def build_highlight(highlight: dict, source_pages: dict[str, str]) -> str:
    # source links in parentheses after title
    links = "、".join(
        f"[{source_pages[source['url']]}]({source['url']})"
        for source in highlight['sources']
    )

    blocks = [f"*{esc(highlight['title'])}* \\({links}\\)"]
    blocks.extend(esc(p) for p in highlight['paragraphs'])

    return "\n\n".join(blocks)


def build_digest_message(daily: TodayPeopleDaily) -> str:
    digest = daily.data.digest
    header = build_header(daily)

    # build sections as blocks
    sections: list[tuple[str, list[str]]] = []
    source_pages = {
        article.url: f'第{int(page.page):02d}版'
        for page in daily.pages
        for article in page.articles
    }
    highlights = [
        build_highlight(h, source_pages) for h in digest.highlights
    ]
    sections.append(("*今日要点*", highlights))
    commentary = [
        f"*[{esc(c['title'])}]({c['url']})*\n{esc(c['point'])}"
        for c in digest.commentary
    ]
    if commentary:
        sections.append(("*评论风向*", commentary))

    # include every digest block; split into replies when sending
    blocks = [header]
    for title, items in sections:
        if items:
            blocks.append(title)
            blocks.extend(items)
    return "\n\n".join(blocks)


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
            offset=offset, timeout=1, allowed_updates=["message"]
        )
        for upd in updates:
            offset = upd.update_id + 1
            msg = upd.message
            if not msg or msg.chat.id != discussion_chat_id:
                continue

            # match the forward of exactly this channel message
            origin = getattr(msg, "forward_origin", None)
            if (
                getattr(msg, "is_automatic_forward", False)
                and getattr(origin, "message_id", None) == channel_message_id
            ):
                return msg.message_id

        await asyncio.sleep(0.4)

    raise RuntimeError("Timeout waiting for auto-forward message")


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
            f'check the channel and reconcile {delivery.path} before retrying'
        )
    if delivery.completed:
        return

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
        # send the channel post only once, before resuming discussion replies
        if delivery.channel_message_id is None:
            media = [
                InputMediaPhoto(
                    path.read_bytes(), filename=path.name,
                    caption=caption if index == 0 else None,
                    parse_mode=ParseMode.MARKDOWN_V2 if index == 0 else None
                )
                for index, path in enumerate(images)
            ]
            delivery.pending = 'album' if media else 'channel post'
            delivery.save()
            try:
                if media:
                    messages = await app.bot.send_media_group(
                        chat_id=channel_id, media=media
                    )
                    message_id = messages[0].message_id
                else:
                    message = await app.bot.send_message(
                        chat_id=channel_id, text=caption,
                        parse_mode=ParseMode.MARKDOWN_V2,
                        disable_web_page_preview=True
                    )
                    message_id = message.message_id
            except (BadRequest, Forbidden, RetryAfter):
                delivery.pending = None
                delivery.save()
                raise
            except NetworkError as error:
                # delivery may have succeeded; keep the write-ahead marker
                raise RuntimeError(
                    'Telegram channel post outcome is unknown '
                    f'({type(error).__name__}: {error}); '
                    f'check the channel and reconcile {delivery.path}; '
                    'automatic resend is blocked'
                ) from None
            delivery.channel_message_id = message_id
            delivery.pending = None
            delivery.save()

        # persist the discussion target before sending replies
        if delivery.forward_id is None:
            delivery.forward_id = await wait_for_forward(
                app, discussion_chat_id, delivery.channel_message_id
            )
            delivery.save()

        for index in range(delivery.replies_sent, len(chunks)):
            delivery.pending = f'reply {index + 1}'
            delivery.save()
            try:
                await app.bot.send_message(
                    chat_id=discussion_chat_id,
                    text=chunks[index],
                    parse_mode=ParseMode.MARKDOWN_V2,
                    reply_to_message_id=delivery.forward_id,
                    disable_web_page_preview=True
                )
            except (BadRequest, Forbidden, RetryAfter):
                delivery.pending = None
                delivery.save()
                raise
            except NetworkError as error:
                raise RuntimeError(
                    f'Telegram reply {index + 1} outcome is unknown '
                    f'({type(error).__name__}: {error}); '
                    f'check the discussion and reconcile {delivery.path}; '
                    'automatic resend is blocked'
                ) from None
            delivery.replies_sent = index + 1
            delivery.pending = None
            delivery.save()
        delivery.completed = True
        delivery.save()


def send_telegram(
        config: Config,
        today_peoples_daily: TodayPeopleDaily
) -> None:
    # skip if already sent
    if today_peoples_daily.status.telegram_sent:
        today_peoples_daily.logger.info(
            'Telegram send skipped (already done)'
        )
        return

    # use text when image generation failed
    intro = today_peoples_daily.data.images.intro
    caption = build_header(today_peoples_daily)
    if intro:
        caption += f"\n\n{esc(intro)}"
    chunks = (
        split_message(build_digest_message(today_peoples_daily))
        if today_peoples_daily.data.digest else []
    )
    chunks.extend(build_messages(today_peoples_daily))
    if not today_peoples_daily.image_paths:
        today_peoples_daily.logger.warning(
            'Telegram images unavailable; sending a text post'
        )

    # keep the original copy and progress across retries and restarts
    delivery = TelegramDelivery.load(
        Path(today_peoples_daily.dir_path) / 'telegram.json',
        channel_id=config.telegram.channel_id,
        discussion_chat_id=config.telegram.discussion_chat_id,
        caption=caption, chunks=chunks,
    )
    asyncio.run(send_messages(
        delivery.caption, today_peoples_daily.image_paths, delivery.chunks,
        config.telegram.bot_token,
        delivery.channel_id, delivery.discussion_chat_id, delivery
    ))

    # telegram_sent still means both the channel post and replies completed
    today_peoples_daily.status.telegram_sent = True
    today_peoples_daily.logger.info('Sent to Telegram')
