# CC Logger

Lightweight in-memory server for the RuneLite
[Chat Logger plugin](https://runelite.net/plugin-hub/show/chat-logger) remote
submission. It deduplicates messages from multiple clients and forwards them to
a Discord webhook every X seconds.

## Docker

Copy `.env.example` to `.env`, set `CHAT_NAME` and `DISCORD_WEBHOOK_URL`, and
configure client credentials in `auth_tokens.json` using
`auth_tokens.example.json` as a template. Start development or production
container with:

```bash
make up       # development image (source and tests mounted)
make up-prod  # production image
make down     # stop server
```

Both modes use port `8080` by default. Run only one mode at a time. Set `PORT`
to change the app and exposed port. The service keeps its buffer in memory, so
restarting the container clears pending messages and dedupe history.

## Ingest endpoint

`POST /messages` accepts the plugin's JSON array, containing up to 30 entries.
Each entry must include `timestamp`, `chatType`, `chatName`, `sender`, and
`message`. A `rank` string is optional. The plugin's `id` field is ignored. Only
`chatType: "CLAN"` is accepted. Timestamps must include a timezone. Batches
containing any other chat type are rejected whole.

Successful requests return HTTP 202 with the count of newly buffered messages
and new client reports that increased confidence. Deduplication fingerprints use
normalized author and message content, plugin IDs and timestamps are ignored.
Matching messages are suppressed while pending and after delivery until the next
successful flush. Each message waits for the aggregation window from its first
server receipt before it can be sent, allowing client reports to raise
confidence. Timestamps remain required for display. Invalid requests return HTTP
400, invalid tokens return HTTP 401, and full in-memory buffers return HTTP 503.

## Discord delivery

Each message is formatted as:

```text
<t:UNIX:t> [confidence] [rank emoji] **sender**: message
```

Discord renders `<t:UNIX:t>` as localized time in each viewer's timezone. The
confidence count shows how many clients reported the message. System messages
(collection log, rare drops, etc.) omit the sender:

```text
-# <t:UNIX:t> [confidence] message
```

Each webhook post starts with an invisible character and newline so the first
message appears on its own line. Messages are grouped into webhook posts under
Discord's 2,000-character limit. Mention parsing is disabled.

## Configuration

| Variable                             | Default                         | Purpose                                                       |
| ------------------------------------ | ------------------------------- | ------------------------------------------------------------- |
| `HOST`                               | `0.0.0.0`                       | HTTP bind address                                             |
| `PORT`                               | `8080`                          | HTTP port                                                     |
| `LOG_LEVEL`                          | `INFO`                          | Console verbosity (`DEBUG` through `CRITICAL`)                |
| `AUTH_TOKENS_FILE`                   | `/run/secrets/auth_tokens.json` | JSON file with client names and shared secrets                |
| `RANK_EMOJI_FILE`                    | `rank_emojis.json`              | Optional JSON object mapping clan chat ranks to custom emojis |
| `DISCORD_WEBHOOK_URL`                | Required                        | Discord incoming webhook URL                                  |
| `CHAT_NAME`                          | Required                        | Exact clan chat name accepted from clients (case-insensitive) |
| `FLUSH_INTERVAL_SECONDS`             | `30`                            | Webhook flush interval                                        |
| `MESSAGE_AGGREGATION_WINDOW_SECONDS` | `6`                             | Minimum time to collect matching client reports               |
| `MAX_PENDING_MESSAGES`               | `20000`                         | Maximum buffered chat lines                                   |

`rank_emojis.json` maps rank names to Discord custom emoji markup. Rank matching
ignores case and surrounding whitespace. Missing mappings do not block delivery;
CC Logger logs one warning per unmapped rank until restart.

```json
{
    "owner": "<:owner:123456789012345678>",
    "deputy owner": "<a:deputy_owner:234567890123456789>"
}
```

An empty object disables rank emojis.

## Makefile

| Target                               | Purpose                                                    |
| ------------------------------------ | ---------------------------------------------------------- |
| `make test` / `make test-prod`       | Run unit tests in development or production container      |
| `make format`                        | Format Python code with Black in the development container |
| `make shell`                         | Open shell in the development container                    |
| `make build-dev` / `make build-prod` | Build development or production image                      |
| `make rmi-dev` / `make rmi-prod`     | Remove local development or production image               |
| `make update-deps`                   | Upgrade lockfile and rebuild development image             |
| `make clean`                         | Stop project containers and remove project images          |

## Tests and formatting

```bash
uv run python -m unittest discover -s tests -v
uv run black . --check
uv lock --check
```
