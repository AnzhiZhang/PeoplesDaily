import datetime
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from telegram import InputFile
from telegram.error import BadRequest, TimedOut

from backend.channels.telegram import (
    MAX_MESSAGE_LEN,
    TelegramDelivery,
    build_digest_message,
    build_messages,
    send_messages,
    split_message,
)
from backend.services.schemas import IssueData


def make_daily():
    return SimpleNamespace(
        data=IssueData(
            date='2026-11-08',
            images={'intro': '简短导读。'},
            page_count=8,
            digest={
                'highlights': [
                    {
                        'title': '今日要点标题',
                        'paragraphs': ['摘要正文。'],
                        'sources': [{'url': 'https://paper.test/article'}],
                    }
                ],
                'commentary': [],
            },
        ),
        home_url='https://paper.test/page',
        pages=[
            SimpleNamespace(
                page='01',
                title='第一版',
                html_url='https://paper.test/page',
                articles=[
                    SimpleNamespace(
                        title='完整目录文章', url='https://paper.test/article'
                    )
                ],
            )
        ],
        image_paths=[
            Path('/issue/images/01-frontpage.png'),
            Path('/issue/images/02-highlights.png'),
        ],
        dir_path='/issue',
        logger=MagicMock(),
    )


def progress(**values):
    delivery = TelegramDelivery(**values)
    delivery._repository = MagicMock()
    delivery._date = datetime.date(2026, 11, 7)
    return delivery


class TelegramTests(unittest.TestCase):
    def test_digest_header_and_toc_are_separate(self):
        daily = make_daily()
        digest = build_digest_message(daily)
        self.assertEqual(
            digest.splitlines()[0],
            '*[2026年11月08日](https://paper.test/page) 星期日｜今日8版*',
        )
        self.assertNotIn('AI 摘要', digest)
        self.assertIn('摘要正文。', digest)
        self.assertNotIn('完整目录文章', digest)
        toc = '\n\n'.join(build_messages(daily))
        self.assertTrue(toc.startswith('*[第一版](https://paper.test/page)*'))
        self.assertNotIn('今日目录', toc)
        self.assertIn('完整目录文章', toc)
        self.assertNotIn('摘要正文。', toc)

    def test_digest_source_links_show_page_numbers(self):
        daily = make_daily()
        daily.pages.append(
            SimpleNamespace(
                page='03',
                articles=[SimpleNamespace(url='https://paper.test/other')],
            )
        )
        highlight = daily.data.digest.highlights[0]
        highlight['sources'].append({'url': 'https://paper.test/other'})
        digest = build_digest_message(daily)
        self.assertIn(
            '[第01版](https://paper.test/article)、'
            '[第03版](https://paper.test/other)',
            digest,
        )
        self.assertNotIn('原文', digest)

    def test_long_toc_preserves_every_article(self):
        daily = make_daily()
        daily.pages[0].articles = [
            SimpleNamespace(
                title=f'新闻{index}' + '字' * 80,
                url=f'https://paper.test/article/{index}',
            )
            for index in range(100)
        ]
        chunks = build_messages(daily)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= MAX_MESSAGE_LEN for chunk in chunks))
        toc = '\n'.join(chunks)
        for article in daily.pages[0].articles:
            self.assertIn(f']({article.url})', toc)

    def test_long_digest_keeps_all_paragraphs_for_discussion(self):
        daily = make_daily()
        paragraphs = ['甲' * 2000, '乙' * 2000, '丙' * 2000]
        daily.data.digest.highlights[0]['paragraphs'] = paragraphs
        full = build_digest_message(daily)
        self.assertGreater(len(full), MAX_MESSAGE_LEN)
        for paragraph in paragraphs:
            self.assertIn(paragraph, full)
        chunks = split_message(full)
        self.assertTrue(all(len(chunk) <= MAX_MESSAGE_LEN for chunk in chunks))
        for paragraph in paragraphs:
            self.assertIn(paragraph, '\n'.join(chunks))


class TelegramDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_album_with_digest_and_toc_as_replies(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        images = [Path(directory) / f'{index}.png' for index in range(3)]
        for path in images:
            path.write_bytes(b'image')
        app = MagicMock()
        app.bot.send_media_group = AsyncMock(
            return_value=[
                SimpleNamespace(message_id=12),
                SimpleNamespace(message_id=13),
                SimpleNamespace(message_id=14),
            ]
        )
        delivery = progress(
            channel_id=-1,
            discussion_chat_id=-2,
            caption='导读',
            chunks=['完整摘要', '目录一', '目录二'],
        )

        async def send_reply(**kwargs):
            delivery._repository.save_publication.assert_not_called()

        app.bot.send_message = AsyncMock(side_effect=send_reply)
        with (
            patch('backend.channels.telegram.Application') as factory,
            patch(
                'backend.channels.telegram.wait_for_forward',
                new_callable=AsyncMock,
                return_value=34,
            ) as forward,
        ):
            builder = factory.builder.return_value.token.return_value
            builder.build.return_value = app
            await send_messages(
                '导读',
                images,
                ['完整摘要', '目录一', '目录二'],
                'token',
                -1,
                -2,
                delivery,
            )
            builder.read_timeout.assert_called_once_with(120)
            builder.media_write_timeout.assert_called_once_with(120)
            forward.assert_awaited_once_with(app, -2, 12)
        app.bot.get_chat.assert_not_called()
        delivery._repository.save_publication.assert_called_once_with(
            delivery._date,
            'telegram',
            'sent',
            {
                'channel_id': -1,
                'channel_message_id': 12,
                'discussion_chat_id': -2,
                'discussion_message_id': 34,
            },
        )
        app.bot.send_media_group.assert_awaited_once()
        album = app.bot.send_media_group.call_args.kwargs
        self.assertEqual(album['chat_id'], -1)
        self.assertEqual(len(album['media']), 3)
        self.assertEqual(album['media'][0].caption, '导读')
        for item, path in zip(album['media'], images):
            self.assertIsInstance(item.media, InputFile)
            self.assertEqual(item.media.filename, path.name)
            self.assertEqual(item.media.input_file_content, path.read_bytes())
        self.assertTrue(
            all(item.caption is None for item in album['media'][1:])
        )
        calls = app.bot.send_message.await_args_list
        self.assertEqual(len(calls), 3)
        for call, text in zip(calls, ['完整摘要', '目录一', '目录二']):
            self.assertEqual(call.kwargs['chat_id'], -2)
            self.assertEqual(call.kwargs['reply_to_message_id'], 34)
            self.assertEqual(call.kwargs['text'], text)

    async def test_reply_retry_reuses_album_and_completed_replies(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(directory)
        images = [path / 'one.png', path / 'two.png']
        for image in images:
            image.write_bytes(b'image')
        values = dict(
            channel_id=-1,
            discussion_chat_id=-2,
            caption='导读',
            chunks=['摘要', '目录'],
        )
        delivery = progress(**values)
        app = MagicMock()
        app.bot.send_media_group = AsyncMock(
            return_value=[SimpleNamespace(message_id=12)]
        )
        app.bot.send_message = AsyncMock(
            side_effect=[None, BadRequest('reply rejected')]
        )
        with (
            patch('backend.channels.telegram.Application') as factory,
            patch(
                'backend.channels.telegram.wait_for_forward',
                new_callable=AsyncMock,
                return_value=34,
            ) as forward,
        ):
            builder = factory.builder.return_value.token.return_value
            builder.build.return_value = app
            with self.assertRaises(BadRequest):
                await send_messages(
                    '导读', images, values['chunks'], 'token', -1, -2, delivery
                )
            delivery._repository.save_publication.assert_called_once()
            self.assertEqual(
                delivery._repository.save_publication.call_args.args[2],
                'failed',
            )
            saved = delivery._repository.save_publication.call_args.args[3]
            restored = progress(**saved)
            self.assertEqual(restored.replies_sent, 1)
            self.assertIsNone(restored.pending)
            app.bot.send_message.side_effect = None
            await send_messages(
                '导读', images, values['chunks'], 'token', -1, -2, restored
            )
        app.bot.send_media_group.assert_awaited_once()
        forward.assert_awaited_once()
        self.assertEqual(
            [
                call.kwargs['text']
                for call in app.bot.send_message.await_args_list
            ],
            ['摘要', '目录', '目录'],
        )
        self.assertTrue(restored.completed)
        restored._repository.save_publication.assert_called_once()

    async def test_images_unavailable_sends_text_to_channel(self):
        delivery = progress(
            channel_id=-1,
            discussion_chat_id=-2,
            caption='日期',
            chunks=['摘要'],
        )
        app = MagicMock()
        app.bot.send_message = AsyncMock(
            return_value=SimpleNamespace(message_id=12)
        )
        with (
            patch('backend.channels.telegram.Application') as factory,
            patch(
                'backend.channels.telegram.wait_for_forward',
                new_callable=AsyncMock,
                return_value=34,
            ),
        ):
            builder = factory.builder.return_value.token.return_value
            builder.build.return_value = app
            await send_messages('日期', [], ['摘要'], 'token', -1, -2, delivery)
        app.bot.send_media_group.assert_not_called()
        self.assertEqual(
            [
                call.kwargs['chat_id']
                for call in app.bot.send_message.await_args_list
            ],
            [-1, -2],
        )
        self.assertTrue(delivery.completed)

    async def test_reply_timeout_preserves_progress_without_resending(self):
        values = dict(
            channel_id=-1,
            discussion_chat_id=-2,
            caption='导读',
            chunks=['已发摘要', '目录'],
        )
        delivery = progress(
            **values,
            channel_message_id=12,
            discussion_message_id=34,
            replies_sent=1,
        )
        app = MagicMock()
        app.bot.send_message = AsyncMock(side_effect=TimedOut())
        with patch('backend.channels.telegram.Application') as factory:
            builder = factory.builder.return_value.token.return_value
            builder.build.return_value = app
            with self.assertRaisesRegex(RuntimeError, 'reply 2 outcome'):
                await send_messages(
                    '导读', [], values['chunks'], 'token', -1, -2, delivery
                )
            restored = progress(
                **delivery._repository.save_publication.call_args.args[3]
            )
            self.assertEqual(restored.replies_sent, 1)
            self.assertEqual(restored.pending, 'reply 2')
            delivery._repository.save_publication.assert_called_once()
            self.assertEqual(
                delivery._repository.save_publication.call_args.args[2],
                'unknown',
            )
            with self.assertRaisesRegex(RuntimeError, 'reply 2 outcome'):
                await send_messages(
                    '导读', [], values['chunks'], 'token', -1, -2, restored
                )
        restored._repository.save_publication.assert_not_called()
        app.bot.send_message.assert_awaited_once()
        app.bot.send_media_group.assert_not_called()

    async def test_ambiguous_album_progress_blocks_second_send(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        images = [Path(directory) / 'one.png', Path(directory) / 'two.png']
        for image in images:
            image.write_bytes(b'image')
        delivery = progress(
            channel_id=-1,
            discussion_chat_id=-2,
            caption='导读',
            chunks=['摘要'],
        )
        app = MagicMock()
        app.bot.send_media_group = AsyncMock(side_effect=TimedOut())
        with patch('backend.channels.telegram.Application') as factory:
            builder = factory.builder.return_value.token.return_value
            builder.build.return_value = app
            with self.assertRaisesRegex(RuntimeError, 'outcome is unknown'):
                await send_messages(
                    '导读', images, ['摘要'], 'token', -1, -2, delivery
                )
            delivery._repository.save_publication.assert_called_once()
            self.assertEqual(
                delivery._repository.save_publication.call_args.args[2],
                'unknown',
            )
            saved = delivery._repository.save_publication.call_args.args[3]
            self.assertEqual(saved['pending'], 'album')
            restored = progress(**saved)
            with self.assertRaisesRegex(RuntimeError, 'outcome is unknown'):
                await send_messages(
                    '导读', images, ['摘要'], 'token', -1, -2, restored
                )
        app.bot.send_media_group.assert_awaited_once()
