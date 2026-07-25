from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from services.settings_store import TranscriptionSettings, settings_store

router = Router()

MODEL_OPTIONS = ["tiny", "base", "small", "medium", "large"]
LANGUAGE_OPTIONS = ["auto", "ru", "en", "uk", "de", "fr", "es", "it", "zh", "ja"]
BACKEND_OPTIONS = ["whisper", "google"]
MIN_TEMPERATURE = 0.0
MAX_TEMPERATURE = 1.0
MIN_BEAM_SIZE = 1
MAX_BEAM_SIZE = 10


class SettingsStates(StatesGroup):
    waiting_prompt = State()


def _cycle(options: list[str], current: str, step: int) -> str:
    if current not in options:
        return options[0]
    idx = options.index(current)
    return options[(idx + step) % len(options)]


def _render_settings_text(settings: TranscriptionSettings) -> str:
    prompt = settings.initial_prompt.strip() or "не задан"
    backend_label = "Google Speech" if settings.backend == "google" else "Whisper (локальный)"
    return (
        "⚙️ <b>Настройки транскрибации</b>\n\n"
        f"Движок: <b>{backend_label}</b>\n"
        f"Модель: <b>{settings.model_name}</b>\n"
        f"Язык: <b>{settings.language}</b>\n"
        f"Температура: <b>{settings.temperature:.1f}</b>\n"
        f"Beam size: <b>{settings.beam_size}</b>\n"
        f"Перевод в английский: <b>{'вкл' if settings.translate else 'выкл'}</b>\n"
        f"Fallback-режим: <b>{'вкл' if settings.fallback_mode else 'выкл'}</b>\n"
        f"Подсказка: <b>{prompt}</b>\n\n"
        "Нажмите кнопки ниже для изменения параметров."
    )


def _settings_keyboard() -> InlineKeyboardBuilder:
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="Whisper ◀", callback_data="st:backend:-1"),
        InlineKeyboardButton(text="Google ▶", callback_data="st:backend:1"),
    )
    kb.row(
        InlineKeyboardButton(text="Модель ◀", callback_data="st:model:-1"),
        InlineKeyboardButton(text="Модель ▶", callback_data="st:model:1"),
    )
    kb.row(
        InlineKeyboardButton(text="Язык ◀", callback_data="st:lang:-1"),
        InlineKeyboardButton(text="Язык ▶", callback_data="st:lang:1"),
    )
    kb.row(
        InlineKeyboardButton(text="Темп -", callback_data="st:temp:-1"),
        InlineKeyboardButton(text="Темп +", callback_data="st:temp:1"),
    )
    kb.row(
        InlineKeyboardButton(text="Beam -", callback_data="st:beam:-1"),
        InlineKeyboardButton(text="Beam +", callback_data="st:beam:1"),
    )
    kb.row(
        InlineKeyboardButton(text="Перевод вкл/выкл", callback_data="st:toggle_translate"),
    )
    kb.row(
        InlineKeyboardButton(text="Fallback вкл/выкл", callback_data="st:toggle_fallback"),
    )
    kb.row(
        InlineKeyboardButton(text="Задать подсказку", callback_data="st:set_prompt"),
        InlineKeyboardButton(text="Очистить подсказку", callback_data="st:clear_prompt"),
    )
    kb.row(
        InlineKeyboardButton(text="Сбросить настройки", callback_data="st:reset"),
        InlineKeyboardButton(text="Закрыть", callback_data="st:close"),
    )
    return kb


async def send_settings(target: Message | CallbackQuery) -> None:
    user_id = target.from_user.id
    settings = settings_store.get(user_id)
    text = _render_settings_text(settings)
    keyboard = _settings_keyboard().as_markup()
    if isinstance(target, Message):
        await target.answer(text, reply_markup=keyboard)
    else:
        await target.message.edit_text(text, reply_markup=keyboard)
        await target.answer()


@router.message(Command("settings"))
async def cmd_settings(message: Message) -> None:
    await send_settings(message)


@router.callback_query(F.data.startswith("st:"))
async def handle_settings_callback(callback: CallbackQuery, state: FSMContext) -> None:
    user_id = callback.from_user.id
    settings = settings_store.get(user_id)
    data = callback.data

    if data == "st:close":
        await callback.message.edit_text("Меню настроек закрыто.")
        await callback.answer()
        return

    if data == "st:toggle_translate":
        settings.translate = not settings.translate
    elif data == "st:toggle_fallback":
        settings.fallback_mode = not settings.fallback_mode
    elif data == "st:set_prompt":
        await state.set_state(SettingsStates.waiting_prompt)
        await callback.message.answer("Отправьте новый текст подсказки одним сообщением.")
        await callback.answer()
        return
    elif data == "st:clear_prompt":
        settings.initial_prompt = ""
    elif data == "st:reset":
        settings = settings_store.reset(user_id)
    else:
        _, action, step = data.split(":")
        delta = int(step)
        if action == "backend":
            settings.backend = _cycle(BACKEND_OPTIONS, settings.backend, delta)
        elif action == "model":
            settings.model_name = _cycle(MODEL_OPTIONS, settings.model_name, delta)
        elif action == "lang":
            settings.language = _cycle(LANGUAGE_OPTIONS, settings.language, delta)
        elif action == "temp":
            settings.temperature = round(
                min(MAX_TEMPERATURE, max(MIN_TEMPERATURE, settings.temperature + (0.1 * delta))),
                1,
            )
        elif action == "beam":
            settings.beam_size = min(MAX_BEAM_SIZE, max(MIN_BEAM_SIZE, settings.beam_size + delta))

    settings_store.set(user_id, settings)
    await callback.message.edit_text(
        _render_settings_text(settings),
        reply_markup=_settings_keyboard().as_markup(),
    )
    await callback.answer("Сохранено")


@router.message(SettingsStates.waiting_prompt)
async def set_prompt_value(message: Message, state: FSMContext) -> None:
    user_id = message.from_user.id
    settings = settings_store.get(user_id)
    settings.initial_prompt = (message.text or "").strip()
    settings_store.set(user_id, settings)
    await state.clear()
    await message.answer("Подсказка сохранена.")
    await send_settings(message)
