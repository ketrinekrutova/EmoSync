import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from emosync import config, db, keyboards, reports, risk, texts, utils

log = logging.getLogger(__name__)


def _chunks(text: str, limit: int = 3900) -> list[str]:
    """Split on line boundaries, keeping safely below Telegram's 4096 limit."""
    chunks, current = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if current:
                chunks.append(current.rstrip())
                current = ""
            chunks.append(line[:limit].rstrip())
            line = line[limit:]
        if len(current) + len(line) > limit:
            chunks.append(current.rstrip())
            current = line
        else:
            current += line
    if current or not chunks:
        chunks.append(current.rstrip())
    return chunks


async def _safe_send(bot: Bot, chat_id: int, text: str, **kwargs) -> bool:
    try:
        parts = _chunks(text)
        for index, part in enumerate(parts):
            # An inline keyboard belongs only to the last part.
            part_kwargs = kwargs if index == len(parts) - 1 else {
                key: value for key, value in kwargs.items() if key != "reply_markup"
            }
            await bot.send_message(chat_id, part, **part_kwargs)
        return True
    except (TelegramForbiddenError, TelegramBadRequest):
        log.info("could not message %s (blocked or bad request)", chat_id)
    except Exception:
        log.exception("unexpected error sending message to %s", chat_id)
    return False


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
    claimed = await db.claim_survey_delivery(
        member["tg_id"], member["team_id"], today, field
    )
    if not claimed:
        return
    sent = await _safe_send(
        bot,
        member["tg_id"],
        text,
        reply_markup=keyboards.question_kb(field, member["team_id"], today, question["options"]),
    )
    if not sent:
        await db.release_survey_delivery(member["tg_id"], member["team_id"], today)
    else:
        await db.mark_survey_delivery_sent(
            member["tg_id"], member["team_id"], today, field
        )


async def retry_pending_red_alerts(bot: Bot) -> None:
    """Discover and retry every completed response without a final alert state."""
    for row in await db.get_completed_alert_candidates():
        try:
            signal, reason = await risk.evaluate(
                row["user_id"], row["team_id"], row["day"], row=row
            )
            if signal != "red":
                # Persist that this completion was evaluated and needs no alert.
                await db.mark_red_alert_sent(row["user_id"], row["team_id"], row["day"])
                continue
            if not await db.claim_red_alert(row["user_id"], row["team_id"], row["day"]):
                continue
            details = reports.format_response_details(row)
            note = (
                f"Средний балл: {risk.average(row):.1f} из 5. "
                f"Причина: {reason}."
            )
            sent = await _safe_send(
                bot,
                row["admin_id"],
                texts.red_alert(row["team_name"], row["name"], details, note),
            )
            if sent:
                await db.mark_red_alert_sent(row["user_id"], row["team_id"], row["day"])
            else:
                await db.release_red_alert(row["user_id"], row["team_id"], row["day"])
        except Exception:
            log.exception(
                "failed to process red alert for user=%s team=%s day=%s",
                row["user_id"], row["team_id"], row["day"],
            )


async def dispatch_surveys(bot: Bot) -> None:
    await retry_pending_red_alerts(bot)
    if utils.now().weekday() >= 5 and not config.SURVEYS_ON_WEEKENDS:
        return

    hhmm = utils.now().strftime("%H:%M")
    # Poll every minute and catch up all teams already due today. The delivery
    # claim makes this restart-safe and prevents duplicate prompts.
    teams = [t for t in await db.get_all_teams() if t["survey_time"] <= hhmm]
    for team in teams:
        members = await db.get_team_members(team["id"])
        for member in members:
            try:
                await send_survey_to_user(bot, member)
            except Exception:
                log.exception(
                    "failed to dispatch survey to tg_id=%s team=%s",
                    member["tg_id"], team["id"],
                )


async def send_weekly_digests(bot: Bot) -> None:
    week_start, _ = reports.week_period(completed_period=True)
    for team in await db.get_all_teams():
        if team["created_at"][:10] > week_start:
            # Team didn't exist for the full reported week yet - skip to its next digest.
            continue

        admin_text = await reports.build_week_report_admin(team, completed_period=True)
        await _safe_send(bot, team["admin_id"], admin_text)

        member_text = await reports.build_week_report_member(team, completed_period=True)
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
        CronTrigger(day_of_week="mon", hour=0, minute=5, timezone=config.TIMEZONE),
        args=[bot],
        id="send_weekly_digests",
    )
    scheduler.add_job(
        send_monthly_digests,
        CronTrigger(day=1, hour=0, minute=10, timezone=config.TIMEZONE),
        args=[bot],
        id="send_monthly_digests",
    )
    return scheduler
