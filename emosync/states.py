from aiogram.fsm.state import State, StatesGroup


class Registration(StatesGroup):
    team_name = State()


class AdminSettings(StatesGroup):
    survey_time = State()


class Profile(StatesGroup):
    new_name = State()


class Membership(StatesGroup):
    remove_member = State()
