from __future__ import annotations

import asyncio
import logging
import shutil

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, MenuButtonCommands

from . import config, db, handlers


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    log = logging.getLogger("tojjam")

    if not config.BOT_TOKEN:
        raise SystemExit("❌ BOT_TOKEN تنظیم نشده. فایل .env رو از روی .env.example بساز و توکن رو بذار.")

    # clean leftovers from previous runs
    shutil.rmtree(config.DOWNLOAD_DIR, ignore_errors=True)
    config.DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    db.init()

    session_kwargs: dict = {"timeout": 120}
    if config.TELEGRAM_PROXY:
        session_kwargs["proxy"] = config.TELEGRAM_PROXY
    if config.API_SERVER:
        session_kwargs["api"] = TelegramAPIServer.from_base(config.API_SERVER)
    session = AiohttpSession(**session_kwargs)

    bot = Bot(
        config.BOT_TOKEN,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    me = await bot.get_me()
    handlers.BOT_USERNAME = me.username or handlers.BOT_USERNAME
    log.info("Started as @%s", me.username)

    await bot.set_my_commands(
        [
            BotCommand(command="start", description="🏠 شروع"),
            BotCommand(command="menu", description="📋 منوی اصلی"),
            BotCommand(command="search", description="⚡️ شروع جستجوی لحظه‌ای"),
            BotCommand(command="history", description="📥 تاریخچه دانلودها"),
            BotCommand(command="help", description="📖 راهنما"),
        ]
    )
    await bot.set_chat_menu_button(menu_button=MenuButtonCommands())

    dp = Dispatcher()
    dp.include_router(handlers.router)

    await bot.delete_webhook(drop_pending_updates=True)
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())