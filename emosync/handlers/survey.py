from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import CallbackQuery

from emosync import db, keyboards, reports, risk, texts, utils

router = Router()


@router.callback_query(F.data.startswith("q:"))
async def handle_answer(callback: CallbackQuery, bot: Bot) -> None:
    _, team_id_str, field, value_str, day = callback.data.split(":")
    team_id = int(team_id_str)
    value = int(value_str)
    today = utils.today_str()

    if day != today:
        await callback.answer(texts.stale_survey_alert(), show_alert=True)
        return

    tg_id = callback.from_user.id
    membership = await db.get_membership(tg_id, team_id)
    if membership is None:
        await callback.answer()
        return

    team = await db.get_team(team_id)

    await db.ensure_response_row(tg_id, team_id, today)
    await db.set_response_field(tg_id, team_id, today, field, value)

    question = texts.QUESTION_BY_FIELD[field]
    label = next(lbl for lbl, val in question["options"] if val == value)
    await callback.message.edit_text(
        f"{texts.team_header(team['name'], question['text'])}\n\n✅ {label}"
    )
    await callback.answer()

    row = await db.get_response(tg_id, team_id, today)
    next_field = db.first_unanswered_field(row)

    if next_field is not None:
        next_question = texts.QUESTION_BY_FIELD[next_field]
        await bot.send_message(
            tg_id,
            texts.team_header(team["name"], next_question["text"]),
            reply_markup=keyboards.question_kb(next_field, team_id, today, next_question["options"]),
        )
        return

    await bot.send_message(tg_id, texts.team_header(team["name"], texts.THANKS_TEXT))

    signal, reason = await risk.evaluate(tg_id, team_id, today, row=row)
    if signal == "red" and membership["role"] != "admin":
        details = reports.format_response_details(row)
        avg = risk.average(row)
        note = texts.PLATEAU_NOTE if reason == "plateau" else f"Средний балл сегодня: {avg:.1f} из 5."
        alert = texts.red_alert(team["name"], membership["name"], details, note)
        try:
            await bot.send_message(team["admin_id"], alert)
        except (TelegramForbiddenError, TelegramBadRequest):
            pass
