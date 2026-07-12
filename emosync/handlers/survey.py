from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import CallbackQuery

from emosync import db, keyboards, reports, risk, texts, utils

router = Router()


async def _reject(callback: CallbackQuery) -> None:
    await callback.answer(texts.stale_survey_alert(), show_alert=True)


async def _send_red_alert(bot: Bot, team, membership, row, day: str) -> None:
    signal, reason = await risk.evaluate(membership["tg_id"], team["id"], day, row=row)
    if signal != "red" or not await db.claim_red_alert(membership["tg_id"], team["id"], day):
        return
    details = reports.format_response_details(row)
    note = f"Средний балл сегодня: {risk.average(row):.1f} из 5. Причина: {reason}."
    try:
        await bot.send_message(
            team["admin_id"], texts.red_alert(team["name"], membership["name"], details, note)
        )
        await db.mark_red_alert_sent(membership["tg_id"], team["id"], day)
    except Exception:
        await db.release_red_alert(membership["tg_id"], team["id"], day)
        raise


@router.callback_query(F.data.startswith("q:"))
async def handle_answer(callback: CallbackQuery, bot: Bot) -> None:
    try:
        parts = callback.data.split(":")
        if len(parts) != 5 or parts[0] != "q":
            raise ValueError
        _, team_id_text, field, value_text, day = parts
        team_id, value = int(team_id_text), int(value_text)
        question = texts.QUESTION_BY_FIELD[field]
        if field not in db.ANSWER_FIELDS or value not in {
            option_value for _label, option_value in question["options"]
        }:
            raise ValueError
    except (ValueError, KeyError, AttributeError):
        await _reject(callback)
        return

    today = utils.today_str()
    if day != today:
        await _reject(callback)
        return

    tg_id = callback.from_user.id
    membership = await db.get_membership(tg_id, team_id)
    team = await db.get_team(team_id)
    if membership is None or membership["role"] != "member" or team is None:
        await _reject(callback)
        return

    accepted, row = await db.submit_expected_answer(tg_id, team_id, today, field, value)
    if not accepted or row is None:
        await _reject(callback)
        # A repeat click on the final button is also the manual retry path for
        # an alert whose Telegram delivery failed after the answer committed.
        if row is not None and db.is_complete(row) and field == db.ANSWER_FIELDS[-1]:
            try:
                await _send_red_alert(bot, team, membership, row, today)
            except (TelegramForbiddenError, TelegramBadRequest):
                pass
        return

    # The prior prompt's delivery lease has served its purpose. Releasing it
    # makes the newly-unanswered field immediately recoverable by the scheduler
    # if this handler crashes before or during the next send.
    await db.release_survey_delivery(tg_id, team_id, today)

    label = next(label for label, option_value in question["options"] if option_value == value)
    if callback.message is not None:
        try:
            await callback.message.edit_text(
                f"{texts.team_header(team['name'], question['text'])}\n\n✅ {label}"
            )
        except TelegramBadRequest:
            pass
    await callback.answer()

    next_field = db.first_unanswered_field(row)
    if next_field is not None:
        next_question = texts.QUESTION_BY_FIELD[next_field]
        claimed = await db.claim_survey_delivery(tg_id, team_id, today, next_field)
        if claimed:
            try:
                await bot.send_message(
                    tg_id,
                    texts.team_header(team["name"], next_question["text"]),
                    reply_markup=keyboards.question_kb(
                        next_field, team_id, today, next_question["options"]
                    ),
                )
                await db.mark_survey_delivery_sent(tg_id, team_id, today, next_field)
            except Exception:
                await db.release_survey_delivery(tg_id, team_id, today)
                raise
        return

    # Lead notification and member acknowledgement are independent deliveries:
    # either one failing must not suppress the other. The scheduler also scans
    # completed responses and retries every unsent red alert.
    try:
        await _send_red_alert(bot, team, membership, row, today)
    except (TelegramForbiddenError, TelegramBadRequest):
        pass
    try:
        await bot.send_message(tg_id, texts.team_header(team["name"], texts.THANKS_TEXT))
    except (TelegramForbiddenError, TelegramBadRequest):
        pass
