"""Транскрипция через Google Cloud Speech-to-Text.

Аутентификация — стандартная: переменная окружения
GOOGLE_APPLICATION_CREDENTIALS указывает на JSON-ключ сервисного аккаунта,
либо DEFAULT_APPLICATION_CREDENTIALS содержит путь к нему.
"""
import logging
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from config.config import GOOGLE_APPLICATION_CREDENTIALS, GOOGLE_SPEECH_MODEL
from services.settings_store import TranscriptionSettings

logger = logging.getLogger(__name__)

# Короткие аудио (< 60 с) отправляем синхронным recognize, длинные —
# long_running_recognize (лимит ~480 мин для inline-контента).
SYNC_RECOGNIZE_LIMIT_SECONDS = 59.0

# Telegram-голосовые — OGG Opus. Конвертируем в LINEAR16 для максимальной
# совместимости с Google API.
_CONVERSION_ARGS = (
    "-ar", "16000",
    "-ac", "1",
    "-c:a", "pcm_s16le",
)

# Маппинг language кодов из настроек бота в BCP-47 для Google.
_LANGUAGE_MAP = {
    "auto": None,          # Google сам определит язык
    "ru": "ru-RU",
    "en": "en-US",
    "uk": "uk-UA",
    "de": "de-DE",
    "fr": "fr-FR",
    "es": "es-ES",
    "it": "it-IT",
    "zh": "zh-CN",
    "ja": "ja-JP",
}

_client: Optional[object] = None


def _get_client():
    """Лениво создаёт SpeechClient. Бросает RuntimeError если библиотека не установлена."""
    global _client
    if _client is not None:
        return _client

    if not GOOGLE_APPLICATION_CREDENTIALS:
        raise RuntimeError(
            "Google Speech не настроен: укажите GOOGLE_APPLICATION_CREDENTIALS в .env "
            "(путь к JSON-ключу сервисного аккаунта Google Cloud)."
        )

    try:
        from google.cloud import speech
    except ImportError:
        raise RuntimeError(
            "Библиотека google-cloud-speech не установлена. "
            "Установите: pip install google-cloud-speech"
        )

    import os
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = GOOGLE_APPLICATION_CREDENTIALS
    _client = speech.SpeechClient()
    logger.info("[google] SpeechClient initialized")
    return _client


def _get_audio_duration(file_path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe", "-v", "quiet",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(file_path),
        ],
        capture_output=True,
        text=True,
    )
    return float(result.stdout.strip())


def _convert_to_wav(file_path: Path) -> Path:
    """Конвертирует аудио в WAV 16kHz mono (LINEAR16) через ffmpeg."""
    suffix = file_path.suffix.lower()
    if suffix == ".wav":
        # Уже WAV — проверим, что 16kHz mono. Если да, оставляем как есть.
        return file_path

    wav_path = Path(tempfile.mkstemp(suffix=".wav", prefix="google_stt_")[1])
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(file_path), *_CONVERSION_ARGS, str(wav_path)],
        capture_output=True,
    )
    return wav_path


def transcribe_with_google(
    file_path: Path,
    settings: TranscriptionSettings,
    on_progress=None,
) -> str:
    """Транскрибирует файл через Google Cloud Speech-to-Text."""
    from google.cloud import speech
    from google.cloud.speech import RecognitionConfig, RecognitionAudio

    client = _get_client()

    # Конвертируем в WAV LINEAR16 для надёжного распознавания.
    wav_path = _convert_to_wav(file_path)
    is_temp = wav_path != file_path

    try:
        with open(wav_path, "rb") as f:
            content = f.read()

        language_code = _LANGUAGE_MAP.get(settings.language)
        use_lang = language_code or ""

        config_kwargs = {
            "encoding": RecognitionConfig.AudioEncoding.LINEAR16,
            "sample_rate_hertz": 16000,
            "enable_automatic_punctuation": True,
            "model": GOOGLE_SPEECH_MODEL,
        }
        if use_lang:
            config_kwargs["language_code"] = use_lang
        else:
            config_kwargs["language_code"] = "ru-RU"

        # Chirp/Chirp 2 использует разные имена поля.
        if GOOGLE_SPEECH_MODEL.startswith("chirp"):
            config_kwargs["model"] = GOOGLE_SPEECH_MODEL
            # Chirp не поддерживает alternative_language_codes для auto,
            # но поддерживает основной language_code.

        config = RecognitionConfig(**config_kwargs)
        audio = RecognitionAudio(content=content)

        try:
            duration = _get_audio_duration(wav_path)
        except Exception:
            duration = 0.0

        if duration <= SYNC_RECOGNIZE_LIMIT_SECONDS:
            response = client.recognize(config=config, audio=audio)
        else:
            operation = client.long_running_recognize(config=config, audio=audio)
            response = operation.result(timeout=600)

        if on_progress:
            try:
                on_progress(1, 1)
            except Exception:
                pass

        parts = []
        for result in response.results:
            if result.alternatives:
                parts.append(result.alternatives[0].transcript)

        return " ".join(parts).strip()

    finally:
        if is_temp and wav_path.exists():
            try:
                wav_path.unlink()
            except OSError:
                pass
