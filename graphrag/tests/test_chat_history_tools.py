"""Agent-tool schema and principal-binding tests."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from tools import chat_history_tools, tool_registry


class HistoryToolSchemaTests(unittest.TestCase):
    def test_history_tools_are_absent_without_authenticated_repository(self):
        catalog = tool_registry.catalog(SimpleNamespace(history_repository=None))
        names = {item["name"] for item in catalog}
        self.assertFalse(any(name.startswith("history__") for name in names))

    def test_history_tools_expose_no_identity_credentials_or_graph(self):
        catalog = tool_registry.catalog(
            SimpleNamespace(history_repository=object(), external_tools={})
        )
        history = {
            item["name"]: item
            for item in catalog
            if item["name"].startswith("history__")
        }
        self.assertEqual(
            set(history),
            {
                "history__list_my_conversations",
                "history__get_my_conversation",
                "history__search_my_messages",
            },
        )
        forbidden = {
            "user",
            "user_id",
            "username",
            "password",
            "credential",
            "token",
            "graph",
            "graph_name",
        }
        for name, item in history.items():
            with self.subTest(tool=name):
                properties = set(
                    item["args_schema"].get("properties", {})
                )
                self.assertTrue(properties.isdisjoint(forbidden))

    def test_request_wide_history_budget_exhausts_after_three_calls(self):
        settings = SimpleNamespace(
            history_tool_max_calls=3,
            history_tool_max_messages=20,
            history_tool_token_budget=2_000,
        )
        page = SimpleNamespace(
            items=[{"conversation_id": "c1", "name": "one"}],
            next_cursor=None,
        )
        repository = SimpleNamespace(
            settings=settings,
            list_conversations_for_agent=lambda **_: page,
        )
        ctx = SimpleNamespace(history_repository=repository)
        for _ in range(3):
            self.assertTrue(
                chat_history_tools.list_my_conversations(ctx)["ok"]
            )
        exhausted = chat_history_tools.list_my_conversations(ctx)
        self.assertFalse(exhausted["ok"])
        self.assertEqual(
            exhausted["error"], "history_budget_exhausted"
        )

    def test_record_budget_exhaustion_blocks_followup_tools(self):
        settings = SimpleNamespace(
            history_tool_max_calls=3,
            history_tool_max_messages=1,
            history_tool_token_budget=2_000,
        )
        page = SimpleNamespace(
            items=[{"conversation_id": "c1", "name": "one"}],
            next_cursor=None,
        )
        repository = SimpleNamespace(
            settings=settings,
            list_conversations_for_agent=lambda **_: page,
        )
        ctx = SimpleNamespace(history_repository=repository)
        self.assertTrue(
            chat_history_tools.list_my_conversations(ctx)["ok"]
        )
        exhausted = chat_history_tools.list_my_conversations(ctx)
        self.assertEqual(
            exhausted["error"], "history_budget_exhausted"
        )

    def test_oversized_result_returns_structured_budget_error(self):
        settings = SimpleNamespace(
            history_tool_max_calls=3,
            history_tool_max_messages=20,
            history_tool_token_budget=1,
        )
        page = SimpleNamespace(
            items=[{"conversation_id": "c1", "name": "too large"}],
            next_cursor=None,
        )
        repository = SimpleNamespace(
            settings=settings,
            list_conversations_for_agent=lambda **_: page,
        )
        result = chat_history_tools.list_my_conversations(
            SimpleNamespace(history_repository=repository)
        )
        self.assertFalse(result["ok"])
        self.assertEqual(
            result["error"], "history_budget_exhausted"
        )


if __name__ == "__main__":
    unittest.main()
