from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from emosync import db, keyboards, states, texts

router = Router()


@router.message(F.text == keyboards.BTN_PROFILE)
async def show_profile(message: Message) -> None:
    tg_id = message.from_user.id
    active_id = await db.get_active_team_id(tg_id)
    if active_id is None:
        return
    membership = await db.get_membership(tg_id, active_id)
    team = await db.get_team(active_id)
    if membership is None or team is None:
        return

    role_label = keyboards.ROLE_LABELS[membership["role"]]
    text = f'Имя: {membership["name"]}\nКоманда: "{team["name"]}"\nРоль: {role_label}'
    await message.answer(text, reply_markup=keyboards.profile_kb(allow_leave=membership["role"] != "admin"))


@router.callback_query(F.data == "edit_name")
async def prompt_new_name(callback: CallbackQuery, state: FSMContext) -> None:
    active_id = await db.get_active_team_id(callback.from_user.id)
    if active_id is None:
        await callback.answer()
        return
    await state.set_state(states.Profile.new_name)
    await state.update_data(team_id=active_id)
    await callback.message.answer(
        "Введи новое имя (оно будет видно только в этой команде):",
        reply_markup=keyboards.cancel_kb(),
    )
    await callback.answer()


@router.message(states.Profile.new_name)
async def process_new_name(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    team_id = data.get("team_id")

    if message.text == keyboards.BTN_CANCEL:
        await state.clear()
        membership = await db.get_membership(message.from_user.id, team_id) if team_id else None
        await message.answer(
            "Изменение отменено.",
            reply_markup=keyboards.build_menu_kb(membership["role"] if membership else "member"),
        )
        return

    name = (message.text or "").strip()
    if name in keyboards.MENU_LABELS:
        await message.answer("Сначала введи имя или нажми «Отмена».", reply_markup=keyboards.cancel_kb())
        return
    if not name:
        await message.answer(texts.EMPTY_NAME_RETRY)
        return
    if len(name) > 80:
        await message.answer("Имя слишком длинное. Используй не больше 80 символов:")
        return

    await db.update_membership_name(message.from_user.id, team_id, name)
    await state.clear()

    membership = await db.get_membership(message.from_user.id, team_id)
    await message.answer(
        f"Готово! Теперь в этой команде тебя видно как «{name}».",
        reply_markup=keyboards.build_menu_kb(membership["role"] if membership else "member"),
    )


@router.callback_query(F.data == "leave_team")
async def prompt_leave(callback: CallbackQuery) -> None:
    team_id = await db.get_active_team_id(callback.from_user.id)
    membership = await db.get_membership(callback.from_user.id, team_id) if team_id else None
    if membership is None or membership["role"] == "admin":
        await callback.answer("Лид не может покинуть свою команду.", show_alert=True)
        return
    team = await db.get_team(team_id)
    await callback.message.answer(f"Покинуть команду «{team['name']}»?", reply_markup=keyboards.confirm_leave_kb(team_id))
    await callback.answer()


@router.callback_query(F.data == "leave_cancel")
async def cancel_leave(callback: CallbackQuery) -> None:
    await callback.message.edit_text("Вы остались в команде.")
    await callback.answer()


@router.callback_query(F.data.startswith("leave_confirm:"))
async def confirm_leave(callback: CallbackQuery) -> None:
    try:
        team_id = int(callback.data.split(":", 1)[1])
    except (ValueError, AttributeError):
        await callback.answer("Некорректная кнопка.", show_alert=True)
        return
    membership = await db.get_membership(callback.from_user.id, team_id)
    if membership is None or membership["role"] == "admin":
        await callback.answer("Не удалось покинуть команду.", show_alert=True)
        return
    team = await db.get_team(team_id)
    if not await db.delete_membership(callback.from_user.id, team_id):
        await callback.answer("Не удалось покинуть команду.", show_alert=True)
        return
    await callback.message.edit_text(f"Вы покинули команду «{team['name']}».")
    await callback.answer()
    # Render the newly selected active team and its role-specific menu. If the
    # user has no teams left, _show_active_team removes the stale reply keyboard.
    from emosync.handlers.start import _show_active_team
    await _show_active_team(callback.message, callback.from_user.id)
