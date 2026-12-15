from __future__ import annotations

import asyncio
import logging
import os
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiohttp import web

from bot.config import config
from bot.database import db
from bot.handlers import router as main_router

WEBHOOK_PATH = "/webhook"


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )


async def on_startup(bot: Bot) -> None:
    config.ensure_dirs()
    await db.init()

    webhook_base = os.getenv("WEBHOOK_URL", "").rstrip("/")
    if webhook_base:
        await bot.set_webhook(f"{webhook_base}{WEBHOOK_PATH}")


async def on_shutdown(bot: Bot) -> None:
    webhook_base = os.getenv("WEBHOOK_URL", "").rstrip("/")
    if webhook_base:
        await bot.delete_webhook(drop_pending_updates=False)
    await bot.session.close()


async def main() -> None:
    setup_logging()
    logger = logging.getLogger("crystal_player.main")

    bot = Bot(
        token=config.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(main_router)
    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    webhook_base = os.getenv("WEBHOOK_URL", "").rstrip("/")
    port = int(os.getenv("PORT", "8080"))

    if webhook_base:
        logger.info("Запуск Crystal Player V2 через Webhook на порту %s...", port)
        app = web.Application()
        SimpleRequestHandler(dispatcher=dp, bot=bot).register(app, path=WEBHOOK_PATH)
        setup_application(app, dp, bot=bot)

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, host="0.0.0.0", port=port)
        await site.start()
        try:
            await asyncio.Event().wait()
        finally:
            await runner.cleanup()
    else:
        logger.info("Запуск Crystal Player V2 через Polling...")
        try:
            await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
        finally:
            await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logging.info("Бот остановлен.")