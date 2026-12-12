import json
import os
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
import re
from urllib.parse import urlsplit

CUSTOM_EMOJI_PATTERN = re.compile(r"<a?:[A-Za-z0-9_]{2,32}:\d{17,20}>")


@dataclass(frozen=True, slots=True)
class Config:
    host: str
    port: int
    auth_tokens: tuple[tuple[str, str], ...]
    discord_webhook_url: str
    chat_name: str
    flush_interval_seconds: float = 30
    message_aggregation_window_seconds: float = 6
    max_pending_messages: int = 20_000
    rank_emojis: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if not self.host:
            raise ValueError("host must not be empty")
        chat_name = self.chat_name.strip()
        if not chat_name:
            raise ValueError("chat_name must not be empty")
        object.__setattr__(self, "chat_name", chat_name)
        if not 0 <= self.port <= 65535:
            raise ValueError("port must be between 0 and 65535")
        if not self.auth_tokens:
            raise ValueError("auth_tokens must contain at least one client")
        names: set[str] = set()
        tokens: set[str] = set()
        for name, token in self.auth_tokens:
            if not name.strip():
                raise ValueError("auth token client names must not be empty")
            if not token or token == "none":
                raise ValueError("auth tokens must be configured secrets")
            if name in names:
                raise ValueError("auth token client names must be unique")
            if token in tokens:
                raise ValueError("auth tokens must be unique")
            names.add(name)
            tokens.add(token)
        webhook = urlsplit(self.discord_webhook_url)
        if webhook.scheme not in {"http", "https"} or not webhook.netloc:
            raise ValueError("discord_webhook_url must be an HTTP or HTTPS URL")
        if (
            not isfinite(self.flush_interval_seconds)
            or self.flush_interval_seconds <= 0
        ):
            raise ValueError("flush_interval_seconds must be greater than zero")
        if (
            not isfinite(self.message_aggregation_window_seconds)
            or self.message_aggregation_window_seconds < 0
        ):
            raise ValueError(
                "message_aggregation_window_seconds must be zero or greater"
            )
        if self.max_pending_messages < 1:
            raise ValueError("max_pending_messages must be greater than zero")

        normalized_rank_emojis: list[tuple[str, str]] = []
        seen_ranks: set[str] = set()
        for rank, emoji in self.rank_emojis:
            if not isinstance(rank, str) or not rank.strip():
                raise ValueError("rank emoji mapping keys must not be empty")
            if not isinstance(emoji, str) or not CUSTOM_EMOJI_PATTERN.fullmatch(emoji):
                raise ValueError(
                    "rank emoji mapping values must be Discord custom emojis"
                )
            normalized_rank = rank.strip().casefold()
            if normalized_rank in seen_ranks:
                raise ValueError("rank emoji mapping keys must be unique")
            seen_ranks.add(normalized_rank)
            normalized_rank_emojis.append((normalized_rank, emoji))
        object.__setattr__(self, "rank_emojis", tuple(normalized_rank_emojis))

    @classmethod
    def from_env(cls) -> "Config":
        auth_tokens_path = Path(
            os.environ.get("AUTH_TOKENS_FILE", "/run/secrets/auth_tokens.json")
        )
        webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "")
        if not webhook_url:
            raise ValueError("DISCORD_WEBHOOK_URL must be set")
        chat_name = os.environ.get("CHAT_NAME", "")
        if not chat_name.strip():
            raise ValueError("CHAT_NAME must be set")

        try:
            auth_token_data = json.loads(auth_tokens_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(
                "AUTH_TOKENS_FILE must point to a readable JSON auth file"
            ) from error
        if not isinstance(auth_token_data, list) or not auth_token_data:
            raise ValueError("AUTH_TOKENS_FILE must contain a non-empty JSON array")

        auth_tokens: list[tuple[str, str]] = []
        for entry in auth_token_data:
            if (
                not isinstance(entry, dict)
                or not isinstance(entry.get("name"), str)
                or not isinstance(entry.get("token"), str)
            ):
                raise ValueError(
                    "AUTH_TOKENS_FILE entries must contain string name and token fields"
                )
            auth_tokens.append((entry["name"], entry["token"]))

        rank_emojis_path = Path(os.environ.get("RANK_EMOJI_FILE", "rank_emojis.json"))
        try:
            rank_emoji_data = json.loads(rank_emojis_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            rank_emoji_data = {}
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(
                "RANK_EMOJI_FILE must point to a readable JSON rank mapping"
            ) from error
        if not isinstance(rank_emoji_data, dict):
            raise ValueError("RANK_EMOJI_FILE must contain a JSON object")
        if any(
            not isinstance(rank, str) or not isinstance(emoji, str)
            for rank, emoji in rank_emoji_data.items()
        ):
            raise ValueError("RANK_EMOJI_FILE keys and values must be strings")

        return cls(
            host=os.environ.get("HOST", "0.0.0.0"),
            port=int(os.environ.get("PORT", "8080")),
            auth_tokens=tuple(auth_tokens),
            discord_webhook_url=webhook_url,
            chat_name=chat_name,
            flush_interval_seconds=float(
                os.environ.get("FLUSH_INTERVAL_SECONDS", "30")
            ),
            message_aggregation_window_seconds=float(
                os.environ.get("MESSAGE_AGGREGATION_WINDOW_SECONDS", "6")
            ),
            max_pending_messages=int(os.environ.get("MAX_PENDING_MESSAGES", "20000")),
            rank_emojis=tuple(rank_emoji_data.items()),
        )
