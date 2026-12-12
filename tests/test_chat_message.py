import unittest

from cc_logger.chat_message import ChatMessage


def make_payload(
    message_id: int = 1, timestamp: str = "2021-01-01T00:00:00.000000000Z"
) -> dict[str, object]:
    return {
        "id": message_id,
        "timestamp": timestamp,
        "chatType": "CLAN",
        "chatName": "IronForged",
        "sender": "Player",
        "message": "Hello",
    }


class TestChatMessage(unittest.TestCase):
    def test_message_id_does_not_affect_message(self) -> None:
        message = ChatMessage.from_payload(make_payload(message_id=1 << 100))

        self.assertEqual(message.sender, "Player")

    def test_does_not_require_or_validate_message_id(self) -> None:
        for message_id in (None, True, -1, "unreliable"):
            with self.subTest(message_id=message_id):
                payload = make_payload()
                payload["id"] = message_id
                self.assertEqual(ChatMessage.from_payload(payload).sender, "Player")

        payload = make_payload()
        del payload["id"]
        self.assertEqual(ChatMessage.from_payload(payload).sender, "Player")

    def test_does_not_require_rank(self) -> None:
        message = ChatMessage.from_payload(make_payload())

        self.assertEqual(message.sender, "Player")
        self.assertIsNone(message.rank)

    def test_reads_rank_from_payload(self) -> None:
        payload = make_payload()
        payload["rank"] = "  Owner  "

        message = ChatMessage.from_payload(payload)

        self.assertEqual(message.rank, "Owner")

    def test_format_includes_mapped_rank_emoji_before_sender(self) -> None:
        payload = make_payload()
        payload["rank"] = "Owner"
        message = ChatMessage.from_payload(payload)

        self.assertEqual(
            message.format_discord(
                rank_emojis={"owner": "<:owner:123456789012345678>"}
            ),
            "<t:1609459200:t> [1] <:owner:123456789012345678> **Player**: Hello\n",
        )

    def test_format_omits_unmapped_rank_emoji(self) -> None:
        payload = make_payload()
        payload["rank"] = "Guest"
        message = ChatMessage.from_payload(payload)

        self.assertEqual(
            message.format_discord(rank_emojis={}),
            "<t:1609459200:t> [1] **Player**: Hello\n",
        )

    def test_converts_numeric_rank_to_string(self) -> None:
        payload = make_payload()
        payload["rank"] = 1

        message = ChatMessage.from_payload(payload)

        self.assertEqual(message.rank, "1")

    def test_ignores_unsupported_rank_type_and_logs_author(self) -> None:
        payload = make_payload()
        payload["rank"] = ["owner"]

        with self.assertLogs("cc_logger.chat_message", level="WARNING") as logs:
            message = ChatMessage.from_payload(payload)

        self.assertIsNone(message.rank)
        self.assertIn("author='Player'", logs.output[0])
        self.assertIn("type=list", logs.output[0])

    def test_format_uses_discord_localized_timestamp(self) -> None:
        message = ChatMessage.from_payload(make_payload())

        self.assertEqual(
            message.format_discord(), "<t:1609459200:t> [1] **Player**: Hello\n"
        )

    def test_escapes_message_markdown_and_collapses_line_breaks(self) -> None:
        payload = make_payload()
        payload["message"] = "**bold** [link](https://example.com)\nnext <@123> +!{}.-"
        message = ChatMessage.from_payload(payload)

        self.assertEqual(
            message.format_discord(),
            "<t:1609459200:t> [1] **Player**: "
            r"\*\*bold\*\* \[link\]\(https://example.com\) "
            r"next \<@123\> +!{}.-"
            "\n",
        )

    def test_escapes_sender_markdown_and_collapses_line_breaks(self) -> None:
        payload = make_payload()
        payload["sender"] = "**Player**\n<t:123>"
        message = ChatMessage.from_payload(payload)

        self.assertEqual(
            message.format_discord(),
            r"<t:1609459200:t> [1] **\*\*Player\*\* \<t:123\>**: Hello" "\n",
        )

    def test_system_sender_is_omitted_from_new_format(self) -> None:
        payload = make_payload()
        payload["sender"] = "iRoNfOrGeD"
        payload["chatName"] = "IRONFORGED"
        message = ChatMessage.from_payload(payload)

        self.assertEqual(
            message.format_discord(),
            "-# <t:1609459200:t> [1] Hello\n",
        )

    def test_sender_named_iron_forged_is_normal_when_not_chat_name(self) -> None:
        payload = make_payload()
        payload["sender"] = "Iron Forged"
        payload["chatName"] = "IronForged Clan"
        message = ChatMessage.from_payload(payload)

        self.assertEqual(
            message.format_discord(),
            "<t:1609459200:t> [1] **Iron Forged**: Hello\n",
        )

    def test_removes_runelite_image_tags_from_message(self) -> None:
        payload = make_payload()
        payload["message"] = "Hello <img=41> world"
        message = ChatMessage.from_payload(payload)

        self.assertEqual(message.message, "Hello world")

    def test_removes_surrounding_runelite_color_tags_from_message(self) -> None:
        payload = make_payload()
        payload["sender"] = "IronForged"
        payload["message"] = "<col=313131>LilBuff has joined.</col>"

        message = ChatMessage.from_payload(payload)

        self.assertEqual(message.message, "LilBuff has joined.")
        self.assertEqual(
            message.format_discord(),
            "-# <t:1609459200:t> [1] LilBuff has joined.\n",
        )

    def test_formats_runelite_integer_spacer_tags(self) -> None:
        payload = make_payload()
        payload["message"] = (
            "received a drop: <int_0=7><int_0:spacer> x Dragon platelegs"
            "<int_0=1126104> (<int_0:spacer> coins) from Duke Sucellus."
        )

        message = ChatMessage.from_payload(payload)

        self.assertEqual(
            message.message,
            "received a drop: 7 x Dragon platelegs "
            "(1,126,104 coins) from Duke Sucellus.",
        )

    def test_removes_leading_combat_achievement_id(self) -> None:
        payload = make_payload()
        payload["message"] = (
            "CA_ID:520|Bizoro has completed a grandmaster combat task: Mirror Image"
        )

        message = ChatMessage.from_payload(payload)

        self.assertEqual(
            message.message,
            "Bizoro has completed a grandmaster combat task: Mirror Image",
        )

    def test_rejects_line_that_cannot_fit_webhook_prefix(self) -> None:
        payload = make_payload()
        payload["message"] = "x" * 1968

        with self.assertRaises(ValueError):
            ChatMessage.from_payload(payload)

    def test_rejects_naive_timestamp(self) -> None:
        payload = make_payload(timestamp="2021-01-01T00:00:00")

        with self.assertRaises(ValueError):
            ChatMessage.from_payload(payload)

    def test_rejects_invalid_chat_type(self) -> None:
        payload = make_payload()
        payload["chatType"] = "PUBLIC"

        with self.assertRaises(ValueError):
            ChatMessage.from_payload(payload)

    def test_rejects_friends_chat_type(self) -> None:
        payload = make_payload()
        payload["chatType"] = "FRIENDS"

        with self.assertRaises(ValueError):
            ChatMessage.from_payload(payload)

    def test_rejects_invalid_or_missing_timestamp_timezone(self) -> None:
        for timestamp in ("not-a-timestamp", "2021-01-01T00:00:00", None):
            with self.subTest(timestamp=timestamp):
                payload = make_payload()
                payload["timestamp"] = timestamp
                with self.assertRaises(ValueError):
                    ChatMessage.from_payload(payload)

    def test_converts_timestamp_offset_to_utc(self) -> None:
        message = ChatMessage.from_payload(
            make_payload(timestamp="2021-01-01T05:30:00+05:30")
        )

        self.assertEqual(message.timestamp, 1609459200)

    def test_accepts_formatted_message_at_discord_character_limit(self) -> None:
        payload = make_payload()
        payload["message"] = ""
        empty_message = ChatMessage.from_payload(payload)
        available_characters = (
            2000 - len("\u200b\n") - len(empty_message.format_discord())
        )
        payload["message"] = "x" * available_characters

        message = ChatMessage.from_payload(payload)

        self.assertEqual(len(message.format_discord()) + len("\u200b\n"), 2000)

    def test_rejects_message_one_character_over_discord_limit(self) -> None:
        payload = make_payload()
        payload["message"] = ""
        empty_message = ChatMessage.from_payload(payload)
        available_characters = (
            2000 - len("\u200b\n") - len(empty_message.format_discord())
        )
        payload["message"] = "x" * (available_characters + 1)

        with self.assertRaises(ValueError):
            ChatMessage.from_payload(payload)


if __name__ == "__main__":
    unittest.main()
