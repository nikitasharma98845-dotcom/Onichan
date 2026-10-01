"""Unit checks for the tool-free owner chat; no external requests."""

import asyncio
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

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
        agent_chat._active_users.clear()
        agent_chat._in_flight.clear()
        agent_chat._session_versions.clear()
        response = SimpleNamespace(content=[SimpleNamespace(type="text", text="A helpful answer.")])
        self.create = AsyncMock(return_value=response)
        agent_chat._client = SimpleNamespace(messages=SimpleNamespace(create=self.create))
        self.status = SimpleNamespace(edit_text=AsyncMock())
        self.message = SimpleNamespace(
            text="Hello", from_user=SimpleNamespace(id=12345),
            chat=SimpleNamespace(type="private"),
            reply_text=AsyncMock(return_value=self.status),
        )
        self.update = SimpleNamespace(
            effective_message=self.message,
            effective_user=self.message.from_user,
            effective_chat=self.message.chat,
        )
        self.context = SimpleNamespace(args=[], user_data={})

    def tearDown(self):
        self.env.stop()
        agent_chat._client = None

    async def test_non_owner_is_refused_without_api_call(self):
        self.update.effective_user = SimpleNamespace(id=999)
        await agent_chat.agent_command(self.update, self.context)
        self.create.assert_not_awaited()
        self.assertFalse(agent_chat._active_users)

    async def test_owner_group_is_refused_without_api_call(self):
        self.update.effective_chat = SimpleNamespace(type="group")
        await agent_chat.agent_command(self.update, self.context)
        self.create.assert_not_awaited()
        self.assertFalse(agent_chat._active_users)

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
        request = self.create.await_args.kwargs
        self.assertEqual(request["model"], "claude-sonnet-5")
        self.assertEqual(request["max_tokens"], 8192)
        self.assertNotIn("tools", request)
        self.assertEqual(len(request["messages"]), 3)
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
        async def pending(**kwargs):
            entered.set()
            await release.wait()
            return SimpleNamespace(content=[SimpleNamespace(type="text", text="old answer")])
        self.create.side_effect = pending
        self.context.args = ["Hello"]
        task = asyncio.create_task(agent_chat.agent_command(self.update, self.context))
        await entered.wait()
        await agent_chat.agent_reset(self.update, self.context)
        release.set()
        await task
        self.assertNotIn(agent_chat.AGENT_HISTORY_KEY, self.context.user_data)
        self.assertIn("discarded", self.status.edit_text.await_args.args[0])

    async def _check_cancel_during_delivery(self, cancel, edit_fails=False):
        entered, release = asyncio.Event(), asyncio.Event()
        self.create.return_value = SimpleNamespace(
            content=[SimpleNamespace(type="text", text="answer " * 2000)]
        )
        async def paused_edit(*args, **kwargs):
            entered.set()
            await release.wait()
            if edit_fails:
                raise RuntimeError("simulated Telegram edit failure")
        self.status.edit_text.side_effect = paused_edit
        self.context.args = ["Hello"]
        task = asyncio.create_task(agent_chat.agent_command(self.update, self.context))
        await entered.wait()
        await cancel(self.update, self.context)
        release.set()
        await task
        # Only the initial status and reset/exit acknowledgment, no stale chunks.
        self.assertEqual(self.message.reply_text.await_count, 2)
        self.assertNotIn(agent_chat.AGENT_HISTORY_KEY, self.context.user_data)

    async def test_exit_stops_remaining_delivery_chunks(self):
        await self._check_cancel_during_delivery(agent_chat.agent_exit)

    async def test_reset_stops_remaining_delivery_chunks(self):
        await self._check_cancel_during_delivery(agent_chat.agent_reset)

    async def test_reset_stops_failed_edit_fallback(self):
        await self._check_cancel_during_delivery(agent_chat.agent_reset, edit_fails=True)

    def test_long_answers_are_chunked_without_markup(self):
        text = "<example> " * 2000
        chunks = agent_chat._split_for_telegram(text)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 3800 for chunk in chunks))


if __name__ == "__main__":
    unittest.main()