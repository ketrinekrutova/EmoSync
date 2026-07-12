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
    await message.answer(text, reply_markup=keyboards.profile_kb())


@router.callback_query(F.data == "edit_name")
async def prompt_new_name(callback: CallbackQuery, state: FSMContext) -> None:
    active_id = await db.get_active_team_id(callback.from_user.id)
    if active_id is None:
        await callback.answer()
        return
    await state.set_state(states.Profile.new_name)
    await state.update_data(team_id=active_id)
    await callback.message.answer("Введи новое имя (оно будет видно только в этой команде):")
    await callback.answer()


@router.message(states.Profile.new_name)
async def process_new_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if not name:
        await message.answer(texts.EMPTY_NAME_RETRY)
        return

    data = await state.get_data()
    team_id = data["team_id"]
    await db.update_membership_name(message.from_user.id, team_id, name)
    await state.clear()

    await message.answer(f"Готово! Теперь в этой команде тебя видно как «{name}».")
