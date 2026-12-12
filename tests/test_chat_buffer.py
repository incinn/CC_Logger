import unittest

from cc_logger.chat_buffer import ChatBuffer
from cc_logger.chat_message import ChatMessage


def make_payload(
    message_id: int = 1,
    timestamp: str = "2021-01-01T00:00:00.000000000Z",
    sender: str = "Player",
    message: str = "Hello",
) -> dict[str, object]:
    return {
        "id": message_id,
        "timestamp": timestamp,
        "chatType": "CLAN",
        "chatName": "IronForged",
        "sender": sender,
        "message": message,
    }


class TestChatBuffer(unittest.TestCase):
    def setUp(self) -> None:
        self.buffer = ChatBuffer(
            max_pending_messages=2,
            message_aggregation_window_seconds=2,
        )

    def add_batch(
        self,
        messages: list[ChatMessage],
        *,
        client_name: str = "Alice",
        now: float | None = None,
    ) -> int | None:
        return self.buffer.add_batch(messages, client_name=client_name, now=now)

    def test_deduplicates_same_author_and_content_despite_id_and_timestamp(
        self,
    ) -> None:
        first = ChatMessage.from_payload(make_payload(message_id=1))
        second = ChatMessage.from_payload(
            make_payload(
                message_id=2,
                timestamp="2021-01-01T00:01:00Z",
            )
        )

        self.assertEqual(self.add_batch([first]), 1)
        self.assertEqual(self.add_batch([second]), 0)
        self.assertEqual(self.buffer.pending_count, 1)

    def test_deduplicates_repeated_fingerprint_inside_batch(self) -> None:
        first = ChatMessage.from_payload(make_payload(message_id=1))
        second = ChatMessage.from_payload(
            make_payload(
                message_id=2,
                timestamp="2021-01-01T00:01:00Z",
            )
        )

        self.assertEqual(self.add_batch([first, second]), 1)
        self.assertEqual(self.buffer.pending_count, 1)

    def test_increases_confidence_once_per_client(self) -> None:
        first = ChatMessage.from_payload(make_payload(message_id=1))
        second = ChatMessage.from_payload(
            make_payload(message_id=2, timestamp="2021-01-01T00:01:00Z")
        )

        self.assertEqual(self.add_batch([first]), 1)
        self.assertEqual(self.add_batch([second], client_name="Bob"), 1)
        self.assertEqual(self.add_batch([second], client_name="Bob"), 0)
        self.assertEqual(
            self.buffer.peek_chunk(),
            ("<t:1609459200:t> [2] **Player**: Hello\n", 1),
        )

    def test_defaults_aggregation_window_to_six_seconds(self) -> None:
        buffer = ChatBuffer()
        message = ChatMessage.from_payload(make_payload())

        buffer.add_batch([message], client_name="Alice", now=0)

        self.assertEqual(buffer.seconds_until_next_ready(now=0), 6)

    def test_formats_configured_rank_emoji(self) -> None:
        self.buffer = ChatBuffer(rank_emojis={"owner": "<:owner:123456789012345678>"})
        payload = make_payload()
        payload["rank"] = "Owner"
        message = ChatMessage.from_payload(payload)

        self.add_batch([message])

        self.assertEqual(
            self.buffer.peek_chunk(),
            (
                "<t:1609459200:t> [1] <:owner:123456789012345678> **Player**: Hello\n",
                1,
            ),
        )

    def test_warns_once_for_each_unmapped_rank(self) -> None:
        first_payload = make_payload(message_id=1)
        first_payload["rank"] = "Guest"
        second_payload = make_payload(message_id=2, message="Another message")
        second_payload["rank"] = " guest "
        messages = [
            ChatMessage.from_payload(first_payload),
            ChatMessage.from_payload(second_payload),
        ]

        with self.assertLogs("cc_logger.chat_buffer", level="WARNING") as logs:
            self.add_batch(messages)

        self.assertEqual(len(logs.output), 1)
        self.assertIn("Unmapped clan chat rank", logs.output[0])
        self.assertIn("Guest", logs.output[0])
        self.assertIn("Player", logs.output[0])

    def test_fingerprint_normalizes_author_unicode_and_message_line_endings(
        self,
    ) -> None:
        first = ChatMessage.from_payload(
            make_payload(
                message_id=1,
                sender="Café",
                message="first\r\nsecond",
            )
        )
        second = ChatMessage.from_payload(
            make_payload(
                message_id=2,
                sender="Cafe\u0301",
                message="first\nsecond",
            )
        )

        self.assertEqual(self.add_batch([first]), 1)
        self.assertEqual(self.add_batch([second], client_name="Bob"), 1)
        self.assertEqual(self.buffer.pending_count, 1)

    def test_same_content_from_different_authors_is_not_merged(self) -> None:
        first = ChatMessage.from_payload(make_payload(message_id=1, sender="Alice"))
        second = ChatMessage.from_payload(make_payload(message_id=2, sender="Bob"))

        self.assertEqual(self.add_batch([first, second]), 2)
        self.assertEqual(
            self.buffer.peek_chunk(),
            (
                "<t:1609459200:t> [1] **Alice**: Hello\n"
                "<t:1609459200:t> [1] **Bob**: Hello\n",
                2,
            ),
        )

    def test_same_author_with_different_content_is_not_merged(self) -> None:
        first = ChatMessage.from_payload(make_payload(message_id=1))
        second = ChatMessage.from_payload(
            make_payload(message_id=2, message="Different")
        )

        self.assertEqual(self.add_batch([first, second]), 2)
        self.assertEqual(self.buffer.pending_count, 2)

    def test_same_message_id_does_not_merge_different_content(self) -> None:
        first = ChatMessage.from_payload(make_payload(message_id=42))
        second = ChatMessage.from_payload(
            make_payload(
                message_id=42,
                timestamp="2021-01-01T00:01:00Z",
                message="Different",
            )
        )

        self.assertEqual(self.add_batch([first, second]), 2)
        self.assertEqual(self.buffer.pending_count, 2)

    def test_matching_client_report_increases_confidence_during_window(self) -> None:
        first = ChatMessage.from_payload(make_payload(message_id=1))
        second = ChatMessage.from_payload(
            make_payload(
                message_id=2,
                timestamp="2021-01-01T00:01:00Z",
            )
        )

        self.assertEqual(self.add_batch([first], now=0), 1)
        self.assertEqual(self.add_batch([second], client_name="Bob", now=1), 1)
        self.assertEqual(self.buffer.start_flush(now=2), 1)
        self.assertIn("[2]", self.buffer.peek_chunk()[0])
        self.buffer.finish_flush()

    def test_each_message_waits_aggregation_window_from_first_receipt(self) -> None:
        first = ChatMessage.from_payload(make_payload(message_id=1, message="first"))
        second = ChatMessage.from_payload(make_payload(message_id=2, message="second"))

        self.assertEqual(self.add_batch([first], now=0), 1)
        self.assertEqual(self.add_batch([second], now=1), 1)
        self.assertEqual(self.buffer.start_flush(now=2), 1)
        self.assertEqual(
            self.buffer.peek_chunk(max_messages=self.buffer.flush_remaining),
            (first.format_discord(), 1),
        )
        self.buffer.begin_chunk(1)
        self.buffer.discard(1)
        self.buffer.finish_flush()

        self.assertEqual(self.buffer.seconds_until_next_ready(now=2), 1)
        self.assertEqual(self.buffer.start_flush(now=3), 1)
        self.assertEqual(
            self.buffer.peek_chunk(max_messages=self.buffer.flush_remaining),
            (second.format_discord(), 1),
        )
        self.buffer.finish_flush()

    def test_force_flush_includes_messages_before_window_expires(self) -> None:
        message = ChatMessage.from_payload(make_payload())
        self.assertEqual(self.add_batch([message], now=0), 1)

        self.assertEqual(self.buffer.start_flush(now=0), 0)
        self.buffer.finish_flush()
        self.assertEqual(self.buffer.start_flush(now=0, force=True), 1)
        self.buffer.finish_flush()

    def test_new_messages_during_flush_remain_pending_until_eligible(self) -> None:
        first = ChatMessage.from_payload(make_payload(message_id=1, message="first"))
        second = ChatMessage.from_payload(make_payload(message_id=2, message="second"))
        self.assertEqual(self.add_batch([first], now=0), 1)
        self.assertEqual(self.buffer.start_flush(now=2), 1)
        self.buffer.begin_chunk(1)

        self.assertEqual(self.add_batch([second], now=2), 1)
        self.buffer.discard(1)
        self.buffer.finish_flush()

        self.assertEqual(self.buffer.pending_count, 1)
        self.assertEqual(self.buffer.start_flush(now=2), 0)
        self.buffer.finish_flush()
        self.assertEqual(self.buffer.seconds_until_next_ready(now=2), 2)
        self.assertEqual(self.buffer.start_flush(now=4), 1)
        self.buffer.finish_flush()

    def test_rejects_nonfinite_or_negative_aggregation_window(self) -> None:
        for value in (-1, float("inf"), float("nan")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    ChatBuffer(message_aggregation_window_seconds=value)

    def test_rejects_batch_that_exceeds_pending_limit_atomically(self) -> None:
        first = ChatMessage.from_payload(make_payload(message_id=1, message="first"))
        second = ChatMessage.from_payload(make_payload(message_id=2, message="second"))
        third = ChatMessage.from_payload(make_payload(message_id=3, message="third"))
        self.add_batch([first])

        self.assertIsNone(self.add_batch([second, third]))
        self.assertEqual(self.buffer.pending_count, 1)
        self.assertEqual(self.add_batch([second]), 1)

    def test_chunks_lines_under_discord_limit(self) -> None:
        first = ChatMessage.from_payload(make_payload(message_id=1))
        second_payload = make_payload(message_id=2)
        second_payload["message"] = "x" * 1950
        second = ChatMessage.from_payload(second_payload)
        self.buffer = ChatBuffer(max_pending_messages=5)
        self.add_batch([first, second])

        content, count = self.buffer.peek_chunk(max_chars=100)

        self.assertEqual(count, 1)
        self.assertEqual(content, first.format_discord())

    def test_peek_chunk_includes_line_only_when_it_fits(self) -> None:
        message = ChatMessage.from_payload(make_payload())
        self.add_batch([message])
        line = message.format_discord()

        self.assertEqual(self.buffer.peek_chunk(max_chars=len(line)), (line, 1))
        self.assertIsNone(self.buffer.peek_chunk(max_chars=len(line) - 1))

    def test_discard_rejects_counts_outside_pending_range(self) -> None:
        for count in (-1, 1):
            with self.subTest(count=count):
                with self.assertRaises(ValueError):
                    self.buffer.discard(count)

    def test_rejects_nonpositive_pending_limit(self) -> None:
        with self.assertRaises(ValueError):
            ChatBuffer(max_pending_messages=0)


if __name__ == "__main__":
    unittest.main()
