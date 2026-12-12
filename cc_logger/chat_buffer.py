from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
import hashlib
from itertools import islice
import json
import logging
import math
import time
import unicodedata

from cc_logger.chat_message import (
    DISCORD_MESSAGE_LIMIT,
    WEBHOOK_CONTENT_PREFIX,
    ChatMessage,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True, eq=False)
class _BufferedMessage:
    message: ChatMessage
    fingerprint: str
    clients: set[str]
    received_at: float

    def format_discord(self, rank_emojis: Mapping[str, str]) -> str:
        return self.message.format_discord(
            confidence=len(self.clients),
            rank_emojis=rank_emojis,
        )


class ChatBuffer:
    def __init__(
        self,
        *,
        max_pending_messages: int = 20_000,
        message_aggregation_window_seconds: float = 2,
        rank_emojis: Mapping[str, str] | None = None,
    ) -> None:
        if max_pending_messages < 1:
            raise ValueError("max_pending_messages must be greater than zero")
        if (
            not math.isfinite(message_aggregation_window_seconds)
            or message_aggregation_window_seconds < 0
        ):
            raise ValueError(
                "message_aggregation_window_seconds must be zero or greater"
            )

        self._max_pending_messages = max_pending_messages
        self._message_aggregation_window_seconds = message_aggregation_window_seconds
        self._rank_emojis = {
            rank.strip().casefold(): emoji
            for rank, emoji in (rank_emojis or {}).items()
        }
        self._warned_unmapped_ranks: set[str] = set()
        self._pending: deque[_BufferedMessage] = deque()
        self._pending_by_fingerprint: dict[str, _BufferedMessage] = {}
        self._recently_flushed: set[str] = set()
        self._in_flight: set[str] = set()
        self._flush_remaining: int | None = None
        self._flush_delivered: set[str] = set()

    @property
    def pending_count(self) -> int:
        return len(self._pending)

    @property
    def recent_fingerprint_count(self) -> int:
        return len(self._recently_flushed)

    @property
    def flush_remaining(self) -> int:
        return self._flush_remaining or 0

    def add_batch(
        self,
        messages: list[ChatMessage],
        *,
        client_name: str,
        now: float | None = None,
    ) -> int | None:
        received_at = time.monotonic() if now is None else now
        normalized_client_name = client_name.casefold()
        new_records: list[_BufferedMessage] = []
        new_records_by_fingerprint: dict[str, _BufferedMessage] = {}
        planned_clients: dict[_BufferedMessage, set[str]] = {}
        accepted = 0
        pending_matches = 0
        active_flush_matches = 0
        previous_flush_matches = 0

        for message in messages:
            if message.rank is not None:
                normalized_rank = message.rank.strip().casefold()
                if (
                    normalized_rank not in self._rank_emojis
                    and normalized_rank not in self._warned_unmapped_ranks
                ):
                    logger.warning(
                        "Unmapped clan chat rank rank=%r author=%r",
                        message.rank,
                        message.sender,
                    )
                    self._warned_unmapped_ranks.add(normalized_rank)

            fingerprint = self._fingerprint(message)
            if fingerprint in self._in_flight or fingerprint in self._flush_delivered:
                active_flush_matches += 1
                continue
            if fingerprint in self._recently_flushed:
                previous_flush_matches += 1
                continue

            buffered_message = self._pending_by_fingerprint.get(
                fingerprint
            ) or new_records_by_fingerprint.get(fingerprint)
            if buffered_message is not None:
                pending_matches += 1
                clients = planned_clients.get(
                    buffered_message, buffered_message.clients
                )
                if normalized_client_name not in clients:
                    updated_clients = set(clients)
                    updated_clients.add(normalized_client_name)
                    planned_clients[buffered_message] = updated_clients
                    accepted += 1
                continue

            buffered_message = _BufferedMessage(
                message=message,
                fingerprint=fingerprint,
                clients={normalized_client_name},
                received_at=received_at,
            )
            new_records.append(buffered_message)
            new_records_by_fingerprint[fingerprint] = buffered_message
            accepted += 1

        if len(self._pending) + len(new_records) > self._max_pending_messages:
            return None

        for buffered_message, clients in planned_clients.items():
            buffered_message.clients = clients
        for buffered_message in new_records:
            self._pending.append(buffered_message)
            self._pending_by_fingerprint[buffered_message.fingerprint] = (
                buffered_message
            )

        if messages:
            logger.debug(
                "Dedupe batch from client=%s: pending_matches=%d "
                "active_flush_matches=%d previous_flush_matches=%d "
                "buffered=%d ignored=%d",
                normalized_client_name,
                pending_matches,
                active_flush_matches,
                previous_flush_matches,
                len(new_records),
                len(messages) - accepted,
            )
        return accepted

    @staticmethod
    def _fingerprint(message: ChatMessage) -> str:
        sender = unicodedata.normalize("NFC", message.sender).casefold()
        sender = unicodedata.normalize("NFC", sender)
        normalized_message = unicodedata.normalize(
            "NFC", message.message.replace("\r\n", "\n").replace("\r", "\n")
        )
        identity = json.dumps(
            [sender, normalized_message],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()

    def ready_count(self, now: float | None = None) -> int:
        current_time = time.monotonic() if now is None else now
        ready = 0
        for message in self._pending:
            if (
                message.received_at + self._message_aggregation_window_seconds
                > current_time
            ):
                break
            ready += 1
        return ready

    def seconds_until_next_ready(self, now: float | None = None) -> float | None:
        if not self._pending:
            return None
        current_time = time.monotonic() if now is None else now
        first_message = self._pending[0]
        ready_at = first_message.received_at + self._message_aggregation_window_seconds
        return max(0, ready_at - current_time)

    def start_flush(self, now: float | None = None, *, force: bool = False) -> int:
        if self._flush_remaining is not None:
            raise RuntimeError("A flush is already active")
        self._flush_remaining = (
            len(self._pending) if force else self.ready_count(now=now)
        )
        self._flush_delivered.clear()
        self._in_flight.clear()
        return self._flush_remaining

    def peek_chunk(
        self,
        max_chars: int = DISCORD_MESSAGE_LIMIT - len(WEBHOOK_CONTENT_PREFIX),
        *,
        max_messages: int | None = None,
    ) -> tuple[str, int] | None:
        if max_chars < 1:
            raise ValueError("max_chars must be greater than zero")
        if max_messages is not None and max_messages < 1:
            raise ValueError("max_messages must be greater than zero")

        lines: list[str] = []
        total_chars = 0
        for message in self._pending:
            if max_messages is not None and len(lines) >= max_messages:
                break
            line = message.format_discord(self._rank_emojis)
            if total_chars + len(line) > max_chars:
                break
            lines.append(line)
            total_chars += len(line)
        if not lines:
            return None
        return "".join(lines), len(lines)

    def begin_chunk(self, count: int) -> None:
        if self._flush_remaining is None:
            raise RuntimeError("No flush is active")
        if self._in_flight:
            raise RuntimeError("A chunk is already in flight")
        if count < 1 or count > self._flush_remaining:
            raise ValueError("count is outside the active flush range")
        self._in_flight = {
            message.fingerprint for message in islice(self._pending, count)
        }

    def cancel_chunk(self) -> None:
        self._in_flight.clear()

    def discard(self, count: int) -> None:
        if count < 0 or count > len(self._pending):
            raise ValueError("count is outside the pending message range")
        if self._flush_remaining is None or count > self._flush_remaining:
            raise RuntimeError("Discard count is outside the active flush range")

        for _ in range(count):
            buffered_message = self._pending.popleft()
            self._pending_by_fingerprint.pop(buffered_message.fingerprint)
            self._flush_delivered.add(buffered_message.fingerprint)
            self._in_flight.discard(buffered_message.fingerprint)
        self._flush_remaining -= count

    def finish_flush(self) -> None:
        if self._flush_remaining is None:
            raise RuntimeError("No flush is active")
        if self._flush_delivered:
            self._recently_flushed = set(self._flush_delivered)
        self._in_flight.clear()
        self._flush_delivered.clear()
        self._flush_remaining = None
