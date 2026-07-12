import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from emosync import config, db, keyboards, reports, texts, utils

log = logging.getLogger(__name__)


async def _safe_send(bot: Bot, chat_id: int, text: str, **kwargs) -> None:
    try:
        await bot.send_message(chat_id, text, **kwargs)
    except (TelegramForbiddenError, TelegramBadRequest):
        log.info("could not message %s (blocked or bad request)", chat_id)
    except Exception:
        log.exception("unexpected error sending message to %s", chat_id)


async def send_survey_to_user(bot: Bot, member) -> None:
    # The lead never takes the survey themselves.
    if member["role"] == "admin":
        return

    today = utils.today_str()
    await db.ensure_response_row(member["tg_id"], member["team_id"], today)
    row = await db.get_response(member["tg_id"], member["team_id"], today)
    field = db.first_unanswered_field(row)
    if field is None:
        return

    team = await db.get_team(member["team_id"])
    question = texts.QUESTION_BY_FIELD[field]
    text = texts.team_header(team["name"], question["text"])
    await _safe_send(
        bot,
        member["tg_id"],
        text,
        reply_markup=keyboards.question_kb(field, member["team_id"], today, question["options"]),
    )


async def dispatch_surveys(bot: Bot) -> None:
    hhmm = utils.now().strftime("%H:%M")
    teams = await db.get_teams_by_survey_time(hhmm)
    for team in teams:
        members = await db.get_team_members(team["id"])
        for member in members:
            await send_survey_to_user(bot, member)


async def send_weekly_digests(bot: Bot) -> None:
    for team in await db.get_all_teams():
        admin_text = await reports.build_week_report_admin(team)
        await _safe_send(bot, team["admin_id"], admin_text)

        member_text = await reports.build_week_report_member(team)
        for member in await db.get_team_members(team["id"]):
            if member["role"] == "admin":
                continue
            await _safe_send(bot, member["tg_id"], member_text)


async def send_monthly_digests(bot: Bot) -> None:
    for team in await db.get_all_teams():
        admin_text = await reports.build_month_report_admin(team)
        await _safe_send(
            bot, team["admin_id"], admin_text,
            reply_markup=keyboards.detail_kb("month", team["id"]),
        )


def setup_scheduler(bot: Bot) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone=config.TIMEZONE)

    scheduler.add_job(
        dispatch_surveys,
        CronTrigger(hour="*", minute="*", timezone=config.TIMEZONE),
        args=[bot],
        id="dispatch_surveys",
    )
    scheduler.add_job(
        send_weekly_digests,
        CronTrigger(day_of_week="fri", hour=18, minute=0, timezone=config.TIMEZONE),
        args=[bot],
        id="send_weekly_digests",
    )
    scheduler.add_job(
        send_monthly_digests,
        CronTrigger(day="last", hour=18, minute=0, timezone=config.TIMEZONE),
        args=[bot],
        id="send_monthly_digests",
    )
    return scheduler
