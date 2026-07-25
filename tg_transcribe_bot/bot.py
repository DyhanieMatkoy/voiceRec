import asyncio
import sys
import threading
from pathlib import Path

# Гарантируем, что каталог бота находится в sys.path, чтобы пакеты
# handlers / services / config импортировались при запуске из любой cwd.
_BOT_DIR = str(Path(__file__).resolve().parent)
if _BOT_DIR not in sys.path:
    sys.path.insert(0, _BOT_DIR)

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from config.config import DEFAULT_MODEL, TELEGRAM_TOKEN
from handlers.echo import echo_auto_trigger_middleware, router as echo_router
from handlers.settings import router as settings_router
from handlers.start import router as start_router
from handlers.transcription import router as transcription_router
from services.transcription import get_model_info, preload_default_model


async def set_commands(bot: Bot) -> None:
    commands = [
        BotCommand(command="start", description="Старт"),
        BotCommand(command="help", description="Справка"),
        BotCommand(command="settings", description="Настройки транскрибации"),
        BotCommand(command="echo", description="Сбор сообщений в .md файл"),
        BotCommand(command="done", description="Завершить echo-сбор"),
        BotCommand(command="cancel", description="Отменить echo-сбор"),
        BotCommand(command="sort", description="Сортировать .md по хронологии"),
    ]
    await bot.set_my_commands(commands)


def _log_runtime_info() -> None:
    info = get_model_info()
    if info["cuda_available"]:
        vram = info.get("vram") or {}
        print(
            "[startup] CUDA available: device="
            f"{info['device_name']}, "
            f"vram free={vram.get('free_mb')} MB / total={vram.get('total_mb')} MB",
            flush=True,
        )
    else:
        print("[startup] CUDA NOT available — Whisper will run on CPU", flush=True)


def _preload_model_background(model_name: str) -> None:
    """Загружает модель в фоновом потоке, чтобы polling стартовал сразу."""
    def _worker() -> None:
        try:
            used = preload_default_model(model_name)
            print(f"[startup] preloaded model: requested='{model_name}', used='{used}'", flush=True)
        except Exception as exc:
            print(f"[startup] model preload failed: {exc}", flush=True)

    threading.Thread(target=_worker, daemon=True, name="whisper-preload").start()


async def main() -> None:
    if not TELEGRAM_TOKEN:
        raise RuntimeError("TELEGRAM_TOKEN не задан в .env")

    _log_runtime_info()
    _preload_model_background(DEFAULT_MODEL)

    bot = Bot(token=TELEGRAM_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    # Dispatcher-level middleware: auto-enable echo on message bursts.
    dp.message.outer_middleware(echo_auto_trigger_middleware)
    dp.include_router(start_router)
    dp.include_router(settings_router)
    dp.include_router(echo_router)
    dp.include_router(transcription_router)

    await set_commands(bot)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
