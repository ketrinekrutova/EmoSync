import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from emosync import config, db
from emosync.handlers import menu, profile, start, survey
from emosync.scheduler import setup_scheduler


async def main() -> None:
    logging.basicConfig(level=logging.INFO)

    if not config.BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is not set")

    await db.init_db(config.DB_PATH)

    bot = Bot(token=config.BOT_TOKEN)
    me = await bot.get_me()
    config.BOT_USERNAME = me.username

    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(start.router)
    dp.include_router(menu.router)
    dp.include_router(profile.router)
    dp.include_router(survey.router)

    scheduler = setup_scheduler(bot)
    scheduler.start()

    try:
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()
        await db.close_db()


if __name__ == "__main__":
    asyncio.run(main())
