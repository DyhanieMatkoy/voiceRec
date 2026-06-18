from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from handlers.settings import send_settings

router = Router()


@router.message(Command("start"))
async def cmd_start(message: Message) -> None:
    text = (
        "Привет. Отправьте пересланное аудио как файл, и я извлеку текст.\n"
        "Для обычных загрузок включите fallback-режим в /settings.\n\n"
        "Команды:\n"
        "/settings — меню настроек транскрибации\n"
        "/help — краткая справка"
    )
    await message.answer(text)


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    text = (
        "1) Перешлите сюда голосовое или аудиофайл.\n"
        "2) Или включите fallback-режим, чтобы отправлять не пересланные файлы.\n"
        "3) Бот скачает файл и запустит Whisper.\n"
        "4) Получите текст в ответ.\n\n"
        "Настройки меняются через /settings."
    )
    await message.answer(text)
    await send_settings(message)
