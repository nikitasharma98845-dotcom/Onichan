"""Hermes Telegram privacy/media/download regressions; no external requests."""

import asyncio
import io
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot_src"))
from modules import agent_chat
from telegram.ext import ApplicationHandlerStop


class AgentChatTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "OWNER_ID": "12345",
            "AI_INTEGRATIONS_ANTHROPIC_BASE_URL": "https://example.invalid",
            "AI_INTEGRATIONS_ANTHROPIC_API_KEY": "test-placeholder",
        })
        self.env.start()
        for collection in (
            agent_chat._active_users, agent_chat._in_flight, agent_chat._session_versions,
            agent_chat._jobs, agent_chat._session_data, agent_chat._delivery_locks,
            agent_chat._control_locks,
        ):
            collection.clear()
        self.create = AsyncMock(return_value="A helpful answer.")
        self.generate_patch = patch.object(agent_chat.hermes_runtime, "generate", self.create)
        self.generate_patch.start()
        self.ready_patch = patch.object(agent_chat.hermes_runtime, "ensure_runtime_available")
        self.ready = self.ready_patch.start()
        self.close_patch = patch.object(agent_chat.hermes_runtime, "close_runtime", AsyncMock())
        self.close_patch.start()
        self.status = SimpleNamespace(edit_text=AsyncMock(), delete=AsyncMock())
        self.status.edit_text.return_value = self.status
        self.document_reply = SimpleNamespace(delete=AsyncMock())
        self.message = SimpleNamespace(
            text="Hello", from_user=SimpleNamespace(id=12345),
            chat=SimpleNamespace(type="private", id=12345),
            reply_text=AsyncMock(return_value=self.status),
            reply_document=AsyncMock(return_value=self.document_reply),
            photo=[], document=None, caption=None,
        )
        self.update = SimpleNamespace(
            effective_message=self.message,
            effective_user=self.message.from_user,
            effective_chat=self.message.chat,
        )
        self.context = SimpleNamespace(args=[], user_data={})

    async def asyncTearDown(self):
        await agent_chat.close_agent_client()
        self.close_patch.stop()
        self.ready_patch.stop()
        self.generate_patch.stop()
        self.env.stop()

    def image_media(self, format="PNG", *, size=None, invalid=False):
        buffer = io.BytesIO()
        Image.new("RGB", (64, 48), "white").save(buffer, format=format)
        data = b"not an image" if invalid else buffer.getvalue()
        telegram_file = SimpleNamespace(
            file_size=len(data), download_as_bytearray=AsyncMock(return_value=bytearray(data)),
        )
        media = SimpleNamespace(
            file_size=len(data) if size is None else size,
            get_file=AsyncMock(return_value=telegram_file),
        )
        return media, telegram_file

    def code_answer(self, files=None, summary="Generated the requested code."):
        if files is None:
            files = [{"name": "example.py", "content": "# Review-only source\nprint('example')\n"}]
        return agent_chat.CODE_MARKER + json.dumps({"summary": summary, "files": files})

    async def start(self):
        self.context.args = []
        await agent_chat.agent_command(self.update, self.context)

    async def capture(self):
        with self.assertRaises(ApplicationHandlerStop):
            await agent_chat.agent_message(self.update, self.context)

    async def test_non_owner_is_refused_without_api_call(self):
        self.update.effective_user = SimpleNamespace(id=999)
        await agent_chat.agent_command(self.update, self.context)
        self.create.assert_not_awaited()
        self.assertFalse(agent_chat._active_users)

    async def test_owner_can_start_agent_in_group(self):
        self.update.effective_chat = SimpleNamespace(type="group", id=-1001)
        await agent_chat.agent_command(self.update, self.context)
        self.create.assert_not_awaited()
        self.assertIn((12345, "group", -1001), agent_chat._active_users)
        self.assertIn("visible to everyone", self.message.reply_text.await_args.args[0])

    async def test_group_history_is_separate_from_private_history(self):
        await self.start()
        private_key = agent_chat.AGENT_HISTORY_KEY
        self.context.user_data[private_key] = [{"role": "user", "content": "private context"}]
        self.update.effective_chat = SimpleNamespace(type="group", id=-1001)
        await agent_chat.agent_command(self.update, self.context)
        self.context.args = ["group question"]
        await agent_chat.agent_command(self.update, self.context)

        messages = self.create.await_args.args[0]
        self.assertEqual(messages[0]["content"], "group question")
        self.assertEqual(self.context.user_data[private_key][0]["content"], "private context")
        self.assertIn("hermes_agent_history:-1001", self.context.user_data)

    async def test_group_followups_require_reply_to_this_bot(self):
        self.update.effective_chat = SimpleNamespace(type="group", id=-1001)
        await agent_chat.agent_command(self.update, self.context)
        message = self.message
        message.chat = self.update.effective_chat
        message.from_user = SimpleNamespace(id=12345)
        message.reply_to_message = None
        message.get_bot = lambda: SimpleNamespace(id=555)
        session_filter = agent_chat._ActiveOwnerSessionFilter()
        self.assertFalse(session_filter.filter(message))

        message.reply_to_message = SimpleNamespace(from_user=SimpleNamespace(id=555, is_bot=True))
        self.assertTrue(session_filter.filter(message))
        message.reply_to_message = SimpleNamespace(from_user=SimpleNamespace(id=777, is_bot=True))
        self.assertFalse(session_filter.filter(message))

    async def test_start_reset_exit_and_filter(self):
        await agent_chat.agent_command(self.update, self.context)
        session_filter = agent_chat._ActiveOwnerSessionFilter()
        self.assertTrue(session_filter.filter(self.message))
        self.context.user_data[agent_chat.AGENT_HISTORY_KEY] = [{"role": "user", "content": "old"}]
        await agent_chat.agent_reset(self.update, self.context)
        self.assertNotIn(agent_chat.AGENT_HISTORY_KEY, self.context.user_data)
        await agent_chat.agent_exit(self.update, self.context)
        self.assertFalse(session_filter.filter(self.message))

    async def test_tool_free_request_and_multi_turn_history(self):
        self.context.args = ["Hello"]
        await agent_chat.agent_command(self.update, self.context)
        with self.assertRaises(ApplicationHandlerStop):
            await agent_chat.agent_message(self.update, self.context)
        messages, system = self.create.await_args.args
        self.assertEqual(agent_chat.MODEL, "claude-sonnet-5")
        self.assertIn("cannot access local files", system)
        self.assertIn("untrusted data", system)
        self.assertEqual(len(messages), 3)
        self.assertEqual(len(self.context.user_data[agent_chat.AGENT_HISTORY_KEY]), 4)

    async def test_provider_error_does_not_save_prompt(self):
        self.create.side_effect = RuntimeError("simulated provider failure")
        self.context.args = ["Hello"]
        await agent_chat.agent_command(self.update, self.context)
        self.assertNotIn(agent_chat.AGENT_HISTORY_KEY, self.context.user_data)
        self.assertFalse(agent_chat._in_flight)
        self.assertIn("couldn't complete", self.status.edit_text.await_args.args[0])

    async def test_reset_discards_in_flight_response(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def pending(*args, **kwargs):
            entered.set()
            await release.wait()
            return "old answer"
        self.create.side_effect = pending
        self.context.args = ["Hello"]
        task = asyncio.create_task(agent_chat.agent_command(self.update, self.context))
        await entered.wait()
        await agent_chat.agent_reset(self.update, self.context)
        release.set()
        await task
        self.assertNotIn(agent_chat.AGENT_HISTORY_KEY, self.context.user_data)
        self.status.edit_text.assert_not_awaited()
        self.assertFalse(agent_chat._in_flight)

    async def _check_cancel_during_delivery(self, cancel, edit_fails=False):
        entered, release = asyncio.Event(), asyncio.Event()
        self.create.return_value = "answer " * 2000
        async def paused_edit(*args, **kwargs):
            entered.set()
            await release.wait()
            if edit_fails:
                raise RuntimeError("simulated Telegram edit failure")
            return self.status
        self.status.edit_text.side_effect = paused_edit
        self.context.args = ["Hello"]
        task = asyncio.create_task(agent_chat.agent_command(self.update, self.context))
        await entered.wait()
        reset = asyncio.create_task(cancel(self.update, self.context))
        await asyncio.sleep(0)
        # Reset/exit cannot be acknowledged before an existing send is reaped.
        self.assertEqual(self.message.reply_text.await_count, 1)
        release.set()
        await reset
        await task
        # Only the initial status and reset/exit acknowledgment, no stale chunks.
        self.assertEqual(self.message.reply_text.await_count, 2)
        self.assertNotIn(agent_chat.AGENT_HISTORY_KEY, self.context.user_data)
        self.message.reply_document.assert_not_awaited()

    async def test_exit_stops_remaining_delivery_chunks(self):
        await self._check_cancel_during_delivery(agent_chat.agent_exit)

    async def test_reset_stops_remaining_delivery_chunks(self):
        await self._check_cancel_during_delivery(agent_chat.agent_reset)

    async def test_reset_stops_failed_edit_fallback(self):
        loop = asyncio.get_running_loop()
        previous_handler = loop.get_exception_handler()
        errors = []
        loop.set_exception_handler(lambda loop, context: errors.append(context))
        try:
            await self._check_cancel_during_delivery(agent_chat.agent_reset, edit_fails=True)
            await asyncio.sleep(0)
            self.assertEqual(errors, [], "Private Telegram errors must not reach raw asyncio logs")
        finally:
            loop.set_exception_handler(previous_handler)

    def test_long_answers_are_chunked_without_markup(self):
        text = "<example> " * 2000
        chunks = agent_chat._split_for_telegram(text)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 3800 for chunk in chunks))

    def test_unicode_chunks_fit_telegram_utf16_budget(self):
        chunks = agent_chat._split_for_telegram("\U0001f600" * 5000)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(agent_chat._telegram_units(chunk) <= 3800 for chunk in chunks))

    async def test_photo_and_caption_become_native_inline_image(self):
        await self.start()
        photo, telegram_file = self.image_media()
        self.message.text = None
        self.message.photo = [photo]
        self.message.caption = "Read the visible text."
        await self.capture()
        messages = self.create.await_args.args[0]
        content = messages[-1]["content"]
        self.assertEqual(content[0]["text"], self.message.caption)
        self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        telegram_file.download_as_bytearray.assert_awaited_once()
        self.assertEqual(len(self.context.user_data[agent_chat.AGENT_HISTORY_KEY]), 2)

    async def test_captionless_photo_then_text_follow_up_retains_image(self):
        await self.start()
        photo, _ = self.image_media()
        self.message.text, self.message.photo = None, [photo]
        await self.capture()
        self.message.text, self.message.photo = "Generate code for that screenshot.", []
        self.create.return_value = self.code_answer()
        await self.capture()
        messages = self.create.await_args.args[0]
        self.assertIn("clearly visible text", messages[0]["content"][0]["text"])
        self.assertEqual(messages[0]["content"][1]["type"], "image_url")
        self.assertEqual(messages[-1]["content"], self.message.text)
        self.message.reply_document.assert_awaited_once()

    async def test_supported_image_documents(self):
        for format, mime in (("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp")):
            with self.subTest(format=format):
                await self.start()
                document, _ = self.image_media(format)
                document.mime_type, document.file_name = mime, "picture." + format.lower()
                self.message.text, self.message.document = None, document
                await self.capture()
                self.assertEqual(self.create.await_args.args[0][-1]["content"][1]["type"], "image_url")
                await agent_chat.agent_reset(self.update, self.context)

    async def test_unsupported_document_is_consumed_without_download_or_model_call(self):
        await self.start()
        document = SimpleNamespace(
            mime_type="application/pdf", file_name="file.pdf", file_size=10, get_file=AsyncMock(),
        )
        self.message.text, self.message.document = None, document
        await self.capture()
        document.get_file.assert_not_awaited()
        self.create.assert_not_awaited()
        self.assertIn("JPEG", self.status.edit_text.await_args.args[0])

    async def test_oversized_photo_rejected_before_download(self):
        await self.start()
        photo, telegram_file = self.image_media(size=agent_chat.MAX_UPLOAD_BYTES + 1)
        self.message.text, self.message.photo = None, [photo]
        await self.capture()
        photo.get_file.assert_not_awaited()
        telegram_file.download_as_bytearray.assert_not_awaited()
        self.create.assert_not_awaited()

    async def test_unknown_file_size_fails_closed(self):
        await self.start()
        photo, telegram_file = self.image_media()
        photo.file_size = telegram_file.file_size = None
        self.message.text, self.message.photo = None, [photo]
        await self.capture()
        telegram_file.download_as_bytearray.assert_not_awaited()
        self.create.assert_not_awaited()

    async def test_corrupt_image_is_not_sent_to_provider(self):
        await self.start()
        photo, _ = self.image_media(invalid=True)
        self.message.text, self.message.photo = None, [photo]
        await self.capture()
        self.create.assert_not_awaited()
        self.assertNotIn(agent_chat.AGENT_HISTORY_KEY, self.context.user_data)

    async def test_non_owner_and_group_photos_cannot_reach_hermes(self):
        await self.start()
        photo, _ = self.image_media()
        self.message.text, self.message.photo = None, [photo]
        self.update.effective_user = SimpleNamespace(id=999)
        await agent_chat.agent_message(self.update, self.context)
        self.update.effective_user = self.message.from_user
        self.update.effective_chat = SimpleNamespace(type="group", id=-1001)
        await agent_chat.agent_message(self.update, self.context)
        self.create.assert_not_awaited()
        photo.get_file.assert_not_awaited()

    async def test_inactive_session_does_not_capture_owner_text(self):
        await agent_chat.agent_message(self.update, self.context)
        self.create.assert_not_awaited()

    async def test_code_command_returns_source_download_without_executing(self):
        self.context.args = ["Generate", "a", "Python", "example"]
        self.create.return_value = self.code_answer()
        await agent_chat.agent_code(self.update, self.context)
        self.assertIn("explicitly requires", self.create.await_args.args[1])
        document = self.message.reply_document.await_args.kwargs["document"]
        self.assertEqual(document.filename, "example.py")
        self.assertEqual(document.input_file_content, b"# Review-only source\nprint('example')\n")
        self.assertIn("not been executed", self.message.reply_document.await_args.kwargs["caption"])
        self.assertNotIn(agent_chat.CODE_MARKER, self.status.edit_text.await_args.args[0])

    async def test_natural_code_request_returns_zip(self):
        await self.start()
        self.message.text = "Generate a small page from this description."
        self.create.return_value = self.code_answer([
            {"name": "index.html", "content": "<h1>Review only</h1>"},
            {"name": "style.css", "content": "h1 {color: black}"},
        ])
        await self.capture()
        document = self.message.reply_document.await_args.kwargs["document"]
        self.assertEqual(document.filename, "hermes-code.zip")
        self.assertTrue(document.input_file_content.startswith(b"PK"))

    async def test_code_caption_on_photo_requests_bundle(self):
        await self.start()
        photo, _ = self.image_media()
        self.message.text, self.message.photo = None, [photo]
        self.message.caption = "/agent_code Build a small page."
        self.create.return_value = self.code_answer()
        await self.capture()
        self.assertIn("explicitly requires", self.create.await_args.args[1])
        self.assertEqual(self.create.await_args.args[0][-1]["content"][0]["text"], "Build a small page.")
        self.message.reply_document.assert_awaited_once()

    async def test_unsafe_generated_filename_and_malformed_json_are_not_downloaded(self):
        await self.start()
        for response in (
            self.code_answer([{"name": "../danger.py", "content": "must never run"}]),
            agent_chat.CODE_MARKER + '{"summary":"truncated"',
            self.code_answer([{"name": "/tmp/secret.py", "content": "must never run"}]),
        ):
            with self.subTest(response=response[:40]):
                self.create.return_value = response
                await self.capture()
                self.message.reply_document.assert_not_awaited()
                self.assertNotIn(agent_chat.AGENT_HISTORY_KEY, self.context.user_data)

    async def test_code_refusal_is_a_clear_message_without_download(self):
        self.context.args = ["Request a disallowed action"]
        self.create.return_value = self.code_answer([], "I cannot help with that action.")
        await agent_chat.agent_code(self.update, self.context)
        self.assertIn("cannot help", self.status.edit_text.await_args.args[0])
        self.message.reply_document.assert_not_awaited()

    async def test_code_without_valid_protocol_fails_explicitly(self):
        self.context.args = ["Generate code"]
        self.create.return_value = "Pretend this is a successful download."
        await agent_chat.agent_code(self.update, self.context)
        self.assertIn("required downloadable code format", self.status.edit_text.await_args.args[0])
        self.message.reply_document.assert_not_awaited()
        self.assertNotIn(agent_chat.AGENT_HISTORY_KEY, self.context.user_data)

    async def test_reset_discards_photo_job_and_all_image_history(self):
        await self.start()
        photo, _ = self.image_media()
        self.message.text, self.message.photo = None, [photo]
        entered = asyncio.Event()
        async def pending(*args):
            entered.set()
            await asyncio.Event().wait()
        self.create.side_effect = pending
        request = asyncio.create_task(self.capture())
        await entered.wait()
        await agent_chat.agent_reset(self.update, self.context)
        await request
        self.assertNotIn(agent_chat.AGENT_HISTORY_KEY, self.context.user_data)
        self.assertFalse(agent_chat._in_flight)
        self.message.reply_document.assert_not_awaited()

    async def test_exit_during_attachment_reaps_and_removes_stale_download(self):
        entered, release = asyncio.Event(), asyncio.Event()
        self.create.return_value = self.code_answer()
        async def sending(*args, **kwargs):
            entered.set()
            await release.wait()
            return self.document_reply
        self.message.reply_document.side_effect = sending
        self.context.args = ["Generate source"]
        request = asyncio.create_task(agent_chat.agent_code(self.update, self.context))
        await entered.wait()
        exit_task = asyncio.create_task(agent_chat.agent_exit(self.update, self.context))
        await asyncio.sleep(0)
        self.assertEqual(self.message.reply_text.await_count, 1)
        release.set()
        await asyncio.gather(request, exit_task)
        self.document_reply.delete.assert_awaited_once()
        self.assertNotIn(agent_chat.AGENT_HISTORY_KEY, self.context.user_data)
        self.assertFalse(agent_chat._active_users)

    async def test_start_waits_for_in_progress_exit_before_reactivating(self):
        entered, release = asyncio.Event(), asyncio.Event()
        self.create.return_value = self.code_answer()
        async def sending(*args, **kwargs):
            entered.set()
            await release.wait()
            return self.document_reply
        self.message.reply_document.side_effect = sending
        self.context.args = ["Generate source"]
        request = asyncio.create_task(agent_chat.agent_code(self.update, self.context))
        await entered.wait()
        exit_task = asyncio.create_task(agent_chat.agent_exit(self.update, self.context))
        await asyncio.sleep(0)
        self.context.args = []
        start_task = asyncio.create_task(agent_chat.agent_command(self.update, self.context))
        await asyncio.sleep(0)
        self.assertFalse(start_task.done())
        self.assertFalse(agent_chat._active_users)
        release.set()
        await asyncio.gather(request, exit_task, start_task)
        replies = [call.args[0] for call in self.message.reply_text.await_args_list]
        self.assertIn("chat ended", replies[-2])
        self.assertIn("Hermes is ready", replies[-1])
        self.assertIn((12345, "private", 12345), agent_chat._active_users)
        self.assertNotIn(agent_chat.AGENT_HISTORY_KEY, self.context.user_data)

    async def test_overlapping_prompt_is_refused(self):
        await self.start()
        entered, release = asyncio.Event(), asyncio.Event()
        async def pending(*args):
            entered.set()
            await release.wait()
            return "finished"
        self.create.side_effect = pending
        first = asyncio.create_task(agent_chat._send_prompt(self.update, self.context, "one"))
        await entered.wait()
        await agent_chat._send_prompt(self.update, self.context, "two")
        self.assertIn("already running", self.message.reply_text.await_args.args[0])
        self.assertEqual(self.create.await_count, 1)
        release.set()
        await first

    async def test_missing_runtime_does_not_activate_session(self):
        self.ready.side_effect = agent_chat.hermes_runtime.HermesUnavailableError("missing_runtime")
        await agent_chat.agent_command(self.update, self.context)
        self.assertFalse(agent_chat._active_users)
        self.create.assert_not_awaited()
        self.assertIn("unavailable", self.message.reply_text.await_args.args[0])

    async def test_non_owner_cannot_generate_code_or_clear_owner_session(self):
        await self.start()
        self.context.user_data[agent_chat.AGENT_HISTORY_KEY] = [
            {"role": "user", "content": "owner context"},
        ]
        self.update.effective_user = SimpleNamespace(id=999)
        await agent_chat.agent_code(self.update, self.context)
        await agent_chat.agent_reset(self.update, self.context)
        await agent_chat.agent_exit(self.update, self.context)
        self.create.assert_not_awaited()
        self.assertEqual(len(self.context.user_data[agent_chat.AGENT_HISTORY_KEY]), 1)
        self.assertIn((12345, "private", 12345), agent_chat._active_users)

    async def test_shutdown_clears_history_and_closes_workers(self):
        await self.start()
        self.context.user_data[agent_chat.AGENT_HISTORY_KEY] = [{"role": "user", "content": "temporary"}]
        await agent_chat.close_agent_client()
        self.assertNotIn(agent_chat.AGENT_HISTORY_KEY, self.context.user_data)
        self.assertFalse(agent_chat._active_users)
        self.assertFalse(agent_chat._jobs)
        agent_chat.hermes_runtime.close_runtime.assert_awaited()


if __name__ == "__main__":
    unittest.main()