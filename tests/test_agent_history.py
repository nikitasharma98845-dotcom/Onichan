"""Checks for bounded RAM-only text and inline-image conversation retention."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot_src"))
from modules.agent_history import trim_history, MAX_HISTORY_MESSAGES


class AgentHistoryTests(unittest.TestCase):
    def image_turn(self, label):
        return [
            {"role": "user", "content": [
                {"type": "text", "text": label},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,YQ==" }},
            ]},
            {"role": "assistant", "content": "description"},
        ]

    def test_oldest_complete_turns_are_dropped(self):
        messages = []
        for number in range(20):
            messages.extend([
                {"role": "user", "content": f"question {number}"},
                {"role": "assistant", "content": "answer"},
            ])
        result = trim_history(messages)
        self.assertEqual(len(result), MAX_HISTORY_MESSAGES)
        self.assertEqual(result[0]["content"], "question 10")

    def test_only_two_recent_images_are_retained(self):
        result = trim_history(self.image_turn("first") + self.image_turn("second") + self.image_turn("third"))
        self.assertEqual(len(result), 4)
        self.assertEqual(result[0]["content"][0]["text"], "second")

    def test_text_memory_is_bounded(self):
        result = trim_history([
            {"role": "user", "content": "a" * 35_000},
            {"role": "assistant", "content": "answer"},
            {"role": "user", "content": "b" * 35_000},
        ])
        self.assertEqual(len(result), 1)
        self.assertTrue(result[0]["content"].startswith("b"))

    def test_invalid_roles_local_paths_and_urls_are_rejected(self):
        for content in (
            [{"type": "image_url", "image_url": {"url": "file:///etc/passwd"}}],
            [{"type": "image_url", "image_url": {"url": "https://example.invalid/image"}}],
            [{"type": "tool_use", "name": "terminal"}],
        ):
            with self.subTest(content=content), self.assertRaises(ValueError):
                trim_history([{"role": "user", "content": content}])
        with self.assertRaises(ValueError):
            trim_history([{"role": "tool", "content": "invalid"}])

    def test_result_does_not_alias_original_image_blocks(self):
        original = self.image_turn("supplied")
        result = trim_history(original)
        result[0]["content"][0]["text"] = "changed"
        self.assertEqual(original[0]["content"][0]["text"], "supplied")


if __name__ == "__main__":
    unittest.main()