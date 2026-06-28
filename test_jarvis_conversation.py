"""Focused regression tests for Jarvis's conversational command path."""

from __future__ import annotations

import asyncio
import json
import unittest
import uuid
from unittest.mock import patch

import main
from core.jarvis import DEFAULT_TOOL_PERMISSIONS


async def _consume_turn(message: str, conversation_id: str) -> str:
    response = await main.api_jarvis_chat(
        main.ChatRequest(message=message, conversation_id=conversation_id)
    )
    chunks: list[str] = []
    async for chunk in response.body_iterator:
        chunks.append(chunk.decode() if isinstance(chunk, bytes) else chunk)
    return "".join(chunks)


class JarvisConversationTests(unittest.TestCase):
    def test_conversation_history_is_persisted_and_reused(self):
        conversation_id = f"test-{uuid.uuid4().hex[:8]}"
        prompts: list[str] = []

        def fake_llm(messages: list[dict]) -> str:
            system = messages[0]["content"]
            prompts.append(system)
            answer = (
                "Your codename is Nova."
                if "What is my codename?" in system
                else "Understood. I will remember that."
            )
            return json.dumps({
                "thought": "Respond conversationally.",
                "tool": "finish",
                "args": {"answer": answer},
            })

        try:
            with patch.object(main, "_agent_llm_call", fake_llm):
                asyncio.run(_consume_turn("My codename is Nova.", conversation_id))
                output = asyncio.run(_consume_turn("What is my codename?", conversation_id))

            conversation = main.JARVIS_STORE.get_conversation(conversation_id)
            self.assertIsNotNone(conversation)
            self.assertEqual(
                [m.role for m in conversation.messages],
                ["user", "assistant", "user", "assistant"],
            )
            self.assertIn("USER: My codename is Nova.", prompts[-1])
            self.assertIn("Your codename is Nova.", output)
        finally:
            main.JARVIS_STORE.delete_conversation(conversation_id)

    def test_all_tools_are_available_but_high_impact_actions_still_ask(self):
        self.assertTrue(all(
            permission["allowed"] for permission in DEFAULT_TOOL_PERMISSIONS.values()
        ))
        self.assertFalse(DEFAULT_TOOL_PERMISSIONS["play_media"]["require_approval"])
        self.assertFalse(DEFAULT_TOOL_PERMISSIONS["open_browser"]["require_approval"])
        self.assertTrue(DEFAULT_TOOL_PERMISSIONS["shell"]["require_approval"])
        self.assertTrue(DEFAULT_TOOL_PERMISSIONS["send_whatsapp"]["require_approval"])


if __name__ == "__main__":
    unittest.main()
