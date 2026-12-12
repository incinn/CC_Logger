from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import math
import re

DISCORD_MESSAGE_LIMIT = 2000
MAX_PLUGIN_BATCH_SIZE = 30
WEBHOOK_CONTENT_PREFIX = "\u200b\n"
RUNELITE_IMAGE_TAG_PATTERN = re.compile(r"<img=\d+>")
RUNELITE_COLOR_TAG_PATTERN = re.compile(r"</?col(?:=[0-9a-f]+)?>", re.IGNORECASE)
RUNELITE_INTEGER_TAG_PATTERN = re.compile(
    r"<int_(?P<index>\d+)(?:=(?P<value>-?\d+)|:spacer)>"
)
COMBAT_ACHIEVEMENT_ID_PATTERN = re.compile(r"^CA_ID:\d+\|")
DISCORD_MARKDOWN_CHARACTERS = frozenset(r"\`*_[]()#|<>~")

logger = logging.getLogger(__name__)


def _escape_discord_text(text: str) -> str:
    single_line_text = " ".join(text.splitlines())
    return "".join(
        f"\\{character}" if character in DISCORD_MARKDOWN_CHARACTERS else character
        for character in single_line_text
    )


def _format_runelite_integer_tags(message: str) -> str:
    values: dict[str, str] = {}

    def replace_tag(match: re.Match[str]) -> str:
        index = match.group("index")
        value = match.group("value")
        if value is not None:
            values[index] = value
            return ""

        current_value = values.get(index)
        if current_value is None:
            return match.group(0)
        return re.sub(r"(?<=\d)(?=(?:\d{3})+$)", ",", current_value)

    return RUNELITE_INTEGER_TAG_PATTERN.sub(replace_tag, message)


@dataclass(frozen=True, slots=True)
class ChatMessage:
    timestamp: int
    sender: str
    chat_name: str
    message: str
    rank: str | None = None

    @classmethod
    def from_payload(
        cls,
        payload: object,
        *,
        rank_emojis: Mapping[str, str] | None = None,
    ) -> "ChatMessage":
        if not isinstance(payload, dict):
            raise ValueError("Each message must be an object")

        timestamp = payload.get("timestamp")
        if not isinstance(timestamp, str):
            raise ValueError("Message timestamp must be a string")
        try:
            parsed_timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError("Message timestamp must be ISO-8601") from error
        if parsed_timestamp.tzinfo is None or parsed_timestamp.utcoffset() is None:
            raise ValueError("Message timestamp must include a timezone")
        try:
            timestamp_unix = int(parsed_timestamp.astimezone(timezone.utc).timestamp())
        except (OverflowError, OSError, ValueError) as error:
            raise ValueError("Message timestamp is outside supported range") from error

        chat_type = payload.get("chatType")
        if chat_type != "CLAN":
            raise ValueError("Only CLAN chat messages are accepted")
        chat_name = payload.get("chatName")
        if not isinstance(chat_name, str):
            raise ValueError("chatName must be a string")
        if not isinstance(payload.get("sender"), str):
            raise ValueError("sender must be a string")
        rank = payload.get("rank")
        if isinstance(rank, str):
            rank = rank.strip() or None
        elif isinstance(rank, int) and not isinstance(rank, bool):
            rank = str(rank)
        elif isinstance(rank, float) and math.isfinite(rank):
            rank = str(rank)
        elif rank is not None:
            logger.warning(
                "Ignoring unsupported clan chat rank type=%s author=%r",
                type(rank).__name__,
                payload["sender"],
            )
            rank = None
        message = payload.get("message")
        if not isinstance(message, str):
            raise ValueError("message must be a string")
        message = COMBAT_ACHIEVEMENT_ID_PATTERN.sub("", message, count=1)
        message = RUNELITE_COLOR_TAG_PATTERN.sub("", message)
        message = _format_runelite_integer_tags(message)
        if RUNELITE_IMAGE_TAG_PATTERN.search(message):
            message = RUNELITE_IMAGE_TAG_PATTERN.sub(" ", message)
            message = re.sub(r" {2,}", " ", message).strip()

        result = cls(
            timestamp=timestamp_unix,
            sender=payload["sender"],
            chat_name=chat_name,
            message=message,
            rank=rank,
        )
        if (
            len(result.format_discord(rank_emojis=rank_emojis))
            + len(WEBHOOK_CONTENT_PREFIX)
            > DISCORD_MESSAGE_LIMIT
        ):
            raise ValueError("Formatted message exceeds Discord's 2000-character limit")
        return result

    def format_discord(
        self,
        confidence: int = 1,
        *,
        rank_emojis: Mapping[str, str] | None = None,
    ) -> str:
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, int)
            or confidence < 1
        ):
            raise ValueError("confidence must be a positive integer")

        prefix = f"<t:{self.timestamp}:t> [{confidence}] "
        is_system = self.sender.casefold() == self.chat_name.casefold()
        message = _escape_discord_text(self.message)
        if is_system:
            return f"-# {prefix}{message}\n"
        sender = _escape_discord_text(self.sender)
        rank_emoji = (
            rank_emojis.get(self.rank.casefold())
            if self.rank is not None and rank_emojis is not None
            else None
        )
        sender_prefix = f"{rank_emoji} " if rank_emoji else ""
        return f"{prefix}{sender_prefix}**{sender}**: {message}\n"
