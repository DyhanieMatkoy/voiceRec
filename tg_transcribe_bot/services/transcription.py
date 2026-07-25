import hashlib
import json
import subprocess
import tempfile
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Callable, Optional

import whisper

from services.settings_store import TranscriptionSettings

CHUNK_DURATION_SECONDS = 480
# На CUDA-картах с малой VRAM режем аудио на 60-секундные куски, чтобы
# избежать OOM при декодировании длинных голосовых сообщений.
CHUNK_SECONDS_LOW_VRAM = 60
CUDA_LOW_VRAM_THRESHOLD_BYTES = 6 * 1024 ** 3  # 6 GB
MAX_REPETITION_RATIO = 0.4
REPETITION_WINDOW = 200

# Транскрипции кешируются на 24 часа, чтобы серия одинаковых голосовых
# сообщений не запускала Whisper повторно.
TRANSCRIPTION_CACHE_TTL_SECONDS = 24 * 3600
TRANSCRIPTION_CACHE_MAX_ENTRIES = 500
_FILE_HASH_CHUNK = 1024 * 1024

ProgressCallback = Optional[Callable[[int, int], None]]

_model_cache: dict[str, whisper.Whisper] = {}
_cache_lock = threading.Lock()
_transcribe_lock = threading.Lock()

_transcription_cache: dict[str, tuple[float, str]] = {}
_transcription_cache_lock = threading.Lock()


def _hash_file(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(_FILE_HASH_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def _settings_signature(settings: TranscriptionSettings) -> str:
    payload = json.dumps(asdict(settings), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _cache_key(file_path: Path, settings: TranscriptionSettings) -> str:
    return f"{_hash_file(file_path)}:{_settings_signature(settings)}"


def _cache_get(key: str) -> Optional[str]:
    now = time.time()
    with _transcription_cache_lock:
        entry = _transcription_cache.get(key)
        if entry is None:
            return None
        expires_at, text = entry
        if now > expires_at:
            _transcription_cache.pop(key, None)
            return None
        return text


def _cache_set(key: str, text: str) -> None:
    if not text:
        return
    now = time.time()
    expires_at = now + TRANSCRIPTION_CACHE_TTL_SECONDS
    with _transcription_cache_lock:
        if len(_transcription_cache) >= TRANSCRIPTION_CACHE_MAX_ENTRIES:
            expired = [k for k, (exp, _) in _transcription_cache.items() if now > exp]
            for k in expired:
                _transcription_cache.pop(k, None)
            if len(_transcription_cache) >= TRANSCRIPTION_CACHE_MAX_ENTRIES:
                oldest = min(_transcription_cache, key=lambda k: _transcription_cache[k][0])
                _transcription_cache.pop(oldest, None)
        _transcription_cache[key] = (expires_at, text)


def clear_transcription_cache() -> None:
    with _transcription_cache_lock:
        _transcription_cache.clear()


# Цепочка запасных моделей: если запрошенная не загрузилась (нет в реестре,
# OOM при загрузке и т.п.) пробуем по убыванию качества. large-turbo в локальном
# whisper называется large-v3-turbo, поэтому нормализуем алиасы здесь.
MODEL_ALIASES = {
    "large-turbo": "large-v3-turbo",
    "turbo": "large-v3-turbo",
}
MODEL_FALLBACK_CHAIN = (
    "large-v3-turbo",
    "turbo",
    "large",
    "large-v3",
    "medium",
    "small",
    "base",
)


def _normalize_model_name(model_name: str) -> str:
    return MODEL_ALIASES.get(model_name, model_name)


def _try_load_model(model_name: str):
    """Пытается загрузить одну модель. Возвращает (model, used_name) или (None, None)."""
    try:
        device = "cuda" if whisper.torch.cuda.is_available() else "cpu"
        # Очищаем VRAM перед загрузкой — критично для 3GB карт.
        if device == "cuda":
            whisper.torch.cuda.empty_cache()
        loaded = whisper.load_model(model_name, device=device)
        print(f"[whisper] loaded model '{model_name}' on {device}", flush=True)
        return loaded, model_name
    except Exception as exc:
        print(f"[whisper] failed to load '{model_name}': {exc}", flush=True)
        # Сборосим кеш VRAM, чтобы следующая попытка стартовала чистой.
        try:
            if whisper.torch.cuda.is_available():
                whisper.torch.cuda.empty_cache()
        except Exception:
            pass
        return None, None


def _get_model(model_name: str) -> whisper.Whisper:
    requested = _normalize_model_name(model_name)
    with _cache_lock:
        # Возвращаем уже загруженную запрошенную модель.
        cached = _model_cache.get(requested)
        if cached is not None:
            return cached

        # Строим цепочку попыток: запрошенная + запасные, без дублей.
        attempts: list[str] = []
        for name in [requested, *MODEL_FALLBACK_CHAIN]:
            if name and name not in attempts:
                attempts.append(name)

        for name in attempts:
            # Модель из цепочки могла уже загрузиться ранее под другим именем.
            if name in _model_cache:
                _model_cache[requested] = _model_cache[name]
                return _model_cache[name]
            model, used_name = _try_load_model(name)
            if model is not None:
                # Кешируем и под запрошенным именем, и под фактическим.
                _model_cache[requested] = model
                _model_cache[used_name] = model
                if requested != used_name:
                    print(
                        f"[whisper] using '{used_name}' as fallback for '{requested}'",
                        flush=True,
                    )
                return model

        raise RuntimeError(
            f"Не удалось загрузить ни одну модель Whisper (пробовали: {attempts})"
        )


def get_model_info() -> dict:
    """Возвращает информацию о CUDA и загруженных моделях для логирования на старте."""
    try:
        import torch
        cuda_available = bool(torch.cuda.is_available())
        device_name = torch.cuda.get_device_name(0) if cuda_available else None
        vram = None
        if cuda_available:
            try:
                free, total = torch.cuda.mem_get_info()
                vram = {"free_mb": int(free / 1024 / 1024), "total_mb": int(total / 1024 / 1024)}
            except Exception:
                pass
    except Exception:
        cuda_available = False
        device_name = None
        vram = None
    return {
        "cuda_available": cuda_available,
        "device_name": device_name,
        "vram": vram,
        "loaded_models": list(_model_cache.keys()),
    }


def preload_default_model(model_name: str) -> str:
    """Предзагрузка модели на старте бота. Возвращает фактически загруженное имя."""
    loaded = _get_model(model_name)
    for name, model in _model_cache.items():
        if model is loaded:
            return name
    return model_name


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


def _compute_chunk_threshold() -> int:
    """Размер чанка в секундах с учётом доступной VRAM.

    На CPU или CUDA с >= 6 GB свободной VRAM используем длинные чанки
    (CHUNK_DURATION_SECONDS). На CUDA с малой VRAM (GTX 1060 3GB и т.п.)
    режем на 60-секундные куски, чтобы избежать OOM при декодировании.
    """
    try:
        if not whisper.torch.cuda.is_available():
            return CHUNK_DURATION_SECONDS
        free, _ = whisper.torch.cuda.mem_get_info()
        if free < CUDA_LOW_VRAM_THRESHOLD_BYTES:
            return CHUNK_SECONDS_LOW_VRAM
        return CHUNK_DURATION_SECONDS
    except Exception:
        return CHUNK_DURATION_SECONDS


def _release_cuda_cache() -> None:
    """Освобождает промежуточные тензоры между чанками — критично для 3GB VRAM."""
    try:
        if whisper.torch.cuda.is_available():
            whisper.torch.cuda.empty_cache()
    except Exception:
        pass


def _split_audio(file_path: Path, chunk_seconds: int) -> list[Path]:
    duration = _get_audio_duration(file_path)
    if duration <= chunk_seconds:
        return [file_path]

    chunks: list[Path] = []
    tmp_dir = tempfile.mkdtemp(prefix="whisper_chunks_")
    start = 0.0
    idx = 0
    while start < duration:
        chunk_path = Path(tmp_dir) / f"chunk_{idx:04d}.wav"
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-i", str(file_path),
                "-ss", str(start),
                "-t", str(chunk_seconds),
                "-ar", "16000",
                "-ac", "1",
                "-c:a", "pcm_s16le",
                str(chunk_path),
            ],
            capture_output=True,
        )
        if chunk_path.exists() and chunk_path.stat().st_size > 0:
            chunks.append(chunk_path)
        start += chunk_seconds
        idx += 1
    return chunks


def _detect_hallucination(text: str) -> str:
    if len(text) < REPETITION_WINDOW * 3:
        return text

    words = text.split()
    if len(words) < REPETITION_WINDOW:
        return text

    clean_words = [w for w in words if w]

    for window_size in [30, 50, 80]:
        if len(clean_words) < window_size * 3:
            continue
        snippet = " ".join(clean_words[:window_size])
        snippet_count = 1
        pos = window_size
        while pos + window_size <= len(clean_words):
            candidate = " ".join(clean_words[pos:pos + window_size])
            if candidate == snippet:
                snippet_count += 1
            else:
                snippet_count = 1
                snippet = candidate
            if snippet_count >= 3:
                cutoff_pos = pos - window_size * (snippet_count - 1)
                return " ".join(clean_words[:cutoff_pos]).strip()
            pos += window_size

    return text


def _transcribe_segment(model: whisper.Whisper, chunk_path: Path, kwargs: dict) -> str:
    result = model.transcribe(str(chunk_path), **kwargs)
    text = result.get("text", "").strip()
    return _detect_hallucination(text)


def _transcribe_uncached(
    file_path: Path,
    settings: TranscriptionSettings,
    on_progress: ProgressCallback,
    cache_key: str,
) -> str:
    model = _get_model(settings.model_name)
    kwargs: dict = {
        "temperature": float(settings.temperature),
    }
    if settings.language and settings.language != "auto":
        kwargs["language"] = settings.language
    if settings.beam_size and settings.beam_size > 1:
        kwargs["beam_size"] = int(settings.beam_size)
    if settings.initial_prompt.strip():
        kwargs["initial_prompt"] = settings.initial_prompt.strip()
    if settings.translate:
        kwargs["task"] = "translate"

    with _transcribe_lock:
        # Double-check под глобальным локом: если параллельный запрос с тем же
        # файлом уже заполнил кеш, не запускаем Whisper повторно.
        cached = _cache_get(cache_key)
        if cached is not None:
            return cached

        try:
            duration = _get_audio_duration(file_path)
        except Exception:
            duration = 0.0

        chunk_threshold = _compute_chunk_threshold()
        if duration == 0.0 or duration <= chunk_threshold:
            result = model.transcribe(str(file_path), **kwargs)
            text = result.get("text", "").strip()
            return _detect_hallucination(text)

        chunks = _split_audio(file_path, chunk_threshold)
        if not chunks:
            result = model.transcribe(str(file_path), **kwargs)
            text = result.get("text", "").strip()
            return _detect_hallucination(text)

        total_chunks = len(chunks)
        parts: list[str] = []
        for i, chunk_path in enumerate(chunks):
            if on_progress:
                on_progress(i + 1, total_chunks)

            previous_text = " ".join(parts[-3:]) if parts else ""
            seg_kwargs = dict(kwargs)
            if previous_text:
                seg_kwargs["initial_prompt"] = previous_text[-500:]
            elif kwargs.get("initial_prompt"):
                seg_kwargs["initial_prompt"] = kwargs["initial_prompt"]

            segment_text = _transcribe_segment(model, chunk_path, seg_kwargs)

            # Освобождаем VRAM между чанками — без этого длинный клип всё
            # равно вызовет OOM из-за накопления промежуточных тензоров.
            _release_cuda_cache()

            if chunk_path != file_path:
                try:
                    chunk_path.unlink()
                except OSError:
                    pass

            if not segment_text:
                continue

            parts.append(segment_text)

        try:
            chunk_dir = chunks[0].parent
            if chunk_dir.exists() and "whisper_chunks_" in str(chunk_dir):
                for f in chunk_dir.iterdir():
                    try:
                        f.unlink()
                    except OSError:
                        pass
                try:
                    chunk_dir.rmdir()
                except OSError:
                    pass
        except Exception:
            pass

        full_text = " ".join(parts).strip()
        return _detect_hallucination(full_text)


def transcribe_file(
    file_path: Path,
    settings: TranscriptionSettings,
    on_progress: ProgressCallback = None,
) -> str:
    """Транскрибирует аудиофайл с кешированием результата на 24 часа.

    Ключ кеша — SHA256 от содержимого файла + сигнатура настроек, поэтому
    повторная отправка того же голосового сообщения (или его пересылка)
    возвращает сохранённый текст мгновенно, а смена модели/языка/и т.п.
    корректно инвалидирует кеш.

    Выбор бэкенда: settings.backend == "google" → Google Cloud Speech-to-Text,
    иначе — локальный Whisper.
    """
    cache_key = _cache_key(file_path, settings)
    cached = _cache_get(cache_key)
    if cached is not None:
        if on_progress is not None:
            try:
                on_progress(1, 1)
            except Exception:
                pass
        return cached

    if settings.backend == "google":
        from services.google_speech import transcribe_with_google
        text = transcribe_with_google(file_path, settings, on_progress)
    else:
        text = _transcribe_uncached(file_path, settings, on_progress, cache_key)

    _cache_set(cache_key, text)
    return text
