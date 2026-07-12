import os
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
TIMEZONE_NAME = os.getenv("TIMEZONE", "Europe/Warsaw")
TIMEZONE = ZoneInfo(TIMEZONE_NAME)
DB_PATH = os.getenv("DB_PATH", "emosync.db")
SURVEYS_ON_WEEKENDS = os.getenv("SURVEYS_ON_WEEKENDS", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
DEFAULT_SURVEY_TIME = "17:00"

# Filled in at startup once the bot's own username is known (bot.py).
BOT_USERNAME: str | None = None
