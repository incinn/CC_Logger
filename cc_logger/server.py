import asyncio
import logging
from importlib.metadata import version

from aiohttp import ClientSession, ClientTimeout, web

from cc_logger.chat_buffer import ChatBuffer
from cc_logger.config import Config
from cc_logger.delivery import (
    OFFLINE_STATUS_MESSAGE,
    ONLINE_STATUS_MESSAGE,
    flush_loop,
    flush_pending,
    send_status,
)
from cc_logger.ingest import receive_messages
from cc_logger.logging_config import configure_logging
from cc_logger.runtime import CONFIG_KEY, STATE_KEY, RuntimeState

logger = logging.getLogger(__name__)
MAX_REQUEST_BYTES = 1_048_576


async def _start_app(app: web.Application) -> None:
    config = app[CONFIG_KEY]
    logger.info(
        "Starting CC Logger v%s on %s:%d (chat=%s, clients=%d, flush interval %.1fs, "
        "aggregation window %.1fs, max pending %d)",
        version("cc-logger"),
        config.host,
        config.port,
        config.chat_name,
        len(config.auth_tokens),
        config.flush_interval_seconds,
        config.message_aggregation_window_seconds,
        config.max_pending_messages,
    )
    state = RuntimeState(
        config=config,
        buffer=ChatBuffer(
            max_pending_messages=config.max_pending_messages,
            message_aggregation_window_seconds=(
                config.message_aggregation_window_seconds
            ),
            rank_emojis=dict(config.rank_emojis),
        ),
        session=ClientSession(timeout=ClientTimeout(total=10)),
        flush_lock=asyncio.Lock(),
    )
    app[STATE_KEY] = state
    await send_status(state, ONLINE_STATUS_MESSAGE)
    state.flush_task = asyncio.create_task(flush_loop(state))


async def _stop_app(app: web.Application) -> None:
    state = app[STATE_KEY]
    logger.info(
        "Stopping CC Logger with %d messages pending", state.buffer.pending_count
    )
    if state.flush_task is not None:
        state.flush_task.cancel()
        await asyncio.gather(state.flush_task, return_exceptions=True)
    try:
        result = await flush_pending(state, force=True)
        if not result.success:
            logger.error(
                "Final flush failed during shutdown; %d messages will be lost",
                state.buffer.pending_count,
            )
    except Exception:
        logger.exception("Unexpected error flushing messages during shutdown")
        logger.error(
            "Final flush aborted during shutdown; %d messages will be lost",
            state.buffer.pending_count,
        )
    try:
        await send_status(state, OFFLINE_STATUS_MESSAGE)
    finally:
        await state.session.close()


def create_app(config: Config) -> web.Application:
    app = web.Application(client_max_size=MAX_REQUEST_BYTES)
    app[CONFIG_KEY] = config
    app.router.add_post("/messages", receive_messages)
    app.on_startup.append(_start_app)
    app.on_cleanup.append(_stop_app)
    return app


def main() -> None:
    try:
        configure_logging()
    except ValueError as error:
        logging.basicConfig(level=logging.INFO, force=True)
        logger.critical("Logging configuration failed: %s", error)
        raise SystemExit(1) from error
    try:
        config = Config.from_env()
    except (OSError, ValueError) as error:
        logger.critical("Startup configuration failed: %s", error)
        raise SystemExit(1) from error
    web.run_app(create_app(config), host=config.host, port=config.port)


if __name__ == "__main__":
    main()
