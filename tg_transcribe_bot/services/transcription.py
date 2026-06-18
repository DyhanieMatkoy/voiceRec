import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

import whisper

from services.settings_store import TranscriptionSettings

CHUNK_DURATION_SECONDS = 480
MAX_REPETITION_RATIO = 0.4
REPETITION_WINDOW = 200

ProgressCallback = Optional[Callable[[int, int], None]]

_model_cache: dict[str, whisper.Whisper] = {}
_cache_lock = threading.Lock()
_transcribe_lock = threading.Lock()


def _get_model(model_name: str) -> whisper.Whisper:
    with _cache_lock:
        model = _model_cache.get(model_name)
        if model is not None:
            return model
        device = "cuda" if whisper.torch.cuda.is_available() else "cpu"
        loaded_model = whisper.load_model(model_name, device=device)
        _model_cache[model_name] = loaded_model
        return loaded_model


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


def transcribe_file(
    file_path: Path,
    settings: TranscriptionSettings,
    on_progress: ProgressCallback = None,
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
        try:
            duration = _get_audio_duration(file_path)
        except Exception:
            duration = 0.0

        if duration <= CHUNK_DURATION_SECONDS or duration == 0.0:
            result = model.transcribe(str(file_path), **kwargs)
            text = result.get("text", "").strip()
            return _detect_hallucination(text)

        chunks = _split_audio(file_path, CHUNK_DURATION_SECONDS)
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
