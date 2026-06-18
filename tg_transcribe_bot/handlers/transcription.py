import asyncio
from pathlib import Path
from uuid import uuid4

from aiogram import F, Router
from aiogram.types import Message

from config.config import TEMP_DIR
from services.settings_store import settings_store
from services.transcription import transcribe_file

router = Router()
SUPPORTED_MEDIA_SUFFIXES = (
    ".mp3",
    ".wav",
    ".m4a",
    ".ogg",
    ".opus",
    ".aac",
    ".flac",
    ".mp4",
    ".mov",
    ".m4v",
    ".mkv",
    ".webm",
    ".avi",
)


def _is_forwarded(message: Message) -> bool:
    return bool(getattr(message, "forward_origin", None) or getattr(message, "forward_date", None))


def _resolve_download_extension(file_name: str | None, mime_type: str | None, fallback: str) -> str:
    suffix = Path(file_name or "").suffix.lower()
    if suffix:
        return suffix
    mime = (mime_type or "").lower()
    if mime.endswith("mp4") or mime.startswith("video/"):
        return ".mp4"
    if mime.endswith("ogg"):
        return ".ogg"
    if mime.endswith("wav"):
        return ".wav"
    if mime.endswith("aac"):
        return ".aac"
    if mime.endswith("flac"):
        return ".flac"
    return fallback


def _extract_audio_source(message: Message):
    if message.audio:
        return message.audio.file_id, "audio", _resolve_download_extension(
            getattr(message.audio, "file_name", None),
            getattr(message.audio, "mime_type", None),
            ".mp3",
        )
    if message.voice:
        return message.voice.file_id, "voice", ".ogg"
    if message.video:
        return message.video.file_id, "video", ".mp4"
    if message.document and (
        (message.document.mime_type or "").startswith(("audio/", "video/"))
        or (message.document.file_name or "").lower().endswith(
            SUPPORTED_MEDIA_SUFFIXES
        )
    ):
        return message.document.file_id, "document", _resolve_download_extension(
            message.document.file_name,
            message.document.mime_type,
            ".mp3",
        )
    return None, None, None


def _split_text(text: str, chunk_size: int = 3800) -> list[str]:
    if len(text) <= chunk_size:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + chunk_size)
        chunks.append(text[start:end])
        start = end
    return chunks


def _format_transcription_error(error: Exception) -> str:
    text = str(error).strip()
    low = text.lower()
    if "expected key.size(1) == value.size(1)" in low:
        return (
            "Ошибка транскрибации из-за конфликта параллельной обработки.\n"
            "Я уже применил защиту от этого сценария. Отправьте файл повторно."
        )
    if "out of memory" in low or "cuda out of memory" in low:
        return (
            "Недостаточно памяти для выбранной модели.\n"
            "Снизьте модель в /settings или повторите позже."
        )
    if text:
        return f"Ошибка транскрибации: {text}"
    return "Ошибка транскрибации: неизвестная ошибка."


class _ProgressReporter:
    def __init__(self, loop: asyncio.AbstractEventLoop, status_message: Message):
        self._loop = loop
        self._status = status_message
        self._last_text = ""

    def __call__(self, current: int, total: int) -> None:
        text = f"Транскрибация... фрагмент {current}/{total}"
        if text == self._last_text:
            return
        self._last_text = text
        future = asyncio.run_coroutine_threadsafe(
            self._status.edit_text(text), self._loop
        )
        try:
            future.result(timeout=5)
        except Exception:
            pass


@router.message(F.audio | F.voice | F.video | F.document)
async def transcribe_forwarded_audio(message: Message) -> None:
    settings = settings_store.get(message.from_user.id)
    is_forwarded = _is_forwarded(message)
    if not is_forwarded and not settings.fallback_mode:
        await message.answer(
            "Нужно пересланное сообщение с файлом, где есть речь.\n"
            "Включите fallback-режим в /settings, чтобы принимать и обычные загрузки."
        )
        return

    file_id, media_type, extension = _extract_audio_source(message)
    if not file_id:
        await message.answer("Поддерживаются voice/audio/video и документы с audio/* или video/*.")
        return

    if is_forwarded:
        status = await message.answer("Пересланный файл получен. Добавляю в очередь и запускаю транскрибацию...")
    else:
        status = await message.answer("Fallback-режим активен. Добавляю в очередь и запускаю транскрибацию...")
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = TEMP_DIR / f"{message.from_user.id}_{uuid4().hex}{extension}"

    try:
        file = await message.bot.get_file(file_id)
        await message.bot.download_file(file.file_path, destination=temp_path)
        reporter = _ProgressReporter(asyncio.get_event_loop(), status)
        text = await asyncio.to_thread(
            transcribe_file, Path(temp_path), settings, reporter
        )
    except Exception as exc:
        await status.edit_text(_format_transcription_error(exc))
        if temp_path.exists():
            temp_path.unlink()
        return

    if temp_path.exists():
        temp_path.unlink()

    if not text:
        await status.edit_text("Текст не распознан.")
        return

    chunks = _split_text(text)
    await status.edit_text("Готово. Отправляю результат:")
    for index, chunk in enumerate(chunks, start=1):
        prefix = f"Часть {index}/{len(chunks)}\n\n" if len(chunks) > 1 else ""
        await message.answer(f"{prefix}{chunk}")
