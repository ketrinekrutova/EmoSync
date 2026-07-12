"""Manually fire the weekly or monthly digest without waiting for the cron trigger.

Usage:
    python scripts/trigger_digest.py weekly
    python scripts/trigger_digest.py monthly
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiogram import Bot

from emosync import config, db, scheduler


async def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in ("weekly", "monthly"):
        print("Usage: python scripts/trigger_digest.py [weekly|monthly]")
        raise SystemExit(1)

    if not config.BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is not set")

    await db.init_db(config.DB_PATH)
    bot = Bot(token=config.BOT_TOKEN)

    try:
        if sys.argv[1] == "weekly":
            await scheduler.send_weekly_digests(bot)
            print("Weekly digests sent.")
        else:
            await scheduler.send_monthly_digests(bot)
            print("Monthly digest sent.")
    finally:
        await bot.session.close()
        await db.close_db()


if __name__ == "__main__":
    asyncio.run(main())
