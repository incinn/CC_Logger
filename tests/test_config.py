import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cc_logger.config import Config


class TestConfig(unittest.TestCase):
    def test_from_env_uses_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            auth_tokens_path = Path(directory) / "auth_tokens.json"
            auth_tokens_path.write_text(
                json.dumps(
                    [
                        {"name": "Alice", "token": "test-token"},
                        {"name": "Bob", "token": "bob-token"},
                    ]
                ),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {
                    "AUTH_TOKENS_FILE": str(auth_tokens_path),
                    "DISCORD_WEBHOOK_URL": "https://example.com",
                    "CHAT_NAME": "IronForged",
                },
                clear=True,
            ):
                config = Config.from_env()

        self.assertEqual(config.host, "0.0.0.0")
        self.assertEqual(config.port, 8080)
        self.assertEqual(config.chat_name, "IronForged")
        self.assertEqual(
            config.auth_tokens,
            (("Alice", "test-token"), ("Bob", "bob-token")),
        )
        self.assertEqual(config.flush_interval_seconds, 30)
        self.assertEqual(config.message_aggregation_window_seconds, 2)
        self.assertEqual(config.max_pending_messages, 20_000)

    def test_from_env_reads_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            auth_tokens_path = Path(directory) / "auth_tokens.json"
            auth_tokens_path.write_text(
                json.dumps([{"name": "Alice", "token": "test-token"}]),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {
                    "AUTH_TOKENS_FILE": str(auth_tokens_path),
                    "DISCORD_WEBHOOK_URL": "http://localhost/webhook",
                    "CHAT_NAME": "OtherClan",
                    "HOST": "127.0.0.1",
                    "PORT": "9000",
                    "FLUSH_INTERVAL_SECONDS": "12.5",
                    "MESSAGE_AGGREGATION_WINDOW_SECONDS": "1.25",
                    "MAX_PENDING_MESSAGES": "50",
                },
                clear=True,
            ):
                config = Config.from_env()

        self.assertEqual(config.host, "127.0.0.1")
        self.assertEqual(config.port, 9000)
        self.assertEqual(config.chat_name, "OtherClan")
        self.assertEqual(config.flush_interval_seconds, 12.5)
        self.assertEqual(config.message_aggregation_window_seconds, 1.25)
        self.assertEqual(config.max_pending_messages, 50)

    def test_from_env_reads_rank_emojis(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            auth_tokens_path = Path(directory) / "auth_tokens.json"
            rank_emojis_path = Path(directory) / "rank_emojis.json"
            auth_tokens_path.write_text(
                json.dumps([{"name": "Alice", "token": "test-token"}]),
                encoding="utf-8",
            )
            rank_emojis_path.write_text(
                json.dumps(
                    {
                        "Owner": "<:owner:123456789012345678>",
                        "Deputy Owner": "<a:deputy_owner:234567890123456789>",
                    }
                ),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {
                    "AUTH_TOKENS_FILE": str(auth_tokens_path),
                    "RANK_EMOJI_FILE": str(rank_emojis_path),
                    "DISCORD_WEBHOOK_URL": "https://example.com",
                    "CHAT_NAME": "IronForged",
                },
                clear=True,
            ):
                config = Config.from_env()

        self.assertEqual(
            config.rank_emojis,
            (
                ("owner", "<:owner:123456789012345678>"),
                ("deputy owner", "<a:deputy_owner:234567890123456789>"),
            ),
        )

    def test_from_env_uses_empty_rank_mapping_when_file_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            auth_tokens_path = Path(directory) / "auth_tokens.json"
            auth_tokens_path.write_text(
                json.dumps([{"name": "Alice", "token": "test-token"}]),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {
                    "AUTH_TOKENS_FILE": str(auth_tokens_path),
                    "RANK_EMOJI_FILE": str(Path(directory) / "missing.json"),
                    "DISCORD_WEBHOOK_URL": "https://example.com",
                    "CHAT_NAME": "IronForged",
                },
                clear=True,
            ):
                config = Config.from_env()

        self.assertEqual(config.rank_emojis, ())

    def test_from_env_rejects_invalid_rank_emoji_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            auth_tokens_path = Path(directory) / "auth_tokens.json"
            rank_emojis_path = Path(directory) / "rank_emojis.json"
            auth_tokens_path.write_text(
                json.dumps([{"name": "Alice", "token": "test-token"}]),
                encoding="utf-8",
            )
            for contents in (
                "{",
                "[]",
                '{"Owner": null}',
                '{" ": "<:owner:123456789012345678>"}',
                '{"Owner": "not-an-emoji"}',
            ):
                with self.subTest(contents=contents):
                    rank_emojis_path.write_text(contents, encoding="utf-8")
                    with patch.dict(
                        os.environ,
                        {
                            "AUTH_TOKENS_FILE": str(auth_tokens_path),
                            "RANK_EMOJI_FILE": str(rank_emojis_path),
                            "DISCORD_WEBHOOK_URL": "https://example.com",
                            "CHAT_NAME": "IronForged",
                        },
                        clear=True,
                    ):
                        with self.assertRaises(ValueError):
                            Config.from_env()

    def test_from_env_requires_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            missing_auth_tokens_path = Path(directory) / "missing.json"
            for environment in (
                {"CHAT_NAME": "IronForged"},
                {
                    "DISCORD_WEBHOOK_URL": "https://example.com",
                    "CHAT_NAME": "IronForged",
                },
            ):
                test_environment = environment | {
                    "AUTH_TOKENS_FILE": str(missing_auth_tokens_path)
                }
                with self.subTest(environment=test_environment):
                    with patch.dict(os.environ, test_environment, clear=True):
                        with self.assertRaises(ValueError):
                            Config.from_env()

    def test_from_env_requires_chat_name(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            auth_tokens_path = Path(directory) / "auth_tokens.json"
            auth_tokens_path.write_text(
                json.dumps([{"name": "Alice", "token": "test-token"}]),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {
                    "AUTH_TOKENS_FILE": str(auth_tokens_path),
                    "DISCORD_WEBHOOK_URL": "https://example.com",
                },
                clear=True,
            ):
                with self.assertRaisesRegex(ValueError, "(?i)chat_name"):
                    Config.from_env()

    def test_rejects_invalid_constructor_values(self) -> None:
        valid = {
            "host": "127.0.0.1",
            "port": 8080,
            "auth_tokens": (("Alice", "test-token"),),
            "discord_webhook_url": "https://example.com/webhook",
            "chat_name": "IronForged",
        }
        invalid_values = (
            {"host": ""},
            {"chat_name": " "},
            {"port": -1},
            {"port": 65536},
            {"auth_tokens": ()},
            {"auth_tokens": (("", "test-token"),)},
            {"auth_tokens": (("Alice", "none"),)},
            {"auth_tokens": (("Alice", "token"), ("Alice", "other-token"))},
            {"auth_tokens": (("Alice", "token"), ("Bob", "token"))},
            {"discord_webhook_url": "file:///tmp/webhook"},
            {"flush_interval_seconds": 0},
            {"flush_interval_seconds": math.inf},
            {"message_aggregation_window_seconds": -1},
            {"message_aggregation_window_seconds": math.inf},
            {"message_aggregation_window_seconds": math.nan},
            {"max_pending_messages": 0},
            {"rank_emojis": (("", "<:owner:123456789012345678>"),)},
            {"rank_emojis": (("Owner", "not-an-emoji"),)},
            {
                "rank_emojis": (
                    ("Owner", "<:owner:123456789012345678>"),
                    ("owner", "<:other:234567890123456789>"),
                )
            },
        )

        for invalid in invalid_values:
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    Config(**(valid | invalid))

    def test_allows_zero_message_aggregation_window(self) -> None:
        config = Config(
            host="127.0.0.1",
            port=8080,
            auth_tokens=(("Alice", "test-token"),),
            discord_webhook_url="https://example.com/webhook",
            chat_name="IronForged",
            message_aggregation_window_seconds=0,
        )

        self.assertEqual(config.message_aggregation_window_seconds, 0)

    def test_trims_chat_name(self) -> None:
        config = Config(
            host="127.0.0.1",
            port=8080,
            auth_tokens=(("Alice", "test-token"),),
            discord_webhook_url="https://example.com/webhook",
            chat_name="  IronForged  ",
        )

        self.assertEqual(config.chat_name, "IronForged")

    def test_from_env_rejects_invalid_numeric_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            auth_tokens_path = Path(directory) / "auth_tokens.json"
            auth_tokens_path.write_text(
                json.dumps([{"name": "Alice", "token": "test-token"}]),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {
                    "AUTH_TOKENS_FILE": str(auth_tokens_path),
                    "DISCORD_WEBHOOK_URL": "https://example.com",
                    "CHAT_NAME": "IronForged",
                    "PORT": "not-a-port",
                },
                clear=True,
            ):
                with self.assertRaises(ValueError):
                    Config.from_env()

    def test_from_env_rejects_malformed_auth_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            auth_tokens_path = Path(directory) / "auth_tokens.json"
            for auth_file_contents in (
                "{",
                "{}",
                "[]",
                '[{"name":"Alice","token":null}]',
            ):
                with self.subTest(auth_file_contents=auth_file_contents):
                    auth_tokens_path.write_text(auth_file_contents, encoding="utf-8")
                    with patch.dict(
                        os.environ,
                        {
                            "AUTH_TOKENS_FILE": str(auth_tokens_path),
                            "DISCORD_WEBHOOK_URL": "https://example.com",
                            "CHAT_NAME": "IronForged",
                        },
                        clear=True,
                    ):
                        with self.assertRaises(ValueError):
                            Config.from_env()

    def test_from_env_rejects_duplicate_auth_tokens(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            auth_tokens_path = Path(directory) / "auth_tokens.json"
            auth_tokens_path.write_text(
                json.dumps(
                    [
                        {"name": "Alice", "token": "same-token"},
                        {"name": "Bob", "token": "same-token"},
                    ]
                ),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {
                    "AUTH_TOKENS_FILE": str(auth_tokens_path),
                    "DISCORD_WEBHOOK_URL": "https://example.com",
                    "CHAT_NAME": "IronForged",
                },
                clear=True,
            ):
                with self.assertRaises(ValueError):
                    Config.from_env()


if __name__ == "__main__":
    unittest.main()
